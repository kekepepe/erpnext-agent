"""Route order intake using the current Frappe session and catalog authorization."""

from dataclasses import replace
import json
import os

import frappe
from frappe.permissions import get_user_permissions

from .catalog_native import catalog_row, utc
from .intake import check_signature, receive_order, write_key
from .model import CommerceError, ID_PATTERN


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return result


def dispatch_intake(store, access, channel_id, config):
    if not ID_PATTERN.fullmatch(channel_id):
        raise CommerceError(404, "NOT_FOUND", "找不到此功能。")
    if frappe.request.args:
        raise CommerceError(400, "INVALID_COMMERCE_QUERY", "接单入口不接受查询参数。")
    if frappe.request.mimetype != "application/json":
        raise CommerceError(415, "JSON_REQUIRED", "请发送 JSON 格式的订单。")
    key = write_key(frappe.get_request_header("Idempotency-Key"))
    raw = frappe.request.get_data()
    if len(raw) > 65536:
        raise CommerceError(413, "PAYLOAD_TOO_LARGE", "订单请求尺寸超出限制。")

    mock_customer = config.get("mock_receivers", {}).get(channel_id)
    if mock_customer and access.role != "customer":
        access.require_review()
        check_signature(os.environ.get("ERP_EXPANSION_MOCK_ORDER_SECRET"), channel_id, key,
                        frappe.get_request_header("X-Commerce-Timestamp"),
                        frappe.get_request_header("X-Commerce-Signature"), raw, utc())
    else:
        mock_customer = None
    try:
        body = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
    except (ValueError, RecursionError):
        raise CommerceError(400, "INVALID_REQUEST", "订单 JSON 格式无效。") from None

    permissions = get_user_permissions(access.actor) or {}
    quote_access = replace(access, customers=(mock_customer,)) if mock_customer else access

    def snapshot(channel, mapping, policy, warehouse, requested):
        return catalog_row(channel, mapping, policy, (warehouse,), quote_access, permissions, requested)

    return receive_order(store, access, channel_id, body, key, mock_customer, snapshot)
