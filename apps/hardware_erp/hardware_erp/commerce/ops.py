"""Pure-Python operations read models, order filtering, exception retry and audit for commerce."""

import json

from .catalog import channel_scope
from .fulfillment import latest_snapshot, sales_link
from .intake import write_key
from .model import CommerceError, ID_PATTERN, TRANSITIONS, utc_now
from .store import ORDER_QUERY, order_scope, placeholders


ORDER_STATES = frozenset(TRANSITIONS["order"])
FULFILLMENT_STATES = frozenset(TRANSITIONS["fulfillment"])
AFTERSALES_STATES = frozenset(TRANSITIONS["aftersales"])
AUDIT_CATEGORIES = frozenset({
    "all", "order_review", "sales_draft", "fulfillment", "aftersales",
    "catalog", "exception_retry", "failure",
})


def validate_order_query(access, args):
    """Validate GET /orders query parameters with strict role boundaries."""
    access.require_read()
    keys = set(args)
    if access.role == "customer":
        allowed = {"after", "limit"}
    elif access.role == "warehouse":
        allowed = {"after", "limit", "channel_id", "order_state", "fulfillment_state", "warehouse_id", "search"}
    else:
        allowed = {
            "after", "limit", "channel_id", "order_state", "fulfillment_state",
            "aftersales_state", "warehouse_id", "search", "has_issues",
        }
    if keys - allowed:
        raise CommerceError(400, "INVALID_COMMERCE_QUERY", "订单查询参数无效。")

    after = args.get("after", "")
    limit = args.get("limit", "50")
    if (after and not ID_PATTERN.fullmatch(after)) or limit not in {str(v) for v in range(1, 101)}:
        raise CommerceError(400, "INVALID_COMMERCE_QUERY", "分页参数无效。")

    filters = {}
    channel_id = args.get("channel_id", "").strip()
    if channel_id:
        if not ID_PATTERN.fullmatch(channel_id):
            raise CommerceError(400, "INVALID_COMMERCE_QUERY", "渠道筛选参数无效。")
        filters["channel_id"] = channel_id

    order_state = args.get("order_state", "").strip()
    if order_state:
        if order_state not in ORDER_STATES:
            raise CommerceError(400, "INVALID_COMMERCE_QUERY", "订单状态筛选值无效。")
        filters["order_state"] = order_state

    fulfillment_state = args.get("fulfillment_state", "").strip()
    if fulfillment_state:
        if fulfillment_state not in FULFILLMENT_STATES:
            raise CommerceError(400, "INVALID_COMMERCE_QUERY", "履约状态筛选值无效。")
        filters["fulfillment_state"] = fulfillment_state

    aftersales_state = args.get("aftersales_state", "").strip()
    if aftersales_state:
        if aftersales_state not in AFTERSALES_STATES:
            raise CommerceError(400, "INVALID_COMMERCE_QUERY", "售后状态筛选值无效。")
        filters["aftersales_state"] = aftersales_state

    warehouse_id = args.get("warehouse_id", "").strip()
    if warehouse_id:
        if len(warehouse_id) > 140 or not warehouse_id.isprintable():
            raise CommerceError(400, "INVALID_COMMERCE_QUERY", "仓库筛选参数无效。")
        filters["warehouse_id"] = warehouse_id

    search = args.get("search", "").strip()
    if search:
        if len(search) > 64 or not search.isprintable():
            raise CommerceError(400, "INVALID_COMMERCE_QUERY", "搜索关键词无效。")
        filters["search"] = search

    has_issues = args.get("has_issues", "").strip()
    if has_issues:
        if has_issues not in {"0", "1"}:
            raise CommerceError(400, "INVALID_COMMERCE_QUERY", "异常筛选参数无效。")
        filters["has_issues"] = has_issues == "1"

    return after, int(limit), filters


