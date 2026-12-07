"""Same-origin Business API v1 adapter for W6 Purchase Receipt and Delivery Note drafts."""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

import frappe

from hardware_erp.approval import MAKERS, P0_COMPANY
from hardware_erp.business_api_setup import AUDIT_TABLE, IDEMPOTENCY_TABLE
from hardware_erp.view_presets import (
    check_write_against_preset,
    filter_draft_by_preset,
    list_presets,
    resolve_effective_preset,
    upsert_preset,
)


KINDS = {
    "purchase_receipt": {
        "doctype": "Purchase Receipt",
        "partner_doctype": "Supplier",
        "partner_field": "supplier",
        "partner_name_field": "supplier_name",
        "item_flag": "is_purchase_item",
        "source_doctype": "Purchase Order",
        "source_ref_field": "purchase_order",
        "source_item_ref_field": "purchase_order_item",
        "fulfilled_qty_field": "received_qty",
        "per_fulfilled_field": "per_received",
    },
    "sales_delivery": {
        "doctype": "Delivery Note",
        "partner_doctype": "Customer",
        "partner_field": "customer",
        "partner_name_field": "customer_name",
        "item_flag": "is_sales_item",
        "source_doctype": "Sales Order",
        "source_ref_field": "against_sales_order",
        "source_item_ref_field": "so_detail",
        "fulfilled_qty_field": "delivered_qty",
        "per_fulfilled_field": "per_delivered",
    },
}
DOCTYPE_TO_KIND = {spec["doctype"]: kind for kind, spec in KINDS.items()}
QUANTITY_RE = re.compile(r"^(?:0|[1-9][0-9]{0,8})(?:\.[0-9]{1,6})?$")
IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
MAX_BODY_BYTES = 65536


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, issues: list[dict] | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.error = {"code": code, "message": message, "issues": issues or []}


