"""Frappe session adapter for the disposable commerce preview."""

import json
import os
from pathlib import Path
import sqlite3

import frappe
from frappe.permissions import get_user_permissions

from .model import Access, CommerceError, ID_PATTERN
from .store import CommerceStore


def fixture():
    return json.loads(Path(os.environ["ERP_EXPANSION_COMMERCE_FIXTURE"]).read_text(encoding="utf-8"))


def site_store():
    if os.environ.get("ERP_EXPANSION_COMMERCE") != "1":
        raise CommerceError(404, "COMMERCE_DISABLED", "电商预览未启用。")
    return CommerceStore(frappe.get_site_path("private", "commerce", "commerce-v1.sqlite3"))


def migrate():
    """Operator-only bench command. Never registered as a web method."""
    return site_store().migrate()


def seed_synthetic():
    """Operator-only bench command against the isolated site."""
    return site_store().seed_synthetic(fixture())


def native_values(permissions, doctype, document):
    grants = permissions.get(doctype, [])
    if not grants:
        return None
    return {grant["doc"] for grant in grants
            if grant.get("doc") and grant.get("applicable_for") in (None, "", document, doctype)}


def resolve_access(operator, config):
    user = frappe.get_cached_doc("User", operator)
    denied = CommerceError(403, "COMMERCE_FORBIDDEN", "当前身份没有电商数据权限。")
    if not user.enabled:
        raise denied
    roles = set(frappe.get_roles(operator))
    can_review = False
    customers = None
    if user.user_type == "Website User":
        customer = config["customer_accounts"].get(operator)
        if not customer:
            raise denied
        role, document, customers = "customer", "Sales Order", {customer}
    elif user.user_type == "System User":
        if roles & {"Administrator", "System Manager", "Sales Manager", "Sales User"} and frappe.has_permission(
            "Sales Order", "read", user=operator
        ):
            role, document = "staff", "Sales Order"
            can_review = bool(roles & {"Administrator", "System Manager", "Sales Manager"})
        elif roles & {"Stock Manager", "Stock User"} and frappe.has_permission(
            "Delivery Note", "read", user=operator
        ):
            role, document = "warehouse", "Delivery Note"
        else:
            raise denied
    else:
        raise denied

    company = config["company_id"]
    warehouses = set(config["warehouse_ids"])
    permissions = get_user_permissions(operator) or {}
    company_grants = native_values(permissions, "Company", document)
    if company_grants is not None and company not in company_grants:
        raise denied
    warehouse_grants = native_values(permissions, "Warehouse", document)
    if warehouse_grants is not None:
        warehouses &= warehouse_grants
    customer_grants = native_values(permissions, "Customer", document)
    if customer_grants is not None:
        customers = customer_grants if customers is None else customers & customer_grants
    access = Access(operator, role, company, tuple(sorted(warehouses)),
                    None if customers is None else tuple(sorted(customers)), can_review)
    access.require_read()
    return access


def dispatch(method, route, read_json_body):
    store = site_store()
    operator = getattr(frappe.session, "user", None)
    if not operator or operator == "Guest":
        raise CommerceError(401, "UNAUTHORIZED", "请先登录。")

    origin = frappe.get_request_header("Origin")
    expected_origin = os.environ.get("ERP_EXPANSION_COMMERCE_ORIGIN")
    if (not expected_origin or (origin is not None and origin != expected_origin)
            or frappe.get_request_header("Sec-Fetch-Site") in {"cross-site", "same-site"}):
        raise CommerceError(403, "COMMERCE_ORIGIN_FORBIDDEN", "请求来源未通过同源校验。")

    if method == "POST":
        token = getattr(frappe.session.data, "csrf_token", None)
        if not token or frappe.get_request_header("X-Frappe-CSRF-Token") != token:
            raise CommerceError(403, "CSRF_REQUIRED", "缺少或无效的会话安全令牌。")

    parts = route.split("/")
    try:
        config = fixture()
        access = resolve_access(operator, config)
        if method == "GET" and len(parts) == 3 and parts[0] == "channels" and parts[2] == "order-session":
            from .catalog import channel_scope

            if not ID_PATTERN.fullmatch(parts[1]) or frappe.request.args:
                raise CommerceError(400, "INVALID_COMMERCE_QUERY", "接单会话参数无效。")
            with store._transaction() as db:
                channel_scope(db, access, parts[1], catalog=True)
            return {"csrf_token": frappe.sessions.get_csrf_token()}
        if method == "POST" and len(parts) == 3 and parts[0] == "channels" and parts[2] == "orders":
            from .intake_native import dispatch_intake

            return dispatch_intake(store, access, parts[1], config)
        if len(parts) >= 3 and parts[0] == "channels":
            from .catalog_native import dispatch_catalog

            return dispatch_catalog(store, access, method, parts, frappe.request.args, read_json_body)
        if method == "GET" and parts == ["channels"]:
            return {"channels": store.channels(access)}
        if parts in (["context"], ["exceptions"], ["exceptions", "retry"], ["audit"]):
            from .ops_native import dispatch_ops

            return dispatch_ops(store, access, method, parts, frappe.request.args, read_json_body)
        if method == "GET" and parts == ["reconciliation"]:
            from .fulfillment_native import reconciliation

            return reconciliation(store, access, frappe.request.args)
        if method == "GET" and parts == ["orders"]:
            from .ops import validate_order_query

            after, limit, filters = validate_order_query(access, frappe.request.args)
            return store.orders(access, after=after, limit=limit, filters=filters)
        if len(parts) in (2, 3) and parts[0] == "orders" and ID_PATTERN.fullmatch(parts[1]):
            order_id = parts[1]
            if method == "GET" and len(parts) == 2:
                return store.order(access, order_id)
            if method == "POST" and parts[2:] == ["review"]:
                return store.review(access, order_id, read_json_body(), frappe.get_request_header("Idempotency-Key"))
            if len(parts) == 3 and parts[2] in {"fulfillment", "aftersales"}:
                from .fulfillment_native import dispatch_order

                return dispatch_order(store, access, method, order_id, parts[2], read_json_body)
            if method == "POST" and parts[2:] == ["sales-draft"]:
                from .sales_draft_native import bridge

                return bridge(store, access, order_id, read_json_body(), frappe.get_request_header("Idempotency-Key"))
        raise CommerceError(404, "NOT_FOUND", "找不到此功能。")
    except (OSError, sqlite3.Error) as error:
        raise CommerceError(503, "COMMERCE_STORE_UNAVAILABLE", "电商存储暂不可用。") from error
