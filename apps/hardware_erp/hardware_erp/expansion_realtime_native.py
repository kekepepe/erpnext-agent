"""Post-commit native ledger invalidation, scoped to the disposable expansion site."""

from base64 import urlsafe_b64encode
from hashlib import sha256
import json
import os
from secrets import token_bytes

from cryptography.fernet import Fernet, InvalidToken
import frappe
from frappe.utils.background_jobs import get_redis_conn
from pymysql import OperationalError
from redis.exceptions import RedisError

from hardware_erp.expansion_realtime import RefreshError, RefreshFeed, START, partition, position
from hardware_erp.expansion_reports_native import LEDGER, native_report_service


SOURCE = "stock_ledger"
RETAINED = 128

# Allocate a gap-free cursor and trim atomically. Redis script keys are site and scope namespaced.
APPEND = """
local tail = redis.call('XREVRANGE', KEYS[1], '+', '-', 'COUNT', 1)
local n = 0
if #tail > 0 then n = tonumber(string.match(tail[1][1], '^%d+')) end
return redis.call('XADD', KEYS[1], 'MAXLEN', '=', ARGV[1], tostring(n + 1)..'-0', 'row', ARGV[2])
"""


def enabled():
    return os.environ.get("ERP_EXPANSION_REALTIME") == "1"


class RedisRefreshQueue:
    def __init__(self):
        self.redis = get_redis_conn()
        self.prefix = f"hardware-erp:expansion-refresh:v1:{frappe.local.site}"

    def key(self, stream):
        return f"{self.prefix}:stream:{stream}"

    def secret(self):
        key = f"{self.prefix}:secret"
        secret = self.redis.get(key)
        if secret is None:
            self.redis.set(key, token_bytes(32), nx=True)
            secret = self.redis.get(key)
        if not secret:
            raise RefreshError(503, "REALTIME_SOURCE_UNAVAILABLE")
        return secret

    def append(self, stream, row):
        self.redis.eval(APPEND, 1, self.key(stream), RETAINED, row)

    def latest(self, stream):
        rows = self.redis.xrevrange(self.key(stream), count=1)
        return rows[0][0].decode() if rows else START

    def wait(self, stream, offset, wait_ms):
        self.redis.xread({self.key(stream): offset}, count=1, block=wait_ms)

    def read(self, stream, after):
        rows = self.redis.xrange(self.key(stream), count=RETAINED)
        if not rows:
            return START, START, []
        first = f"{position(rows[0][0].decode())[0] - 1}-0"
        latest = rows[-1][0].decode()
        return first, latest, [(offset.decode(), fields[b"row"].decode())
                              for offset, fields in rows if position(offset.decode()) > position(after)]


class CursorCodec:
    def __init__(self, secret):
        self.fernet = Fernet(urlsafe_b64encode(sha256(b"expansion-refresh-token:" + secret).digest()))

    def encode(self, value):
        return self.fernet.encrypt(value.encode()).decode()

    def decode(self, value):
        try:
            return self.fernet.decrypt(value.encode()).decode()
        except InvalidToken as error:
            raise RefreshError(403, "REALTIME_CURSOR_SCOPE_CHANGED") from error


def on_ledger_insert(doc, method=None):
    if (not enabled() or doc.company != os.environ.get("ERP_EXPANSION_REPORTS_COMPANY")
            or doc.warehouse not in json.loads(os.environ.get("ERP_EXPANSION_REPORTS_WAREHOUSES", "[]"))):
        return
    scope = {"company": doc.company, "warehouse": doc.warehouse}
    row = doc.name

    def after_commit():
        try:
            # A savepoint rollback leaves after_commit callbacks registered in Frappe.
            # Recheck the row in the new transaction before emitting a signal.
            if frappe.db.exists(LEDGER, {"name": row, **scope}):
                RedisRefreshQueue().append(partition(SOURCE, scope), row)
        except Exception as error:
            # The ledger has committed. Queue failure is handled by snapshot polling.
            frappe.logger("expansion_refresh").warning(
                "Native ledger refresh signal unavailable (%s)", type(error).__name__,
            )

    frappe.db.after_commit.add(after_commit)


def subscribe(operator, request):
    if not enabled():
        raise RefreshError(404, "REALTIME_DISABLED")
    origin = frappe.get_request_header("Origin")
    fetch_site = frappe.get_request_header("Sec-Fetch-Site")
    expected_origin = os.environ.get("ERP_EXPANSION_REALTIME_ORIGIN")
    if not expected_origin or (origin is not None and origin != expected_origin) or fetch_site in {"cross-site", "same-site"}:
        raise RefreshError(403, "REALTIME_ORIGIN_FORBIDDEN")
    service = native_report_service(operator)
    if service is None:
        raise RefreshError(404, "REALTIME_DISABLED")
    reports, source = service
    sid = frappe.session.sid
    session_obj = frappe.local.session_obj
    if not sid or sid == "Guest" or session_obj.sid != sid:
        raise RefreshError(401, "UNAUTHORIZED")

    def refresh_permissions():
        frappe.db.rollback()
        # Frappe's shared role and permission caches are invalidated by native writes.
        # Drop the per-request cache as well so held subscriptions see those changes.
        frappe.local.cache.clear()
        frappe.local.user_perms = None

        # Native Session is already checked at request start. Re-read the live
        # session row after waiting, in case the operator logged out in the interim.
        session = session_obj.get_session_data_from_db()
        if not session or session.user != operator:
            raise RefreshError(401, "UNAUTHORIZED")
        frappe.local.role_permissions.clear()

    def row_visible(row):
        return bool(frappe.get_list(LEDGER, filters={"name": row}, pluck="name", limit_page_length=1))

    try:
        queue = RedisRefreshQueue()
        secret = queue.secret()
        feed = RefreshFeed(reports, queue, secret, {SOURCE}, CursorCodec(secret))
        return feed.subscribe(request, [operator, sid], source.authorize,
                              recheck=refresh_permissions, visible=row_visible)
    except (RedisError, OperationalError):
        raise RefreshError(503, "REALTIME_SOURCE_UNAVAILABLE") from None
