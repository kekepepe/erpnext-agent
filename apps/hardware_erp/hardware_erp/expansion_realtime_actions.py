"""Backend-authoritative permissions and triage actions for Batch 8 realtime workbench.

Preserves ERPNext native approval, stock, and accounting boundaries:
- Never submits, cancels, or mutates native ERPNext business documents or ledgers.
- Enforces role & scope permissions on the server for view, acknowledge, assign, and retry.
- Works both in standalone synthetic mode (no Frappe dependency) and on the isolated ERPNext site.
"""

from datetime import datetime, timezone
import json
import os
import re
import threading


CATEGORIES = ("pending_approval", "pending_delivery", "low_stock", "sync_failure")
ACTIONS = ("acknowledge", "assign", "retry")
ITEM_ID_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,140}$")
ASSIGNEE_RE = re.compile(r"^[A-Za-z0-9._@+-]{2,140}$")

SYNTHETIC_ASSIGNEES = [
    "ops-lead@synthetic.invalid",
    "sales-clerk@synthetic.invalid",
    "warehouse-clerk@synthetic.invalid",
    "channel-ops@synthetic.invalid",
]

# Role -> category -> {view, acknowledge, assign, retry}
SYNTHETIC_ROLE_PERMISSIONS = {
    "management": {
        "pending_approval": {"view": True, "acknowledge": True, "assign": True, "retry": False},
        "pending_delivery": {"view": True, "acknowledge": True, "assign": True, "retry": False},
        "low_stock": {"view": True, "acknowledge": True, "assign": True, "retry": False},
        "sync_failure": {"view": True, "acknowledge": True, "assign": True, "retry": False},
    },
    "sales": {
        "pending_approval": {"view": False, "acknowledge": False, "assign": False, "retry": False},
        "pending_delivery": {"view": True, "acknowledge": True, "assign": False, "retry": False},
        "low_stock": {"view": False, "acknowledge": False, "assign": False, "retry": False},
        "sync_failure": {"view": False, "acknowledge": False, "assign": False, "retry": False},
    },
    "purchase": {
        "pending_approval": {"view": False, "acknowledge": False, "assign": False, "retry": False},
        "pending_delivery": {"view": True, "acknowledge": True, "assign": False, "retry": False},
        "low_stock": {"view": False, "acknowledge": False, "assign": False, "retry": False},
        "sync_failure": {"view": False, "acknowledge": False, "assign": False, "retry": False},
    },
    "warehouse": {
        "pending_approval": {"view": False, "acknowledge": False, "assign": False, "retry": False},
        "pending_delivery": {"view": False, "acknowledge": False, "assign": False, "retry": False},
        "low_stock": {"view": True, "acknowledge": True, "assign": False, "retry": False},
        "sync_failure": {"view": False, "acknowledge": False, "assign": False, "retry": False},
    },
    "channel_operator": {
        "pending_approval": {"view": True, "acknowledge": True, "assign": False, "retry": False},
        "pending_delivery": {"view": True, "acknowledge": True, "assign": False, "retry": False},
        "low_stock": {"view": False, "acknowledge": False, "assign": False, "retry": False},
        "sync_failure": {"view": True, "acknowledge": True, "assign": True, "retry": True},
    },
}

EMPTY_PERMISSIONS = {
    category: {"view": False, "acknowledge": False, "assign": False, "retry": False}
    for category in CATEGORIES
}


class TodoActionError(ValueError):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clone_permissions(matrix: dict) -> dict:
    return {
        cat: {
            "view": bool(matrix.get(cat, {}).get("view", False)),
            "acknowledge": bool(matrix.get(cat, {}).get("acknowledge", False)),
            "assign": bool(matrix.get(cat, {}).get("assign", False)),
            "retry": bool(matrix.get(cat, {}).get("retry", False)),
        }
        for cat in CATEGORIES
    }


