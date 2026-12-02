"""Frappe session adapter for Batch 14 internal commerce operations views."""

import os

import frappe

from .fulfillment import fulfill_command
from .fulfillment_native import authorize as authorize_native, read_native
from .model import CommerceError, ID_PATTERN
from .ops import list_audit, list_exceptions, retry_sync_cursor


def context_dto(store, access):
    """Build server-authoritative commerce capabilities for the current Desk user."""
    if access.role == "customer":
        raise CommerceError(403, "COMMERCE_FORBIDDEN", "内部电商管理仅向授权系统岗位开放。")
    is_staff = access.role == "staff"
    can_review = is_staff and access.can_review
    can_create_so = bool(can_review and frappe.has_permission("Sales Order", "create", user=access.actor))
    manageable_channels = []
    if can_review:
        with store._transaction() as db:
            rows = db.execute(
                "SELECT channel_id, warehouse_id FROM channel_warehouse WHERE company_id = ?",
                (access.company,),
            ).fetchall()
            by_channel = {}
            for row in rows:
                by_channel.setdefault(row["channel_id"], set()).add(row["warehouse_id"])
            granted = set(access.warehouses)
            manageable_channels = sorted(
                cid for cid, whs in by_channel.items() if whs and whs.issubset(granted)
            )

    realtime_enabled = os.environ.get("ERP_EXPANSION_REALTIME") == "1"
    realtime_push_allowed = False
    if realtime_enabled:
        company = os.environ.get("ERP_EXPANSION_REPORTS_COMPANY")
        warehouses = set(frappe.parse_json(os.environ.get("ERP_EXPANSION_REPORTS_WAREHOUSES") or "[]"))
        if company and warehouses:
            try:
                from hardware_erp.expansion_reports_native import NativeLedger

                realtime_push_allowed = bool(
                    NativeLedger(access.actor, company, warehouses).authorize({"id": "warehouse.movements"})
                )
            except Exception:
                realtime_push_allowed = False

    return {
        "user": access.actor,
        "role": access.role,
        "can_review": can_review,
        "company_id": access.company,
        "warehouse_ids": list(access.warehouses),
        "manageable_channel_ids": manageable_channels,
        "capabilities": {
            "view_channels": is_staff,
            "manage_channels": bool(manageable_channels),
            "view_mappings": is_staff,
            "manage_mappings": bool(manageable_channels),
            "view_orders": True,
            "review_orders": can_review,
            "create_sales_draft": can_create_so,
            "view_fulfillment": True,
            "view_native_fulfillment": is_staff,
            "refresh_fulfillment": can_review,
            "review_aftersales": can_review,
            "view_reconciliation": is_staff,
            "view_exceptions": is_staff,
            "retry_exceptions": can_review,
            "view_audit": is_staff,
        },
        "realtime": {
            "enabled": realtime_enabled,
            "push_allowed": realtime_push_allowed,
            "endpoint": "/api/business/v1/realtime/subscriptions",
            "actions_endpoint": "/api/business/v1/realtime/actions",
            "poll_seconds": 30,
            "stale_seconds": 60,
        },
        "synthetic_preview": True,
    }


def dispatch_ops(store, access, method, parts, args, read_json_body):
    if method == "GET" and parts == ["context"]:
        if args:
            raise CommerceError(400, "INVALID_COMMERCE_QUERY", "上下文接口不接受查询参数。")
        return context_dto(store, access)

    if method == "GET" and parts == ["exceptions"]:
        if args:
            raise CommerceError(400, "INVALID_COMMERCE_QUERY", "异常查询不接受参数。")

        def check(order, link, snapshot):
            authorize_native(order, link, snapshot, access)

        return list_exceptions(store, access, authorize=check)

    if method == "POST" and parts == ["exceptions", "retry"]:
        if args:
            raise CommerceError(400, "INVALID_COMMERCE_QUERY", "重试接口不接受查询参数。")
        body = read_json_body()
        if not isinstance(body, dict) or body.get("kind") not in ("sync_cursor", "fulfillment_refresh"):
            raise CommerceError(422, "INVALID_EXCEPTION_RETRY", "请提供有效的异常重试类型。")
        key = frappe.get_request_header("Idempotency-Key")
        if body["kind"] == "sync_cursor":
            return retry_sync_cursor(store, access, body, key)
        order_id = body.get("order_id")
        expected_version = body.get("expected_version")
        if (set(body) != {"kind", "order_id", "expected_version"}
                or not isinstance(order_id, str) or not ID_PATTERN.fullmatch(order_id)
                or type(expected_version) is not int or expected_version < 1):
            raise CommerceError(422, "INVALID_EXCEPTION_RETRY", "履约重试参数无效。")

        def check(order, link, snapshot):
            authorize_native(order, link, snapshot, access)

        def read(order, lines, link, previous):
            return read_native(order, lines, link, previous, access)

        result = fulfill_command(
            store, access, order_id, "refresh",
            {"expected_version": expected_version}, key, read, check,
        )
        return {"kind": "fulfillment_refresh", **result}

    if method == "GET" and parts == ["audit"]:
        if set(args) - {"category", "order_id", "channel_id", "limit"}:
            raise CommerceError(400, "INVALID_COMMERCE_QUERY", "审计查询参数无效。")
        limit_raw = args.get("limit", "50")
        if limit_raw not in {str(v) for v in range(1, 101)}:
            raise CommerceError(400, "INVALID_COMMERCE_QUERY", "审计条数参数无效。")
        return list_audit(
            store, access,
            category=args.get("category", "all").strip() or "all",
            order_id=args.get("order_id", "").strip(),
            channel_id=args.get("channel_id", "").strip(),
            limit=int(limit_raw),
        )

    raise CommerceError(404, "NOT_FOUND", "找不到此功能。")
