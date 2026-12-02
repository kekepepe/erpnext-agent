"""Scope-bound refresh cursors. Snapshots remain the authority for business data."""

from datetime import datetime, timezone
import hashlib
import hmac
import json
import re

from hardware_erp.expansion_reports import digest


WAIT_MS = 1000
POLL_SECONDS = 30
STALE_SECONDS = 60
CURSOR = re.compile(r"([0-9]{1,20}-[0-9]{1,20})\.([0-9a-f]{64})")
START = "0-0"


class RefreshError(ValueError):
    def __init__(self, status, code):
        super().__init__(code)
        self.status, self.code = status, code


def now():
    return datetime.now(timezone.utc).isoformat()


def position(offset):
    return tuple(map(int, offset.split("-")))


def partition(source, scope):
    return digest([source, scope])


class RefreshFeed:
    def __init__(self, reports, queue, secret, sources, codec=None):
        self.reports, self.queue, self.secret, self.sources = reports, queue, secret, sources
        self.codec = codec

    def subscribe(self, request, subject, authorize, *, recheck=lambda: None, visible=lambda row: True):
        if not isinstance(request, dict) or request.keys() - {"metric", "scope", "after", "wait_ms"}:
            raise RefreshError(400, "INVALID_SUBSCRIPTION")
        metric_id = request.get("metric")
        if not isinstance(metric_id, str) or metric_id not in self.reports.metrics:
            raise RefreshError(400, "INVALID_SUBSCRIPTION")
        metric = self.reports.metrics[metric_id]
        source, scope = metric["source"], request.get("scope")
        if source not in self.sources:
            raise RefreshError(404, "REALTIME_METRIC_DISABLED")
        dims = set(self.reports.registry["sources"][source]["dimensions"])
        if (not isinstance(scope, dict) or scope.keys() != dims
                or any(not isinstance(v, str) or not v.strip() or len(v) > 140 for v in scope.values())):
            raise RefreshError(400, "INVALID_SUBSCRIPTION")
        wait_ms = request.get("wait_ms", WAIT_MS if "after" in request else 0)
        if type(wait_ms) is not int or not 0 <= wait_ms <= WAIT_MS:
            raise RefreshError(400, "INVALID_SUBSCRIPTION")

        query = {"filters": scope}
        access = authorize(metric)
        if not self.reports.allowed(metric, "summary", query, access):
            raise RefreshError(403, "REALTIME_FORBIDDEN")
        binding = [self.reports.site, subject, metric_id, self.reports.version, scope, access]
        identity = partition(source, scope)

        def token(offset):
            signature = hmac.new(self.secret, digest([binding, offset]).encode(), hashlib.sha256)
            return f"{offset}.{signature.hexdigest()}"

        def response(state, offset):
            cursor = token(offset)
            if self.codec:
                cursor = self.codec.encode(cursor)
            return {"state": state, "cursor": cursor, "poll_after_seconds": POLL_SECONDS,
                    "stale_after_seconds": STALE_SECONDS}

        if "after" not in request:
            return response("ready", self.queue.latest(identity))
        cursor = request["after"]
        if not isinstance(cursor, str) or len(cursor) > 512:
            raise RefreshError(400, "INVALID_CURSOR")
        if self.codec:
            cursor = self.codec.decode(cursor)
        match = CURSOR.fullmatch(cursor)
        if not match:
            raise RefreshError(400, "INVALID_CURSOR")
        after = match[1]
        if not hmac.compare_digest(cursor, token(after)):
            raise RefreshError(403, "REALTIME_CURSOR_SCOPE_CHANGED")
        if wait_ms:
            self.queue.wait(identity, after, wait_ms)
            recheck()
            fresh = authorize(metric)
            if not self.reports.allowed(metric, "summary", query, fresh):
                raise RefreshError(403, "REALTIME_FORBIDDEN")
            if fresh != access:
                raise RefreshError(403, "REALTIME_CURSOR_SCOPE_CHANGED")
        first, latest, rows = self.queue.read(identity, after)
        if position(after) > position(latest) or position(after) < position(first):
            # Treat unknown positions conservatively; the client captures a fresh snapshot.
            return response("resync", latest)
        if any(visible(row) for _, row in rows):
            return response("refresh", latest)
        # Skip undisclosable rows without revealing their position through the native token.
        return response("idle", latest)