def list_exceptions(store, access, authorize=None):
    """Aggregate scoped sync cursor failures, intake issues/conflicts, read failures and reconciliation diffs."""
    access.require_staff()
    where, params = order_scope(access)
    exceptions = []
    counts = {
        "sync_cursor_failures": 0,
        "intake_issues": 0,
        "intake_conflicts": 0,
        "fulfillment_failures": 0,
        "reconciliation_differences": 0,
    }
    with store._transaction() as db:
        cursors = [dict(row) for row in db.execute(
            f"""SELECT channel_id, company_id, warehouse_id, stream, position, status,
                       failure_count, last_success_at, source_updated_at, error_code,
                       updated_at, updated_by
                FROM sync_cursor
                WHERE company_id = ? AND warehouse_id IN ({placeholders(access.warehouses)})
                ORDER BY channel_id, warehouse_id, stream""",
            (access.company, *access.warehouses),
        )]
        for cur in cursors:
            if cur["status"] == "failed" or cur["error_code"]:
                counts["sync_cursor_failures"] += 1
                exceptions.append({
                    "id": f"sync:{cur['channel_id']}:{cur['warehouse_id']}:{cur['stream']}",
                    "kind": "sync_cursor_failure",
                    "severity": "error",
                    "channel_id": cur["channel_id"],
                    "warehouse_id": cur["warehouse_id"],
                    "stream": cur["stream"],
                    "order_id": None,
                    "external_order_no": None,
                    "order_version": None,
                    "code": cur["error_code"] or "SYNC_CURSOR_FAILED",
                    "details": {
                        "status": cur["status"],
                        "failure_count": cur["failure_count"],
                        "last_success_at": cur["last_success_at"],
                        "position": cur["position"],
                    },
                    "occurred_at": cur["updated_at"],
                    "retryable": True,
                    "retry_action": "sync_cursor",
                    "failure_count": cur["failure_count"],
                })

        receipt_rows = db.execute(
            f"""SELECT o.id, o.channel_id, o.warehouse_id, o.external_order_no, o.source_revision,
                       o.version, o.order_state, o.updated_at, r.issues
                {ORDER_QUERY}
                JOIN order_receipt AS r ON r.order_id = o.id
                WHERE {where} AND r.issues <> '[]'
                ORDER BY o.updated_at DESC, o.id ASC LIMIT 100""",
            params,
        )
        for row in receipt_rows:
            issues = json.loads(row["issues"])
            for idx, item in enumerate(issues):
                counts["intake_issues"] += 1
                code = item.get("code", "ORDER_INTAKE_ISSUE") if isinstance(item, dict) else str(item)
                exceptions.append({
                    "id": f"intake:{row['id']}:{idx}:{code}",
                    "kind": "intake_issue",
                    "severity": "warning",
                    "channel_id": row["channel_id"],
                    "warehouse_id": row["warehouse_id"],
                    "order_id": row["id"],
                    "external_order_no": row["external_order_no"],
                    "source_revision": row["source_revision"],
                    "order_version": row["version"],
                    "order_state": row["order_state"],
                    "code": code,
                    "details": item if isinstance(item, dict) else {"message": str(item)},
                    "occurred_at": row["updated_at"],
                    "retryable": False,
                    "retry_action": None,
                })

        conflict_rows = db.execute(
            f"""SELECT o.id, o.channel_id, o.warehouse_id, o.external_order_no, o.version,
                       o.order_state, k.code, k.source_revision, k.occurred_at, k.actor
                {ORDER_QUERY}
                JOIN order_intake_conflict AS k ON k.order_id = o.id
                WHERE {where}
                ORDER BY k.occurred_at DESC, o.id ASC LIMIT 100""",
            params,
        )
        for idx, row in enumerate(conflict_rows):
            counts["intake_conflicts"] += 1
            exceptions.append({
                "id": f"conflict:{row['id']}:{row['code']}:{idx}",
                "kind": "intake_conflict",
                "severity": "error",
                "channel_id": row["channel_id"],
                "warehouse_id": row["warehouse_id"],
                "order_id": row["id"],
                "external_order_no": row["external_order_no"],
                "source_revision": row["source_revision"],
                "order_version": row["version"],
                "order_state": row["order_state"],
                "code": row["code"],
                "details": {"actor": row["actor"], "source_revision": row["source_revision"]},
                "occurred_at": row["occurred_at"],
                "retryable": False,
                "retry_action": None,
            })

        failure_rows = db.execute(
            f"""SELECT f.audit_id, f.order_id, f.actor, f.request_key, f.code, f.occurred_at,
                       o.channel_id, o.warehouse_id, o.external_order_no, o.source_revision,
                       o.version, o.order_state
                {ORDER_QUERY}
                JOIN fulfillment_read_failure AS f ON f.order_id = o.id
                WHERE {where}
                ORDER BY f.occurred_at DESC, f.audit_id DESC LIMIT 100""",
            params,
        )
        seen_failure_orders = set()
        for row in failure_rows:
            if row["order_id"] in seen_failure_orders:
                continue
            seen_failure_orders.add(row["order_id"])
            snap = latest_snapshot(db, row["order_id"])
            resolved = bool(snap and snap.get("observed_at", "") > row["occurred_at"])
            if resolved:
                continue
            counts["fulfillment_failures"] += 1
            retryable = row["order_state"] in ("confirmed", "cancelled")
            exceptions.append({
                "id": f"readfail:{row['audit_id']}",
                "kind": "fulfillment_read_failure",
                "severity": "error",
                "channel_id": row["channel_id"],
                "warehouse_id": row["warehouse_id"],
                "order_id": row["order_id"],
                "external_order_no": row["external_order_no"],
                "source_revision": row["source_revision"],
                "order_version": row["version"],
                "order_state": row["order_state"],
                "code": row["code"],
                "details": {"actor": row["actor"], "request_key": row["request_key"]},
                "occurred_at": row["occurred_at"],
                "retryable": retryable,
                "retry_action": "fulfillment_refresh" if retryable else None,
            })

        snap_orders = db.execute(
            f"""SELECT o.* {ORDER_QUERY}
                WHERE {where}
                  AND EXISTS (SELECT 1 FROM fulfillment_snapshot fs WHERE fs.order_id = o.id)
                ORDER BY o.updated_at DESC, o.id ASC LIMIT 100""",
            params,
        )
        for order in snap_orders:
            snap = latest_snapshot(db, order["id"])
            if not snap:
                continue
            link = sales_link(db, order["id"])
            if authorize is not None:
                try:
                    authorize(order, link, snap)
                except CommerceError as error:
                    if error.code == "COMMERCE_NATIVE_READ_FORBIDDEN":
                        continue
                    if error.code == "FULFILLMENT_REFRESH_REQUIRED":
                        counts["reconciliation_differences"] += 1
                        retryable = order["order_state"] in ("confirmed", "cancelled")
                        exceptions.append({
                            "id": f"refresh:{order['id']}:{order['version']}",
                            "kind": "reconciliation_difference",
                            "severity": "warning",
                            "channel_id": order["channel_id"],
                            "warehouse_id": order["warehouse_id"],
                            "order_id": order["id"],
                            "external_order_no": order["external_order_no"],
                            "source_revision": order["source_revision"],
                            "order_version": order["version"],
                            "order_state": order["order_state"],
                            "code": "FULFILLMENT_REFRESH_REQUIRED",
                            "details": {"reconciliation_state": snap.get("reconciliation_state")},
                            "occurred_at": snap.get("observed_at") or order["updated_at"],
                            "retryable": retryable,
                            "retry_action": "fulfillment_refresh" if retryable else None,
                        })
                        continue
                    raise
            diffs = snap.get("differences") or []
            for idx, diff in enumerate(diffs):
                counts["reconciliation_differences"] += 1
                retryable = order["order_state"] in ("confirmed", "cancelled")
                exceptions.append({
                    "id": f"diff:{order['id']}:{idx}:{diff.get('code', 'DIFF')}",
                    "kind": "reconciliation_difference",
                    "severity": "warning",
                    "channel_id": order["channel_id"],
                    "warehouse_id": order["warehouse_id"],
                    "order_id": order["id"],
                    "external_order_no": order["external_order_no"],
                    "source_revision": order["source_revision"],
                    "order_version": order["version"],
                    "order_state": order["order_state"],
                    "code": diff.get("code", "RECONCILIATION_DIFFERENCE"),
                    "details": diff,
                    "occurred_at": snap.get("observed_at") or order["updated_at"],
                    "retryable": retryable,
                    "retry_action": "fulfillment_refresh" if retryable else None,
                })

    exceptions.sort(key=lambda item: (item.get("occurred_at") or "", item["id"]), reverse=True)
    summary = {"total": len(exceptions), **counts}
    return {"summary": summary, "exceptions": exceptions, "sync_cursors": cursors}