def permissions_for_synthetic_access(access: dict | None) -> dict:
    if not isinstance(access, dict):
        return _clone_permissions(EMPTY_PERMISSIONS)
    role = access.get("role")
    if role not in SYNTHETIC_ROLE_PERMISSIONS:
        return _clone_permissions(EMPTY_PERMISSIONS)
    scope = access.get("scope") or {}
    companies = scope.get("company")
    if companies != "native_all" and not companies:
        return _clone_permissions(EMPTY_PERMISSIONS)
    base = _clone_permissions(SYNTHETIC_ROLE_PERMISSIONS[role])
    # If warehouse scope is revoked, revoke warehouse-scoped categories immediately.
    warehouses = scope.get("warehouse")
    if warehouses != "native_all" and not warehouses:
        for cat in ("pending_approval", "pending_delivery", "low_stock"):
            base[cat] = {"view": False, "acknowledge": False, "assign": False, "retry": False}
    return base


def has_any_view(permissions: dict) -> bool:
    return any(bool(permissions.get(cat, {}).get("view")) for cat in CATEGORIES)


def validate_action_request(body) -> dict:
    if not isinstance(body, dict):
        raise TodoActionError(400, "INVALID_TODO_ACTION", "操作请求须为 JSON 对象。")
    unknown = set(body.keys()) - {"category", "item_id", "action", "assignee", "note", "scope"}
    if unknown:
        raise TodoActionError(400, "INVALID_TODO_ACTION", "包含未定义的操作字段。")
    category = body.get("category")
    if category not in CATEGORIES:
        raise TodoActionError(400, "INVALID_TODO_CATEGORY", "不支持的待办分类。")
    action = body.get("action")
    if action not in ACTIONS:
        raise TodoActionError(400, "INVALID_TODO_ACTION", "仅支持确认、分派或重试操作。")
    item_id = body.get("item_id")
    if not isinstance(item_id, str) or not ITEM_ID_RE.fullmatch(item_id):
        raise TodoActionError(400, "INVALID_TODO_ITEM", "待办记录编号无效。")
    assignee = body.get("assignee")
    if action == "assign":
        if not isinstance(assignee, str) or not ASSIGNEE_RE.fullmatch(assignee.strip()):
            raise TodoActionError(400, "INVALID_ASSIGNEE", "分派操作必须指定有效的经办人。")
        assignee = assignee.strip()
    elif assignee is not None:
        if not isinstance(assignee, str) or len(assignee) > 140:
            raise TodoActionError(400, "INVALID_ASSIGNEE", "经办人格式无效。")
        assignee = assignee.strip() or None
    note = body.get("note")
    if note is not None:
        if not isinstance(note, str) or len(note) > 280:
            raise TodoActionError(400, "INVALID_NOTE", "备注长度不能超过 280 字符。")
        note = note.strip()
    else:
        note = ""
    scope = body.get("scope")
    if scope is not None:
        if not isinstance(scope, dict) or any(
            not isinstance(k, str) or not isinstance(v, str) or len(v) > 140
            for k, v in scope.items()
        ):
            raise TodoActionError(400, "INVALID_SCOPE", "范围参数无效。")
    return {
        "category": category,
        "item_id": item_id,
        "action": action,
        "assignee": assignee,
        "note": note,
        "scope": scope or {},
    }


def check_scope_allowed(requested_scope: dict, allowed_scope: dict) -> None:
    for dim, val in requested_scope.items():
        if not val:
            continue
        grant = allowed_scope.get(dim)
        if grant == "native_all":
            continue
        if not isinstance(grant, list) or val not in grant:
            raise TodoActionError(403, "REALTIME_ACTION_SCOPE_FORBIDDEN", "目标记录超出当前账号的数据授权范围。")


def apply_triage_transition(previous: dict | None, req: dict, actor: str, now_iso: str) -> dict:
    prev = dict(previous or {})
    retries = int(prev.get("retry_count") or 0)
    assignee = prev.get("assignee")
    action = req["action"]
    if action == "acknowledge":
        status = "acknowledged"
    elif action == "assign":
        status = "assigned"
        assignee = req["assignee"]
    else:
        status = "retry_queued"
        retries += 1
    return {
        "item_id": req["item_id"],
        "category": req["category"],
        "status": status,
        "assignee": assignee,
        "retry_count": retries,
        "note": req["note"] or prev.get("note", ""),
        "updated_by": actor,
        "updated_at": now_iso,
        "last_action": action,
    }