def canonical_digest(payload: dict) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def format_quantity(value) -> str:
    try:
        dec = Decimal(str(value)).normalize()
    except (InvalidOperation, TypeError, ValueError):
        return "0"
    if dec == dec.to_integral():
        return str(dec.quantize(Decimal("1")))
    text = format(dec, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def parse_route(route: str | None) -> tuple[str, str | None] | None:
    cleaned = (route or "").strip("/")
    if cleaned.startswith("commerce/"):
        return ("commerce", cleaned[len("commerce/"):])
    if cleaned == "entry-options":
        return ("entry_options", None)
    if cleaned == "source-orders":
        return ("source_orders", None)
    if cleaned == "price-quote":
        return ("price_quote", None)
    if cleaned == "view-presets":
        return ("view_presets", None)
    if cleaned == "realtime/subscriptions":
        return ("realtime_subscription", None)
    if cleaned == "realtime/actions":
        return ("realtime_actions", None)
    if cleaned == "reports/query":
        return ("report_query", None)
    if cleaned == "reports/export-compat-options":
        return ("export_compat_options", None)
    if cleaned in {"reports/sales-order-management", "reports/sales-order-management/xlsx"}:
        return ("sales_order_management", cleaned)
    if cleaned in {"reports/purchase-item-summary", "reports/purchase-item-summary/xlsx"}:
        return ("purchase_item_summary", cleaned)
    if cleaned in {"reports/stock-movement-documents", "reports/stock-movement-documents/xlsx"}:
        return ("stock_movement_documents", cleaned)
    if cleaned == "drafts":
        return ("drafts", None)
    if cleaned.startswith("drafts/"):
        draft_id = cleaned[len("drafts/"):]
        if draft_id and "/" not in draft_id and len(draft_id) <= 140:
            return ("draft", draft_id)
    return None


def validate_payload_shape(body, updating: bool) -> None:
    if not isinstance(body, dict):
        raise ApiError(400, "INVALID_REQUEST", "草稿应为 JSON 对象。")
    kind = body.get("kind")
    if not isinstance(kind, str) or kind not in KINDS:
        raise ApiError(400, "INVALID_KIND", "请选择采购入库或销售出库。")

    issues: list[dict] = []

    def issue(path: str, message: str) -> None:
        issues.append({"path": path, "message": message})

    allowed_fields = {"kind", "companyId", "partnerId", "postingDate", "lines"}
    if updating:
        allowed_fields.add("revision")
    for extra in sorted(body.keys() - allowed_fields):
        issue(extra, "此字段不在录单范围内。")

    if not isinstance(body.get("companyId"), str) or not body.get("companyId"):
        issue("companyId", "请选择有效选项。")
    if not isinstance(body.get("partnerId"), str) or not body.get("partnerId"):
        issue("partnerId", "请选择有效选项。")

    posting_date = body.get("postingDate")
    try:
        if not isinstance(posting_date, str) or date.fromisoformat(posting_date).isoformat() != posting_date:
            raise ValueError
    except ValueError:
        issue("postingDate", "请输入有效的单据日期。")

    revision = body.get("revision")
    if updating and (type(revision) is not int or revision < 1):
        issue("revision", "缺少有效的草稿版本。")

    lines = body.get("lines")
    if not isinstance(lines, list) or not 1 <= len(lines) <= 100:
        issue("lines", "请输入 1 至 100 行商品。")
    else:
        for index, line in enumerate(lines):
            path = f"lines.{index}"
            if not isinstance(line, dict):
                issue(path, "商品行格式无效。")
                continue
            for extra in sorted(line.keys() - {"productId", "warehouseId", "quantity", "sourceOrderId", "sourceOrderItemId"}):
                issue(f"{path}.{extra}", "此字段不在录单范围内。")
            src_order = line.get("sourceOrderId")
            src_item = line.get("sourceOrderItemId")
            if src_order is not None or src_item is not None:
                if not isinstance(src_order, str) or not src_order.strip():
                    issue(f"{path}.sourceOrderId", "缺少有效的来源订单号。")
                if not isinstance(src_item, str) or not src_item.strip():
                    issue(f"{path}.sourceOrderItemId", "缺少有效的来源订单行标识。")
            if not isinstance(line.get("productId"), str) or not line.get("productId"):
                issue(f"{path}.productId", "请选择有效选项。")
            if not isinstance(line.get("warehouseId"), str) or not line.get("warehouseId"):
                issue(f"{path}.warehouseId", "请选择有效选项。")
            quantity = line.get("quantity")
            if (
                not isinstance(quantity, str)
                or not QUANTITY_RE.fullmatch(quantity)
                or not quantity.replace(".", "").strip("0")
            ):
                issue(f"{path}.quantity", "数量须大于零，整数最多九位，小数最多六位。")

    if issues:
        raise ApiError(422, "VALIDATION_ERROR", "请修正录单内容。", issues)


def serialize_draft(doc, kind: str) -> dict:
    spec = KINDS[kind]
    lines = []
    for row in (doc.get("items") or []):
        entry = {
            "productId": row.item_code,
            "warehouseId": row.warehouse,
            "quantity": format_quantity(row.qty),
        }
        src_order = row.get(spec["source_ref_field"])
        src_item = row.get(spec["source_item_ref_field"])
        if src_order:
            entry["sourceOrderId"] = src_order
        if src_item:
            entry["sourceOrderItemId"] = src_item
        lines.append(entry)
    return {
        "id": doc.name,
        "kind": kind,
        "companyId": doc.company,
        "partnerId": doc.get(spec["partner_field"]),
        "postingDate": str(doc.posting_date),
        "lines": lines,
        "revision": max(int(doc.get("custom_w6_revision") or 0), 1),
        "status": "draft",
    }


def _json_response(status: int, payload: dict):
    from werkzeug.wrappers import Response

    body = json.dumps(payload, ensure_ascii=False)
    return Response(
        body,
        status=status,
        mimetype="application/json",
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def _record_audit(operator: str, operation: str, doctype: str, doc_id: str, status: int, code: str, commit: bool = False) -> None:
    import frappe

    try:
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        frappe.db.sql(
            f"""
            INSERT INTO `{AUDIT_TABLE}`
                (`operator`, `created_at`, `operation`, `doctype`, `doc_id`, `http_status`, `result_code`)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (operator or "Guest", now, operation, doctype or "", doc_id or "", int(status), code[:64]),
        )
        if commit:
            frappe.db.commit()
    except Exception:
        pass


def _require_auth(is_write: bool) -> str:
    import frappe

    user = getattr(frappe.session, "user", None)
    if not user or user == "Guest":
        raise ApiError(401, "UNAUTHORIZED", "请先登录。")
    if frappe.db.get_value("User", user, "user_type") != "System User":
        raise ApiError(403, "FORBIDDEN", "仅系统用户可使用录单接口。")
    if is_write and not frappe.conf.get("ignore_csrf"):
        saved_token = getattr(getattr(frappe.session, "data", None), "csrf_token", None)
        sent_token = frappe.get_request_header("X-Frappe-CSRF-Token")
        if saved_token and sent_token != saved_token:
            raise ApiError(403, "CSRF_REQUIRED", "缺少或无效的会话安全令牌。")
    return user


def _user_restricted_values(user: str, allow_doctype: str) -> set[str] | None:
    import frappe.permissions

    user_perms = frappe.permissions.get_user_permissions(user) or {}
    entries = user_perms.get(allow_doctype) or []
    if not entries:
        return None
    return {entry["doc"] for entry in entries if entry.get("doc")}


def _can_create_draft(doctype: str, companies: list[dict]) -> bool:
    import frappe

    if not frappe.has_permission(doctype, "create"):
        return False
    roles = set(frappe.get_roles())
    if MAKERS[doctype] in roles:
        return True
    return any(company["id"] == P0_COMPANY for company in companies)


def _handle_entry_options(kind: str | None) -> tuple[int, dict, str, str]:
    import frappe

    if not isinstance(kind, str) or kind not in KINDS:
        raise ApiError(400, "INVALID_KIND", "请选择采购入库或销售出库。")
    spec = KINDS[kind]
    doctype = spec["doctype"]
    if not frappe.has_permission(doctype, "read"):
        raise ApiError(403, "FORBIDDEN", "当前身份无权访问此类单据。")

    raw_companies = frappe.get_list(
        "Company",
        fields=["name", "company_name"],
        order_by="name asc",
        limit_page_length=100,
    )
    companies = [{"id": row["name"], "label": row.get("company_name") or row["name"]} for row in raw_companies]
    company_ids = {row["id"] for row in companies}

    raw_partners = frappe.get_list(
        spec["partner_doctype"],
        filters={"disabled": 0},
        fields=["name", spec["partner_name_field"]],
        order_by="name asc",
        limit_page_length=500,
    )
    partners = [
        {"id": row["name"], "label": row.get(spec["partner_name_field"]) or row["name"]}
        for row in raw_partners
    ]

    raw_warehouses = frappe.get_list(
        "Warehouse",
        filters={"is_group": 0, "disabled": 0},
        fields=["name", "warehouse_name", "company"],
        order_by="name asc",
        limit_page_length=500,
    )
    warehouses = [
        {"id": row["name"], "label": row.get("warehouse_name") or row["name"]}
        for row in raw_warehouses
        if not company_ids or row.get("company") in company_ids
    ]

    raw_products = frappe.get_list(
        "Item",
        filters={"disabled": 0, "is_stock_item": 1, spec["item_flag"]: 1},
        fields=[
            "name",
            "item_name",
            "custom_trade_name_en",
            "custom_trade_specification",
            "custom_trade_model",
            "stock_uom",
        ],
        order_by="name asc",
        limit_page_length=5000,
    )
    products = [
        {
            "id": row["name"],
            "label": row.get("item_name") or row["name"],
            "englishName": row.get("custom_trade_name_en") or "",
            "specification": row.get("custom_trade_specification") or "",
            "model": row.get("custom_trade_model") or "",
            "uom": row.get("stock_uom") or "",
        }
        for row in raw_products
    ]

    can_save_native = _can_create_draft(doctype, companies)
    view_preset = resolve_effective_preset(list_presets(kind), set(frappe.get_roles()), can_save_native)

    data = {
        "companies": companies,
        "partners": partners,
        "warehouses": warehouses,
        "products": products,
        "defaults": {
            "companyId": companies[0]["id"] if companies else "",
            "postingDate": date.today().isoformat(),
        },
        "capabilities": {
            "saveDraft": "saveDraft" in view_preset["actions"],
        },
        "viewPreset": view_preset,
    }
    return 200, {"data": data}, doctype, ""


def _locate_draft(draft_id: str, for_update: bool = False):
    import frappe

    for kind, spec in KINDS.items():
        doctype = spec["doctype"]
        if frappe.db.exists(doctype, draft_id):
            doc = frappe.get_doc(doctype, draft_id, for_update=for_update)
            if not doc.has_permission("read"):
                raise ApiError(404, "DRAFT_NOT_FOUND", "找不到草稿或无权访问。")
            return doc, kind
    raise ApiError(404, "DRAFT_NOT_FOUND", "找不到草稿或无权访问。")


def _handle_source_orders(operator: str, kind: str | None) -> tuple[int, dict, str, str]:
    if not isinstance(kind, str) or kind not in KINDS:
        raise ApiError(400, "INVALID_KIND", "请选择采购入库或销售出库。")
    spec = KINDS[kind]
    doctype = spec["doctype"]
    source_doctype = spec["source_doctype"]
    if not frappe.has_permission(doctype, "read") or not frappe.has_permission(source_doctype, "read"):
        raise ApiError(403, "FORBIDDEN", "当前身份无权查看来源订单。")

    allowed_warehouses = _user_restricted_values(operator, "Warehouse")
    raw_orders = frappe.get_list(
        source_doctype,
        filters={
            "docstatus": 1,
            "status": ["not in", ["Closed", "Completed", "Cancelled"]],
        },
        fields=["name", "company", spec["partner_field"], "transaction_date", "status"],
        order_by="transaction_date desc, name desc",
        limit_page_length=100,
    )

    fulfilled_field = spec["fulfilled_qty_field"]
    orders = []
    for header in raw_orders:
        doc = frappe.get_doc(source_doctype, header["name"])
        if not doc.has_permission("read"):
            continue
        open_lines = []
        for row in (doc.get("items") or []):
            ordered = Decimal(str(row.qty or 0))
            fulfilled = Decimal(str(row.get(fulfilled_field) or 0))
            remaining = ordered - fulfilled
            if remaining <= 0:
                continue
            wh = row.get("warehouse") or ""
            if allowed_warehouses is not None and wh and wh not in allowed_warehouses:
                continue
            open_lines.append({
                "sourceOrderId": doc.name,
                "sourceOrderItemId": row.name,
                "productId": row.item_code,
                "warehouseId": wh,
                "orderedQty": format_quantity(ordered),
                "fulfilledQty": format_quantity(fulfilled),
                "remainingQty": format_quantity(remaining),
            })
        if open_lines:
            orders.append({
                "id": doc.name,
                "companyId": doc.company,
                "partnerId": doc.get(spec["partner_field"]),
                "transactionDate": str(doc.transaction_date),
                "status": doc.status,
                "lines": open_lines,
            })

    return 200, {"data": {"orders": orders}}, source_doctype, ""


def _validate_source_links(body: dict, spec: dict) -> dict[tuple[str, str], dict]:
    """Validate optional sourceOrderId/sourceOrderItemId links and return source row metadata."""
    linked_lines = [
        (idx, line) for idx, line in enumerate(body["lines"]) if line.get("sourceOrderId")
    ]
    if not linked_lines:
        return {}

    source_doctype = spec["source_doctype"]
    if not frappe.has_permission(source_doctype, "read"):
        raise ApiError(403, "FORBIDDEN", "当前身份无权关联来源订单。")

    issues: list[dict] = []
    loaded_orders: dict[str, object] = {}
    row_totals: dict[tuple[str, str], Decimal] = {}
    source_meta: dict[tuple[str, str], dict] = {}
    fulfilled_field = spec["fulfilled_qty_field"]

    for idx, line in linked_lines:
        src_id = line["sourceOrderId"]
        src_item_id = line["sourceOrderItemId"]
        if src_id not in loaded_orders:
            if not frappe.db.exists(source_doctype, src_id):
                issues.append({"path": f"lines.{idx}.sourceOrderId", "message": "来源订单不存在。"})
                continue
            src_doc = frappe.get_doc(source_doctype, src_id)
            if not src_doc.has_permission("read"):
                raise ApiError(403, "FORBIDDEN", "无权访问所选来源订单。")
            loaded_orders[src_id] = src_doc
        src_doc = loaded_orders[src_id]

        if int(src_doc.docstatus) != 1 or src_doc.status in ("Closed", "Completed", "Cancelled"):
            issues.append({"path": f"lines.{idx}.sourceOrderId", "message": "来源订单未批准或已关闭，不能生成后续单据。"})
            continue
        if src_doc.company != body["companyId"] or src_doc.get(spec["partner_field"]) != body["partnerId"]:
            issues.append({"path": f"lines.{idx}.sourceOrderId", "message": "来源订单的公司或往来单位与当前单据不一致。"})
            continue

        matched_row = next((r for r in (src_doc.get("items") or []) if r.name == src_item_id), None)
        if matched_row is None:
            issues.append({"path": f"lines.{idx}.sourceOrderItemId", "message": "找不到对应的来源订单商品行。"})
            continue
        if matched_row.item_code != line["productId"]:
            issues.append({"path": f"lines.{idx}.productId", "message": "商品与来源订单行不一致。"})
            continue

        remaining = Decimal(str(matched_row.qty or 0)) - Decimal(str(matched_row.get(fulfilled_field) or 0))
        key = (src_id, src_item_id)
        row_totals[key] = row_totals.get(key, Decimal("0")) + Decimal(line["quantity"])
        if remaining <= 0 or row_totals[key] > remaining:
            issues.append({"path": f"lines.{idx}.quantity", "message": f"数量超过来源订单剩余待收发数量（剩余 {format_quantity(max(remaining, Decimal('0')))}）。"})
            continue

        source_meta[key] = {
            "rate": matched_row.rate,
            "uom": matched_row.uom,
            "conversion_factor": matched_row.conversion_factor,
        }

    if issues:
        raise ApiError(422, "VALIDATION_ERROR", "来源订单关联校验未通过。", issues)
    return source_meta


def _handle_get_draft(draft_id: str) -> tuple[int, dict, str, str]:
    doc, kind = _locate_draft(draft_id, for_update=False)
    if int(doc.docstatus) != 0 or int(doc.get("is_return") or 0) != 0:
        raise ApiError(404, "DRAFT_NOT_FOUND", "找不到草稿或无权访问。")
    can_save_native = bool(doc.has_permission("write")) and (
        MAKERS[doc.doctype] in set(frappe.get_roles()) or doc.company == P0_COMPANY
    )
    view_preset = resolve_effective_preset(list_presets(kind), set(frappe.get_roles()), can_save_native)
    return 200, {"data": filter_draft_by_preset(serialize_draft(doc, kind), view_preset)}, doc.doctype, doc.name


def _read_json_body() -> dict:
    import frappe

    content_type = (frappe.request.mimetype or "").lower()
    if content_type != "application/json":
        raise ApiError(415, "JSON_REQUIRED", "请发送 JSON 格式的草稿。")
    raw = frappe.request.get_data() or b""
    if len(raw) > MAX_BODY_BYTES:
        raise ApiError(413, "PAYLOAD_TOO_LARGE", "单次录单内容过大。")
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise ApiError(400, "INVALID_REQUEST", "草稿 JSON 格式无效。") from None
    if not isinstance(parsed, dict):
        raise ApiError(400, "INVALID_REQUEST", "草稿应为 JSON 对象。")
    return parsed


def _lookup_idempotency(operator: str, operation: str, target_id: str, key: str):
    import frappe

    rows = frappe.db.sql(
        f"""
        SELECT `request_digest`, `response_status`, `response_json`
        FROM `{IDEMPOTENCY_TABLE}`
        WHERE `operator` = %s AND `operation` = %s AND `target_id` = %s AND `idempotency_key` = %s
        LIMIT 1
        """,
        (operator, operation, target_id, key),
        as_dict=True,
    )
    return rows[0] if rows else None


def _insert_idempotency(operator: str, operation: str, target_id: str, key: str, digest: str, status: int, body: dict) -> None:
    import frappe

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    frappe.db.sql(
        f"""
        INSERT INTO `{IDEMPOTENCY_TABLE}`
            (`operator`, `operation`, `target_id`, `idempotency_key`, `request_digest`, `response_status`, `response_json`, `created_at`)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (operator, operation, target_id, key, digest, int(status), json.dumps(body, ensure_ascii=False), now),
    )


def _validate_references(body: dict, spec: dict) -> None:
    import frappe

    issues: list[dict] = []

    def issue(path: str, message: str) -> None:
        issues.append({"path": path, "message": message})

    companies = {
        row["name"]
        for row in frappe.get_list("Company", filters={"name": body["companyId"]}, fields=["name"], limit_page_length=1)
    }
    if body["companyId"] not in companies:
        issue("companyId", "请选择有效选项。")

    partners = {
        row["name"]
        for row in frappe.get_list(
            spec["partner_doctype"],
            filters={"name": body["partnerId"], "disabled": 0},
            fields=["name"],
            limit_page_length=1,
        )
    }
    if body["partnerId"] not in partners:
        issue("partnerId", "请选择有效选项。")

    requested_items = list({line["productId"] for line in body["lines"]})
    valid_items = {
        row["name"]
        for row in frappe.get_list(
            "Item",
            filters={
                "name": ["in", requested_items],
                "disabled": 0,
                "is_stock_item": 1,
                spec["item_flag"]: 1,
            },
            fields=["name"],
            limit_page_length=len(requested_items) + 1,
        )
    }

    requested_warehouses = list({line["warehouseId"] for line in body["lines"]})
    valid_warehouses = {
        row["name"]
        for row in frappe.get_list(
            "Warehouse",
            filters={
                "name": ["in", requested_warehouses],
                "is_group": 0,
                "disabled": 0,
                "company": body["companyId"],
            },
            fields=["name"],
            limit_page_length=len(requested_warehouses) + 1,
        )
    }

    for index, line in enumerate(body["lines"]):
        if line["productId"] not in valid_items:
            issue(f"lines.{index}.productId", "请选择有效选项。")
        if line["warehouseId"] not in valid_warehouses:
            issue(f"lines.{index}.warehouseId", "请选择有效选项。")

    if issues:
        raise ApiError(422, "VALIDATION_ERROR", "请修正录单内容。", issues)


def _idempotency_lock_name(operator: str, operation: str, target_id: str, key: str) -> str:
    raw = f"{operator}|{operation}|{target_id}|{key}".encode("utf-8")
    return "w6_idem_" + hashlib.sha256(raw).hexdigest()[:40]


def _handle_save_draft(operator: str, draft_id: str | None) -> tuple[int, dict, str, str]:
    import frappe

    key = frappe.get_request_header("Idempotency-Key") or ""
    if not IDEMPOTENCY_KEY_RE.fullmatch(key):
        raise ApiError(400, "INVALID_IDEMPOTENCY_KEY", "缺少有效的保存标识。")

    body = _read_json_body()
    operation = "update_draft" if draft_id else "create_draft"
    target_id = draft_id or ""
    digest = canonical_digest(body)

    lock_name = _idempotency_lock_name(operator, operation, target_id, key)
    acquired = frappe.db.sql("SELECT GET_LOCK(%s, 10)", (lock_name,))[0][0]
    if acquired != 1:
        raise ApiError(409, "CONCURRENT_SAVE", "同一保存请求正在处理中，请稍后重试。")

    try:
        # Refresh InnoDB REPEATABLE READ snapshot after acquiring the advisory lock
        # so any just-committed sibling request is immediately visible.
        frappe.db.rollback()

        # Check idempotency before revision or validation to guarantee safe replay.
        existing = _lookup_idempotency(operator, operation, target_id, key)
        if existing:
            if existing["request_digest"] != digest:
                raise ApiError(409, "IDEMPOTENCY_CONFLICT", "保存标识已用于其他内容。")
            saved_body = json.loads(existing["response_json"])
            saved_data = saved_body.get("data") or {}
            saved_doctype = KINDS.get(saved_data.get("kind"), {}).get("doctype", "")
            return int(existing["response_status"]), saved_body, saved_doctype, saved_data.get("id", target_id)

        validate_payload_shape(body, updating=draft_id is not None)
        kind = body["kind"]
        spec = KINDS[kind]
        doctype = spec["doctype"]

        doc = None
        current_revision = 0
        if draft_id is None:
            if not frappe.has_permission(doctype, "create"):
                raise ApiError(403, "FORBIDDEN", "当前身份无权新建此类草稿。")
            if body["companyId"] != P0_COMPANY and MAKERS[doctype] not in set(frappe.get_roles()):
                raise ApiError(403, "FORBIDDEN", "当前身份不能创建此类业务单据。")
        else:
            doc, found_kind = _locate_draft(draft_id, for_update=True)
            if int(doc.docstatus) != 0 or int(doc.get("is_return") or 0) != 0:
                raise ApiError(409, "DRAFT_NOT_EDITABLE", "当前单据状态不可通过录单接口修改。")
            if found_kind != kind:
                raise ApiError(409, "KIND_CONFLICT", "已保存草稿的单据类型不能更改。")
            if not doc.has_permission("write"):
                raise ApiError(403, "FORBIDDEN", "当前身份无权修改此草稿。")
            current_revision = max(int(doc.get("custom_w6_revision") or 0), 1)

        # Enforce data-driven job-view preset on the server (same config as frontend).
        can_save_native = True
        view_preset = resolve_effective_preset(list_presets(kind), set(frappe.get_roles()), can_save_native)
        existing_serialized = serialize_draft(doc, kind) if draft_id is not None else None
        preset_violation = check_write_against_preset(view_preset, body, existing_draft=existing_serialized)
        if preset_violation is not None:
            raise ApiError(403, preset_violation[0], preset_violation[1])

        # Check user-scoped Company / Warehouse restrictions without leaking existence.
        allowed_companies = _user_restricted_values(operator, "Company")
        if allowed_companies is not None and body["companyId"] not in allowed_companies:
            raise ApiError(403, "FORBIDDEN", "所选公司超出当前岗位权限范围。")

        allowed_warehouses = _user_restricted_values(operator, "Warehouse")
        if allowed_warehouses is not None:
            for line in body["lines"]:
                if line["warehouseId"] not in allowed_warehouses:
                    raise ApiError(403, "FORBIDDEN", "所选仓库超出当前岗位权限范围。")

        _validate_references(body, spec)
        source_meta = _validate_source_links(body, spec)

        if draft_id is not None and body["revision"] != current_revision:
            raise ApiError(409, "STALE_REVISION", "草稿已更新，请核对最新版本后重试。")

        def _build_item_row(line: dict) -> dict:
            row_data = {
                "item_code": line["productId"],
                "warehouse": line["warehouseId"],
                "qty": float(Decimal(line["quantity"])),
            }
            if line.get("sourceOrderId") and line.get("sourceOrderItemId"):
                row_data[spec["source_ref_field"]] = line["sourceOrderId"]
                row_data[spec["source_item_ref_field"]] = line["sourceOrderItemId"]
                meta = source_meta.get((line["sourceOrderId"], line["sourceOrderItemId"]))
                if meta:
                    if meta.get("rate") is not None:
                        row_data["rate"] = meta["rate"]
                    if meta.get("uom"):
                        row_data["uom"] = meta["uom"]
                    if meta.get("conversion_factor"):
                        row_data["conversion_factor"] = meta["conversion_factor"]
            return row_data

        new_revision = 1 if draft_id is None else current_revision + 1
        if draft_id is None:
            doc = frappe.get_doc({
                "doctype": doctype,
                "company": body["companyId"],
                spec["partner_field"]: body["partnerId"],
                "posting_date": body["postingDate"],
                "set_posting_time": 1,
                "is_return": 0,
                "custom_w6_revision": new_revision,
                "items": [_build_item_row(line) for line in body["lines"]],
            })
            doc.insert()
            status = 201
        else:
            doc.company = body["companyId"]
            doc.set(spec["partner_field"], body["partnerId"])
            doc.posting_date = body["postingDate"]
            doc.set_posting_time = 1
            doc.is_return = 0
            doc.custom_w6_revision = new_revision
            doc.set("items", [])
            for line in body["lines"]:
                doc.append("items", _build_item_row(line))
            doc.save()
            status = 200

        if int(doc.docstatus) != 0:
            raise ApiError(409, "DRAFT_NOT_EDITABLE", "录单接口仅允许保存草稿。")

        response_body = {"data": filter_draft_by_preset(serialize_draft(doc, kind), view_preset)}
        _insert_idempotency(operator, operation, target_id, key, digest, status, response_body)
        _record_audit(operator, operation, doctype, doc.name, status, "OK", commit=False)
        frappe.db.commit()
        return status, response_body, doctype, doc.name
    finally:
        try:
            frappe.db.sql("SELECT RELEASE_LOCK(%s)", (lock_name,))
        except Exception:
            pass


def _handle_price_quote() -> tuple[int, dict, str, str]:
    from hardware_erp.pricing_advisory import DEFAULT_HISTORY_WINDOW_DAYS, resolve_price_advisory

    body = _read_json_body()
    kind = body.get("kind")
    if kind not in ("purchase_receipt", "sales_delivery", "purchase", "sales"):
        raise ApiError(400, "INVALID_KIND", "请选择采购或销售方向。")
    if not body.get("companyId") or not body.get("productId"):
        raise ApiError(422, "VALIDATION_ERROR", "缺少公司或商品编号。")
    try:
        result = resolve_price_advisory(
            kind=kind,
            company_id=body["companyId"],
            partner_id=body.get("partnerId"),
            product_id=body["productId"],
            posting_date=body.get("postingDate") or date.today().isoformat(),
            quantity=body.get("quantity") or "1",
            uom=body.get("uom"),
            price_list=body.get("priceList"),
            warehouse_id=body.get("warehouseId"),
            priority_order=body.get("priorityOrder"),
            history_window_days=body.get("historyWindowDays", DEFAULT_HISTORY_WINDOW_DAYS),
            proposed_rate=body.get("proposedRate"),
        )
    except ValueError as err:
        raise ApiError(422, "VALIDATION_ERROR", str(err)) from None
    return 200, {"data": result}, "PriceQuote", body["productId"]


def _handle_list_view_presets(kind: str | None) -> tuple[int, dict, str, str]:
    if "System Manager" not in set(frappe.get_roles()):
        raise ApiError(403, "FORBIDDEN", "仅系统管理员可查看岗位视图预设。")
    if kind is not None and kind not in KINDS:
        raise ApiError(400, "INVALID_KIND", "请选择采购入库或销售出库。")
    return 200, {"data": {"presets": list_presets(kind)}}, "ViewPreset", ""


def _handle_upsert_view_preset(operator: str) -> tuple[int, dict, str, str]:
    if "System Manager" not in set(frappe.get_roles()):
        raise ApiError(403, "FORBIDDEN", "仅系统管理员可修改岗位视图预设。")
    body = _read_json_body()
    try:
        saved = upsert_preset(body, operator)
    except ValueError as err:
        raise ApiError(422, "VALIDATION_ERROR", str(err)) from None
    _record_audit(operator, "upsert_view_preset", "ViewPreset", f"{saved['role']}:{saved['kind']}", 200, "OK", commit=False)
    frappe.db.commit()
    return 200, {"data": saved}, "ViewPreset", f"{saved['role']}:{saved['kind']}"


@frappe.whitelist(allow_guest=True, methods=["GET", "POST", "PUT"])
def dispatch(**kwargs):
    import frappe
    from hardware_erp.approval import ApprovalBoundaryError

    method = frappe.request.method.upper()
    raw_route = frappe.get_request_header("X-Business-API-Route") or frappe.form_dict.get("_route") or ""
    parsed = parse_route(raw_route)
    operation = f"{method} /{raw_route.strip('/')}"
    operator = getattr(frappe.session, "user", "Guest")
    doctype = ""
    doc_id = ""

    try:
        if parsed and parsed[0] == "commerce":
            # Import only after the feature check; older images can still serve W6.
            if os.environ.get("ERP_EXPANSION_COMMERCE") != "1":
                return _json_response(404, {"error": {
                    "code": "COMMERCE_DISABLED", "message": "电商预览未启用。", "issues": [],
                }})
            from hardware_erp.commerce.model import CommerceError
            from hardware_erp.commerce.native import dispatch as commerce_dispatch

            try:
                result = commerce_dispatch(method, parsed[1], _read_json_body)
            except CommerceError as error:
                return _json_response(error.status, {"error": {
                    "code": error.code, "message": str(error), "issues": [],
                }})
            except ApiError as error:
                return _json_response(error.status, {"error": {
                    "code": error.error["code"], "message": "请发送有效的 JSON 请求。", "issues": [],
                }})
            return _json_response(200, {"data": result})
        operator = _require_auth(is_write=method in ("POST", "PUT"))
        if parsed is None:
            raise ApiError(404, "NOT_FOUND", "找不到此功能。")
        action, draft_id = parsed

        if method == "GET" and action == "sales_order_management":
            from hardware_erp.sales_order_export import sales_order_export

            download = draft_id.endswith("/xlsx")
            result = sales_order_export(frappe.request.args, download)
            return result if download else _json_response(200, {"data": result})

        if method == "GET" and action == "purchase_item_summary":
            from hardware_erp.purchase_item_export import purchase_item_export

            download = draft_id.endswith("/xlsx")
            result = purchase_item_export(frappe.request.args, download)
            return result if download else _json_response(200, {"data": result})

        if method == "GET" and action == "export_compat_options":
            from hardware_erp.export_access import export_compat_options

            return _json_response(200, {"data": export_compat_options()})

        if method == "GET" and action == "stock_movement_documents":
            from hardware_erp.stock_movement_export import stock_movement_export

            download = draft_id.endswith("/xlsx")
            result = stock_movement_export(frappe.request.args, download)
            return result if download else _json_response(200, {"data": result})

        if method == "POST" and action == "realtime_subscription":
            from hardware_erp.expansion_realtime import RefreshError
            from hardware_erp.expansion_realtime_native import subscribe

            try:
                result = subscribe(operator, _read_json_body())
            except RefreshError as error:
                return _json_response(error.status, {"error": {"code": error.code}})
            return _json_response(200, {"data": result})

        if method == "GET" and action == "realtime_actions":
            from hardware_erp.expansion_realtime_actions import TodoActionError, native_get_actions

            try:
                result = native_get_actions(operator)
            except TodoActionError as error:
                return _json_response(error.status, {"error": {"code": error.code, "message": error.message}})
            return _json_response(200, {"data": result})

        if method == "POST" and action == "realtime_actions":
            from hardware_erp.expansion_realtime_actions import TodoActionError, native_post_action

            operation = "realtime_todo_action"
            doctype = "RealtimeTodo"
            try:
                body = _read_json_body()
                doc_id = str(body.get("item_id") or "")[:140] if isinstance(body, dict) else ""
                result = native_post_action(operator, body)
            except TodoActionError as error:
                _record_audit(operator, operation, doctype, doc_id, error.status, error.code, commit=True)
                return _json_response(error.status, {"error": {"code": error.code, "message": error.message}})
            _record_audit(operator, operation, doctype, result["item_id"], 200, result["last_action"].upper(), commit=True)
            return _json_response(200, {"data": result})

        if method == "POST" and action == "report_query":
            from hardware_erp.expansion_reports import InvalidQuery
            from hardware_erp.expansion_reports_native import report_query

            try:
                result = report_query(operator, _read_json_body())
            except InvalidQuery as error:
                return _json_response(400, {"error": {"code": "INVALID_REPORT_QUERY", "message": str(error)}})
            if result is None:
                return _json_response(404, {"error": {"code": "REPORTS_DISABLED"}})
            status = {"no_permission": 403, "source_unavailable": 503}.get(result["status"], 200)
            return _json_response(status, {"data": result})

        if method == "GET" and action == "entry_options":
            operation = "entry_options"
            status, payload, doctype, doc_id = _handle_entry_options(frappe.request.args.get("kind"))
            return _json_response(status, payload)

        if method == "GET" and action == "source_orders":
            operation = "source_orders"
            status, payload, doctype, doc_id = _handle_source_orders(operator, frappe.request.args.get("kind"))
            return _json_response(status, payload)

        if method == "POST" and action == "price_quote":
            operation = "price_quote"
            status, payload, doctype, doc_id = _handle_price_quote()
            return _json_response(status, payload)

        if method == "GET" and action == "view_presets":
            operation = "list_view_presets"
            status, payload, doctype, doc_id = _handle_list_view_presets(frappe.request.args.get("kind"))
            return _json_response(status, payload)

        if method == "PUT" and action == "view_presets":
            operation = "upsert_view_preset"
            status, payload, doctype, doc_id = _handle_upsert_view_preset(operator)
            return _json_response(status, payload)

        if method == "GET" and action == "draft" and draft_id:
            operation = "get_draft"
            status, payload, doctype, doc_id = _handle_get_draft(draft_id)
            return _json_response(status, payload)

        if method == "POST" and action == "drafts":
            operation = "create_draft"
            status, payload, doctype, doc_id = _handle_save_draft(operator, None)
            return _json_response(status, payload)

        if method == "PUT" and action == "draft" and draft_id:
            operation = "update_draft"
            doc_id = draft_id
            status, payload, doctype, doc_id = _handle_save_draft(operator, draft_id)
            return _json_response(status, payload)

        raise ApiError(404, "NOT_FOUND", "找不到此功能。")

    except ApiError as error:
        if method in ("POST", "PUT"):
            frappe.db.rollback()
            _record_audit(operator, operation, doctype, doc_id, error.status, error.code, commit=True)
        return _json_response(error.status, {"error": error.error})

    except (frappe.PermissionError, ApprovalBoundaryError) as error:
        if method in ("POST", "PUT"):
            frappe.db.rollback()
            _record_audit(operator, operation, doctype, doc_id, 403, "FORBIDDEN", commit=True)
        return _json_response(
            403,
            {"error": {"code": "FORBIDDEN", "message": str(error) or "当前身份无权执行此操作。", "issues": []}},
        )

    except frappe.ValidationError as error:
        if method in ("POST", "PUT"):
            frappe.db.rollback()
            _record_audit(operator, operation, doctype, doc_id, 422, "VALIDATION_ERROR", commit=True)
        return _json_response(
            422,
            {"error": {"code": "VALIDATION_ERROR", "message": str(error) or "单据校验未通过。", "issues": []}},
        )