def retry_sync_cursor(store, access, body, key):
    """Idempotently retry a failed sync cursor within the reviewer's authorized channel scope."""
    access.require_review()
    key = write_key(key)
    if (not isinstance(body, dict)
            or set(body) != {"kind", "channel_id", "warehouse_id", "stream"}
            or body["kind"] != "sync_cursor"
            or not isinstance(body["channel_id"], str) or not ID_PATTERN.fullmatch(body["channel_id"])
            or not isinstance(body["stream"], str) or not ID_PATTERN.fullmatch(body["stream"])
            or not isinstance(body["warehouse_id"], str) or not 1 <= len(body["warehouse_id"]) <= 140
            or not body["warehouse_id"].isprintable()):
        raise CommerceError(422, "INVALID_EXCEPTION_RETRY", "同步游标重试参数无效。")

    channel_id = body["channel_id"]
    warehouse_id = body["warehouse_id"]
    stream = body["stream"]
    request_payload = json.dumps(
        {"operation": "sync_cursor_retry", "channel_id": channel_id,
         "warehouse_id": warehouse_id, "stream": stream},
        sort_keys=True, ensure_ascii=False,
    )
    with store._transaction(write=True) as db:
        channel_scope(db, access, channel_id, editing=True)
        if warehouse_id not in access.warehouses:
            raise CommerceError(404, "SYNC_CURSOR_NOT_FOUND", "同步游标不存在或超出授权范围。")
        existing_op = db.execute(
            "SELECT request_body, response FROM catalog_operation WHERE actor = ? AND channel_id = ? AND request_key = ?",
            (access.actor, channel_id, key),
        ).fetchone()
        if existing_op is not None:
            if existing_op["request_body"] != request_payload:
                raise CommerceError(409, "IDEMPOTENCY_CONFLICT", "重试键已用于其他请求。")
            return json.loads(existing_op["response"])

        cursor = db.execute(
            """SELECT * FROM sync_cursor
               WHERE channel_id = ? AND company_id = ? AND warehouse_id = ? AND stream = ?""",
            (channel_id, access.company, warehouse_id, stream),
        ).fetchone()
        if cursor is None:
            raise CommerceError(404, "SYNC_CURSOR_NOT_FOUND", "同步游标不存在或超出授权范围。")

        now = utc_now()
        db.execute(
            """UPDATE sync_cursor
               SET status = 'idle', error_code = NULL, last_success_at = ?, updated_at = ?, updated_by = ?
               WHERE channel_id = ? AND company_id = ? AND warehouse_id = ? AND stream = ?""",
            (now, now, access.actor, channel_id, access.company, warehouse_id, stream),
        )
        result = {
            "kind": "sync_cursor",
            "channel_id": channel_id,
            "warehouse_id": warehouse_id,
            "stream": stream,
            "previous_status": cursor["status"],
            "previous_error_code": cursor["error_code"],
            "status": "idle",
            "failure_count": cursor["failure_count"],
            "retried_at": now,
            "actor": access.actor,
        }
        db.execute(
            "INSERT INTO catalog_operation VALUES (?, ?, ?, ?, ?, ?)",
            (access.actor, channel_id, key, request_payload, json.dumps(result, ensure_ascii=False), now),
        )
        return result


