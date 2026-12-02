"""Standalone same-origin synthetic B2B ordering portal route (/b2b-order)."""

import hashlib
import json
import os
from pathlib import Path

import frappe

no_cache = 1
DEFAULT_CHANNEL_ID = "synthetic-b2b"


def _asset_url(rel_path):
    public_root = Path(__file__).resolve().parent.parent / "public"
    target = public_root / rel_path
    digest = hashlib.sha256(target.read_bytes()).hexdigest()[:16] if target.is_file() else "dev"
    return f"/assets/erpnext_zh/{rel_path}?v={digest}"


def _authorize_b2b_customer(operator, channel_id=DEFAULT_CHANNEL_ID):
    """Verify current Website User session is an authorized B2B customer on the server.

    Never exposes internal customer_id, warehouse_id, company_id, or item_id to the client.
    """
    from hardware_erp.commerce.catalog import channel_scope
    from hardware_erp.commerce.model import CommerceError
    from hardware_erp.commerce.native import fixture, resolve_access, site_store

    try:
        store = site_store()
        config = fixture()
        access = resolve_access(operator, config)
        if access.role != "customer":
            return False, "B2B_CUSTOMER_ONLY", "B2B 客户下单入口仅向已授权绑定的合成客户账号开放。"
        with store._transaction() as db:
            channel, _warehouses = channel_scope(db, access, channel_id, catalog=True)
        return True, None, channel.get("label") or channel_id
    except CommerceError as err:
        return False, err.code, str(err)
    except Exception:
        return False, "COMMERCE_UNAVAILABLE", "合成 B2B 服务暂不可用。"


def _safe_json(payload):
    return json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c")


def get_context(context):
    context.no_header = 1
    context.no_footer = 1
    context.title = "五金进销存 · 合成 B2B 客户下单入口"
    context.css_url = _asset_url("expansion/b2b_portal.css")
    context.i18n_js_url = _asset_url("expansion/i18n.js")
    context.client_js_url = _asset_url("expansion/commerce_client.js")
    context.portal_js_url = _asset_url("expansion/b2b_portal.js")

    if os.environ.get("ERP_EXPANSION_COMMERCE") != "1":
        context.http_status_code = 404
        bootstrap = {
            "channelId": DEFAULT_CHANNEL_ID,
            "channelLabel": DEFAULT_CHANNEL_ID,
            "accessState": "disabled",
            "deniedCode": "COMMERCE_DISABLED",
            "deniedMessage": "合成 B2B 下单入口当前未启用。",
            "userEmail": None,
            "userLabel": None,
            "isSystemUser": False,
            "syntheticPreview": True,
        }
        context.bootstrap_json = _safe_json(bootstrap)
        return context

    operator = getattr(frappe.session, "user", None)
    if not operator or operator == "Guest":
        frappe.local.flags.redirect_location = "/login?redirect-to=/b2b-order"
        raise frappe.Redirect

    user_info = frappe.db.get_value("User", operator, ["user_type", "full_name"], as_dict=True) or {}
    is_system_user = user_info.get("user_type") == "System User"
    user_label = user_info.get("full_name") or operator

    allowed, error_code, detail = _authorize_b2b_customer(operator, DEFAULT_CHANNEL_ID)
    if not allowed:
        context.http_status_code = 403
        bootstrap = {
            "channelId": DEFAULT_CHANNEL_ID,
            "channelLabel": DEFAULT_CHANNEL_ID,
            "accessState": "denied",
            "deniedCode": error_code or "COMMERCE_FORBIDDEN",
            "deniedMessage": detail or "当前会话无权访问合成 B2B 客户下单入口。",
            "userEmail": operator,
            "userLabel": user_label,
            "isSystemUser": is_system_user,
            "syntheticPreview": True,
        }
        context.bootstrap_json = _safe_json(bootstrap)
        return context

    context.http_status_code = 200
    bootstrap = {
        "channelId": DEFAULT_CHANNEL_ID,
        "channelLabel": detail or "合成 B2B",
        "accessState": "allowed",
        "deniedCode": None,
        "deniedMessage": None,
        "userEmail": operator,
        "userLabel": user_label,
        "isSystemUser": False,
        "syntheticPreview": True,
    }
    context.bootstrap_json = _safe_json(bootstrap)
    return context