class SyntheticTodoActionStore:
    """Thread-safe in-memory triage & audit store for standalone synthetic rehearsal."""

    def __init__(self):
        self._lock = threading.Lock()
        self._states: dict[str, dict] = {}
        self._audit: list[dict] = []

    def get_snapshot(self, access: dict | None) -> dict:
        perms = permissions_for_synthetic_access(access)
        if not has_any_view(perms):
            raise TodoActionError(403, "REALTIME_FORBIDDEN", "当前岗位无权访问实时待办工作台。")
        with self._lock:
            visible_states = {
                item_id: dict(record)
                for item_id, record in self._states.items()
                if perms.get(record.get("category"), {}).get("view")
            }
            audit_count = len(self._audit)
        return {
            "permissions": perms,
            "assignees": list(SYNTHETIC_ASSIGNEES),
            "states": visible_states,
            "native_workflow_actions": [],
            "audit_count": audit_count,
            "data_mode": "synthetic",
        }

    def perform(self, actor: str, access: dict | None, body: dict) -> dict:
        req = validate_action_request(body)
        perms = permissions_for_synthetic_access(access)
        cat_perms = perms.get(req["category"], {})
        if not cat_perms.get("view") or not cat_perms.get(req["action"]):
            raise TodoActionError(
                403,
                "REALTIME_ACTION_FORBIDDEN",
                f"当前岗位无权对「{req['category']}」执行「{req['action']}」操作。",
            )
        check_scope_allowed(req["scope"], (access or {}).get("scope") or {})
        now_iso = utc_now()
        with self._lock:
            updated = apply_triage_transition(self._states.get(req["item_id"]), req, actor, now_iso)
            audit_id = f"SYN-ACT-{len(self._audit) + 1:04d}"
            self._states[req["item_id"]] = updated
            self._audit.append({
                "audit_id": audit_id,
                "actor": actor,
                "role": (access or {}).get("role"),
                "category": req["category"],
                "item_id": req["item_id"],
                "action": req["action"],
                "assignee": updated["assignee"],
                "status": updated["status"],
                "recorded_at": now_iso,
            })
            return {**updated, "audit_id": audit_id, "audit_count": len(self._audit)}


def _check_native_origin_and_flag() -> None:
    import frappe

    if os.environ.get("ERP_EXPANSION_REALTIME") != "1":
        raise TodoActionError(404, "REALTIME_DISABLED", "实时扩展工作台未启用。")
    origin = frappe.get_request_header("Origin")
    fetch_site = frappe.get_request_header("Sec-Fetch-Site")
    expected_origin = os.environ.get("ERP_EXPANSION_REALTIME_ORIGIN")
    if not expected_origin or (origin is not None and origin != expected_origin) or fetch_site in {"cross-site", "same-site"}:
        raise TodoActionError(403, "REALTIME_ORIGIN_FORBIDDEN", "请求来源未通过同源校验。")