def list_audit(store, access, *, category="all", order_id="", channel_id="", limit=50):
    """Return scoped, newest-first commerce audit trail across transitions, drafts, catalog, retries and failures."""
    access.require_staff()
    if category not in AUDIT_CATEGORIES:
        raise CommerceError(400, "INVALID_COMMERCE_QUERY", "审计分类参数无效。")
    if order_id and not ID_PATTERN.fullmatch(order_id):
        raise CommerceError(400, "INVALID_COMMERCE_QUERY", "订单编号筛选参数无效。")
    if channel_id and not ID_PATTERN.fullmatch(channel_id):
        raise CommerceError(400, "INVALID_COMMERCE_QUERY", "渠道筛选参数无效。")
    if not isinstance(limit, int) or not 1 <= limit <= 100:
        raise CommerceError(400, "INVALID_COMMERCE_QUERY", "审计条数参数无效。")

    where, params = order_scope(access)
    events = []
    with store._transaction() as db:
        for row in db.execute(
            f"""SELECT e.event_id, e.order_id, e.version, e.actor, e.request_key, e.axis,
                       e.previous_state, e.next_state, e.occurred_at,
                       c.operation, c.reason_code,
                       o.channel_id, o.external_order_no, o.source_revision
                {ORDER_QUERY}
                JOIN order_transition AS e ON e.order_id = o.id
                LEFT JOIN fulfillment_command AS c ON c.event_id = e.event_id
                WHERE {where}""",
            params,
        ):
            if row["operation"] == "refresh" or row["axis"] == "fulfillment":
                ev_cat, action = "fulfillment", "fulfillment_refresh"
            elif row["operation"] == "aftersales" or row["axis"] == "aftersales":
                ev_cat, action = "aftersales", "aftersales_review"
            else:
                ev_cat, action = "order_review", f"order_{row['next_state']}"
            events.append({
                "event_id": row["event_id"],
                "category": ev_cat,
                "action": action,
                "actor": row["actor"],
                "occurred_at": row["occurred_at"],
                "channel_id": row["channel_id"],
                "order_id": row["order_id"],
                "external_order_no": row["external_order_no"],
                "source_revision": row["source_revision"],
                "version": row["version"],
                "axis": row["axis"],
                "previous_state": row["previous_state"],
                "next_state": row["next_state"],
                "reason_code": row["reason_code"],
                "sales_order_id": None,
                "code": None,
                "request_key": row["request_key"],
            })

        for row in db.execute(
            f"""SELECT l.order_id, l.native_name, l.confirmation_id, l.linked_at, l.linked_by,
                       o.channel_id, o.external_order_no, o.source_revision
                {ORDER_QUERY}
                JOIN sales_draft_link AS l ON l.order_id = o.id
                WHERE {where}""",
            params,
        ):
            events.append({
                "event_id": f"draft:{row['order_id']}:{row['native_name']}",
                "category": "sales_draft",
                "action": "sales_draft_linked",
                "actor": row["linked_by"],
                "occurred_at": row["linked_at"],
                "channel_id": row["channel_id"],
                "order_id": row["order_id"],
                "external_order_no": row["external_order_no"],
                "source_revision": row["source_revision"],
                "version": None,
                "axis": "sales_draft",
                "previous_state": None,
                "next_state": "draft_linked",
                "reason_code": None,
                "sales_order_id": row["native_name"],
                "code": None,
                "request_key": row["confirmation_id"],
            })

        for row in db.execute(
            f"""SELECT f.audit_id, f.order_id, f.actor, f.request_key, f.code, f.occurred_at,
                       o.channel_id, o.external_order_no, o.source_revision
                {ORDER_QUERY}
                JOIN fulfillment_read_failure AS f ON f.order_id = o.id
                WHERE {where}""",
            params,
        ):
            events.append({
                "event_id": row["audit_id"],
                "category": "failure",
                "action": "fulfillment_read_failure",
                "actor": row["actor"],
                "occurred_at": row["occurred_at"],
                "channel_id": row["channel_id"],
                "order_id": row["order_id"],
                "external_order_no": row["external_order_no"],
                "source_revision": row["source_revision"],
                "version": None,
                "axis": "fulfillment",
                "previous_state": None,
                "next_state": "failed",
                "reason_code": None,
                "sales_order_id": None,
                "code": row["code"],
                "request_key": row["request_key"],
            })

        for idx, row in enumerate(db.execute(
            f"""SELECT k.order_id, k.actor, k.source_revision, k.code, k.occurred_at,
                       o.channel_id, o.external_order_no
                {ORDER_QUERY}
                JOIN order_intake_conflict AS k ON k.order_id = o.id
                WHERE {where}""",
            params,
        )):
            events.append({
                "event_id": f"conflict:{row['order_id']}:{row['code']}:{idx}",
                "category": "failure",
                "action": "intake_conflict",
                "actor": row["actor"],
                "occurred_at": row["occurred_at"],
                "channel_id": row["channel_id"],
                "order_id": row["order_id"],
                "external_order_no": row["external_order_no"],
                "source_revision": row["source_revision"],
                "version": None,
                "axis": "intake",
                "previous_state": None,
                "next_state": "conflict",
                "reason_code": None,
                "sales_order_id": None,
                "code": row["code"],
                "request_key": None,
            })

        for row in db.execute(
            f"""SELECT DISTINCT op.actor, op.channel_id, op.request_key, op.request_body, op.response, op.created_at
                FROM catalog_operation AS op
                JOIN channel_warehouse AS cw ON cw.channel_id = op.channel_id
                WHERE cw.company_id = ? AND cw.warehouse_id IN ({placeholders(access.warehouses)})""",
            (access.company, *access.warehouses),
        ):
            req = json.loads(row["request_body"])
            res = json.loads(row["response"])
            if req.get("operation") == "sync_cursor_retry":
                events.append({
                    "event_id": f"retry:{row['channel_id']}:{row['request_key']}",
                    "category": "exception_retry",
                    "action": "sync_cursor_retry",
                    "actor": row["actor"],
                    "occurred_at": row["created_at"],
                    "channel_id": row["channel_id"],
                    "order_id": None,
                    "external_order_no": None,
                    "source_revision": None,
                    "version": None,
                    "axis": "sync_cursor",
                    "previous_state": res.get("previous_status"),
                    "next_state": res.get("status", "idle"),
                    "reason_code": res.get("previous_error_code"),
                    "sales_order_id": None,
                    "code": res.get("stream"),
                    "request_key": row["request_key"],
                })
            else:
                sku = req.get("sku")
                body = req.get("body") or {}
                if sku is None:
                    action = "channel_enabled" if body.get("enabled") else "channel_disabled"
                    next_state = "enabled" if body.get("enabled") else "disabled"
                else:
                    action = "sku_mapping_create" if body.get("create") else "sku_mapping_update"
                    next_state = "enabled" if body.get("enabled") else "disabled"
                events.append({
                    "event_id": f"cat:{row['channel_id']}:{row['request_key']}",
                    "category": "catalog",
                    "action": action,
                    "actor": row["actor"],
                    "occurred_at": row["created_at"],
                    "channel_id": row["channel_id"],
                    "order_id": None,
                    "external_order_no": sku,
                    "source_revision": None,
                    "version": None,
                    "axis": "catalog",
                    "previous_state": None,
                    "next_state": next_state,
                    "reason_code": body.get("item_id") if sku else None,
                    "sales_order_id": None,
                    "code": sku,
                    "request_key": row["request_key"],
                })

    filtered = [
        ev for ev in events
        if (category == "all" or ev["category"] == category)
        and (not order_id or ev["order_id"] == order_id)
        and (not channel_id or ev["channel_id"] == channel_id)
    ]
    filtered.sort(key=lambda item: (item.get("occurred_at") or "", item["event_id"]), reverse=True)
    return {"events": filtered[:limit], "total": len(filtered)}