def _native_permissions_and_scope(operator: str) -> tuple[dict, dict, list[dict]]:
    import frappe
    from hardware_erp.expansion_reports_native import NativeLedger

    roles = set(frappe.get_roles(operator) or [])
    perms = _clone_permissions(EMPTY_PERMISSIONS)
    allowed_scope = {"company": [], "warehouse": []}
    workflow_actions: list[dict] = []

    company = os.environ.get("ERP_EXPANSION_REPORTS_COMPANY")
    warehouses = set(json.loads(os.environ.get("ERP_EXPANSION_REPORTS_WAREHOUSES", "[]")))
    if company and warehouses:
        access = NativeLedger(operator, company, warehouses).authorize({"id": "warehouse.movements"})
        if access:
            allowed_scope = dict(access.get("scope", {}))
            can_assign_stock = bool(roles & {"Stock Manager", "R1库存复核", "R1业务负责人", "System Manager", "Administrator"})
            perms["low_stock"] = {
                "view": True,
                "acknowledge": True,
                "assign": can_assign_stock,
                "retry": False,
            }

    if frappe.has_permission("Workflow Action", "read"):
        # Native approval execution always stays inside native ERPNext Workflow / approval guard.
        perms["pending_approval"] = {"view": True, "acknowledge": False, "assign": False, "retry": False}
        try:
            rows = frappe.get_list(
                "Workflow Action",
                filters={"status": "Open"},
                fields=["name", "reference_doctype", "reference_name", "workflow_state", "modified"],
                order_by="modified desc",
                page_length=20,
            )
            workflow_actions = [
                {
                    "id": str(r.get("name") or ""),
                    "reference_doctype": str(r.get("reference_doctype") or ""),
                    "reference_name": str(r.get("reference_name") or ""),
                    "workflow_state": str(r.get("workflow_state") or ""),
                    "modified": str(r.get("modified") or ""),
                    "source_type": "native",
                }
                for r in rows
            ]
        except Exception:
            workflow_actions = []

    if (roles & {"Sales User", "Sales Manager", "Purchase User", "Purchase Manager", "Administrator"}) and (
        frappe.has_permission("Sales Order", "read") or frappe.has_permission("Purchase Order", "read")
    ):
        can_assign_order = bool(roles & {"Sales Manager", "Purchase Manager", "R1业务负责人", "System Manager", "Administrator"})
        perms["pending_delivery"] = {
            "view": True,
            "acknowledge": True,
            "assign": can_assign_order,
            "retry": False,
        }

    return perms, allowed_scope, workflow_actions


def native_get_actions(operator: str) -> dict:
    import frappe
    from frappe.utils.background_jobs import get_redis_conn
    from redis.exceptions import RedisError

    _check_native_origin_and_flag()
    perms, _scope, workflow_actions = _native_permissions_and_scope(operator)
    if not has_any_view(perms):
        raise TodoActionError(403, "REALTIME_FORBIDDEN", "当前账号无权访问实时待办工作台。")
    states = {}
    try:
        redis = get_redis_conn()
        key = f"hardware-erp:expansion-todo-state:v1:{frappe.local.site}"
        raw_map = redis.hgetall(key) or {}
        for item_bytes, val_bytes in raw_map.items():
            record = json.loads(val_bytes.decode("utf-8"))
            if perms.get(record.get("category"), {}).get("view"):
                states[item_bytes.decode("utf-8")] = record
    except RedisError:
        states = {}

    assignees = [operator]
    if operator != "Administrator":
        assignees.append("Administrator")

    return {
        "permissions": perms,
        "assignees": assignees,
        "states": states,
        "native_workflow_actions": workflow_actions,
        "audit_count": len(states),
        "data_mode": "native",
    }


def native_post_action(operator: str, body: dict) -> dict:
    import frappe
    from frappe.utils.background_jobs import get_redis_conn
    from redis.exceptions import RedisError

    _check_native_origin_and_flag()
    req = validate_action_request(body)
    perms, allowed_scope, _workflow_actions = _native_permissions_and_scope(operator)
    cat_perms = perms.get(req["category"], {})
    if not cat_perms.get("view") or not cat_perms.get(req["action"]):
        raise TodoActionError(
            403,
            "REALTIME_ACTION_FORBIDDEN",
            f"当前账号无权对「{req['category']}」执行「{req['action']}」操作。",
        )
    if req["category"] == "low_stock":
        check_scope_allowed(req["scope"], allowed_scope)

    now_iso = utc_now()
    key = f"hardware-erp:expansion-todo-state:v1:{frappe.local.site}"
    try:
        redis = get_redis_conn()
        existing_raw = redis.hget(key, req["item_id"])
        previous = json.loads(existing_raw.decode("utf-8")) if existing_raw else None
        updated = apply_triage_transition(previous, req, operator, now_iso)
        redis.hset(key, req["item_id"], json.dumps(updated, ensure_ascii=False))
    except RedisError:
        raise TodoActionError(503, "REALTIME_SOURCE_UNAVAILABLE", "实时待办状态存储暂不可用。") from None
    return updated
