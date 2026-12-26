"""Same-origin Business API v1 adapter for W6 Purchase Receipt and Delivery Note drafts."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import date, datetime, timedelta, timezone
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
    if cleaned in {"documents", "stock", "backorders", "shipments"}:
        return cleaned, None
    if cleaned == "analytics-query":
        return "analytics_query", None
    if cleaned == "connector-credentials":
        return ("connector_credentials", None)
    if cleaned == "whoami":
        return ("whoami", None)
    if cleaned == "entry-options":
        return ("entry_options", None)
    if cleaned == "source-orders":
        return ("source_orders", None)
    if cleaned == "price-quote":
        return ("price_quote", None)
    if cleaned == "quotation-options":
        return ("quotation_options", None)
    if cleaned in ("orders", "order-options"):
        return cleaned.replace("-", "_"), None
    if cleaned.startswith("orders/") and re.fullmatch(r"[\w.-]{1,140}", cleaned[7:]) and ".." not in cleaned[7:]:
        return "order", cleaned[7:]
    if cleaned == "quotations":
        return ("quotations", None)
    if cleaned.startswith("quotations/"):
        qid = cleaned[len("quotations/"):]
        if qid and "/" not in qid and len(qid) <= 140:
            return ("quotation", qid)
    if cleaned == "view-presets":
        return ("view_presets", None)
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


ERROR_MESSAGES_EN = {
    "UNAUTHORIZED": "Please sign in first.",
    "FORBIDDEN": "You do not have permission to perform this action.",
    "CSRF_REQUIRED": "Missing or invalid session security token.",
    "INVALID_KIND": "Please select purchase receipt or sales delivery.",
    "INVALID_REQUEST": "Invalid request payload.",
    "INVALID_IDEMPOTENCY_KEY": "Missing or invalid save identifier.",
    "IDEMPOTENCY_CONFLICT": "This save identifier was already used for different content.",
    "KIND_CONFLICT": "The document type of a saved draft cannot be changed.",
    "STALE_REVISION": "The draft has been updated. Please review the latest version and try again.",
    "DRAFT_NOT_FOUND": "Draft not found or inaccessible.",
    "DRAFT_NOT_EDITABLE": "This document cannot be edited through the draft entry interface.",
    "VALIDATION_ERROR": "Please correct the entry details.",
    "PRESET_ACTION_DENIED": "Your role does not have permission to perform this action.",
    "PRESET_FIELD_LOCKED": "This field is locked for your role.",
    "CONCURRENT_SAVE": "A matching save request is already in progress. Please try again shortly.",
    "JSON_REQUIRED": "Please send the draft in JSON format.",
    "PAYLOAD_TOO_LARGE": "The draft payload is too large.",
    "NOT_FOUND": "Endpoint not found.",
}


def _request_is_english() -> bool:
    header = (frappe.get_request_header("X-UI-Lang") or "").strip().lower()
    if header.startswith("en"):
        return True
    if header.startswith("zh"):
        return False
    lang = str(getattr(getattr(frappe, "local", None), "lang", None) or "zh").lower()
    return lang.startswith("en")


def _localize_error_dict(error_dict: dict, is_en: bool) -> dict:
    if not is_en:
        return error_dict
    code = error_dict.get("code", "")
    msg = error_dict.get("message") or ""
    if any("\u4e00" <= ch <= "\u9fff" for ch in msg):
        msg = ERROR_MESSAGES_EN.get(code, "Request could not be completed.")
    issues = []
    for issue in (error_dict.get("issues") or []):
        imsg = issue.get("message") or ""
        if any("\u4e00" <= ch <= "\u9fff" for ch in imsg):
            imsg = "Please provide a valid value."
        issues.append({"path": issue.get("path", ""), "message": imsg})
    return {"code": code, "message": msg, "issues": issues}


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


def _session_csrf_token(*, ensure: bool = False) -> str:
    import frappe

    session_data = getattr(frappe.session, "data", None)
    token = (
        session_data.get("csrf_token")
        if isinstance(session_data, dict)
        else getattr(session_data, "csrf_token", None)
    )
    if not token and ensure:
        getter = getattr(getattr(frappe, "sessions", None), "get_csrf_token", None)
        if getter is None:
            try:
                from frappe.sessions import get_csrf_token as getter
            except Exception:
                getter = None
        if callable(getter):
            try:
                token = getter()
            except Exception:
                token = ""
    return str(token or "")


def _sid_cookie():
    import frappe

    request = getattr(frappe, "request", None)
    return (getattr(request, "cookies", None) or {}).get("sid")


def _native_token():
    import frappe

    header = frappe.get_request_header("Authorization") or ""
    return not _sid_cookie() and bool(re.fullmatch(r"token [^:\s]+:[^:\s]+", header, re.I))


def _connector_credentials(operator, method):
    import frappe

    if method not in {"POST", "DELETE"}:
        raise ApiError(405, "METHOD_NOT_ALLOWED", "仅支持签发和撤销。")
    if frappe.request.args.get("user") or (frappe.request.get_data() and _read_json_body()):
        raise ApiError(400, "INVALID_REQUEST", "仅允许操作当前登录用户。")
    user = frappe.get_doc("User", operator)
    # Reuse the personal key pair so a second PAT does not invalidate the first.
    if method == "POST":
        secret = user.get_password("api_secret", raise_exception=False)
        if not user.api_key or not secret:
            user.api_key = user.api_key or secrets.token_hex(12)
            user.api_secret = secret = secrets.token_hex(32)
            user.save(ignore_permissions=True)
        result = {"user": operator, "apiKey": user.api_key, "apiSecret": secret}
        action = "issue_connector_credentials"
    else:
        user.api_secret = secrets.token_hex(32)
        user.save(ignore_permissions=True)
        result = {"user": operator, "revoked": True}
        action = "revoke_connector_credentials"
    _record_audit(operator, action, "User", operator, 200, "OK")
    frappe.db.commit()
    return _json_response(200, {"data": result})


def _require_auth(is_write: bool, *, require_token: bool = False, browser_only: bool = False) -> str:
    import frappe

    user = getattr(frappe.session, "user", None)
    if not user or user == "Guest":
        raise ApiError(401, "UNAUTHORIZED", "请先登录。")
    if frappe.db.get_value("User", user, "user_type") != "System User":
        raise ApiError(403, "FORBIDDEN", "仅系统用户可使用录单接口。")
    if _native_token() and not frappe.db.get_value("User", user, "enabled"):
        raise ApiError(401, "UNAUTHORIZED", "当前账号不可用。")
    if browser_only:
        sid = _sid_cookie()
        if (not sid or sid == "Guest" or sid != frappe.session.sid or frappe.get_request_header("Authorization")):
            raise ApiError(403, "SESSION_REQUIRED", "请使用本人浏览器登录会话。")
        require_token = True
    elif is_write and _native_token():
        return user
    if is_write and (require_token or not frappe.conf.get("ignore_csrf")):
        saved_token = _session_csrf_token(ensure=False)
        sent_token = frappe.get_request_header("X-Frappe-CSRF-Token")
        if (saved_token and sent_token != saved_token) or (require_token and not saved_token):
            raise ApiError(403, "CSRF_REQUIRED", "缺少或无效的会话安全令牌。")
    return user


def _user_restricted_values(user: str, allow_doctype: str) -> set[str] | None:
    import frappe.permissions

    user_perms = frappe.permissions.get_user_permissions(user) or {}
    entries = user_perms.get(allow_doctype) or []
    if not entries:
        return None
    return {entry["doc"] for entry in entries if entry.get("doc")}


def _read_pages(dt, filters, fields):
    """get_list applies Frappe row permissions. Stable ordering prevents silent first-page truncation."""
    import frappe

    start = 0
    while True:
        page = frappe.get_list(dt, filters=filters, fields=fields, order_by="name asc",
                               limit_start=start, limit_page_length=100)
        yield from page
        if len(page) < 100:
            return
        start += len(page)


def _parse_bool(val) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    if isinstance(val, str):
        s = val.strip().lower()
        if s in ("true", "1", "yes", "on"):
            return True
        if s in ("false", "0", "no", "off", ""):
            return False
    return False


def _site_today() -> date:
    getter = getattr(getattr(frappe, "utils", None), "getdate", None)
    if not callable(getter):
        try:
            from frappe.utils import getdate as getter
        except Exception:
            getter = None
    if callable(getter):
        try:
            today = getter()
            if isinstance(today, datetime):
                return today.date()
            if isinstance(today, date):
                return today
        except Exception:
            pass
    return date.today()


def _known_qty(value):
    if value is None or value == "":
        return None
    try:
        n = Decimal(str(value))
        return n if n.is_finite() else None
    except InvalidOperation:
        return None


# Public names are shared with the agent's table vocabulary. No caller-supplied field names.
_ANALYTICS_MASTERS = {
    "Customer": {"customer_name": "partnerName", "customer_group": "partnerGroup"},
    "Supplier": {"supplier_name": "partnerName", "supplier_group": "partnerGroup"},
    "Item": {"item_code": "sku", "item_name": "productName", "stock_uom": "stockUom", "item_group": "itemGroup"},
    "Bin": {"item_code": "sku", "warehouse": "warehouse", "stock_uom": "stockUom",
            "actual_qty": "actualQty", "reserved_qty": "reservedQty", "ordered_qty": "inTransitQty"},
}
_ANALYTICS_PARTIES = {
    "Quotation": "party_name", "Sales Order": "customer", "Delivery Note": "customer",
    "Sales Invoice": "customer", "Purchase Order": "supplier", "Purchase Receipt": "supplier",
    "Purchase Invoice": "supplier", "Payment Entry": "party",
}
_REPORTS = {
    "Stock Balance": "Stock Ledger Entry", "Stock Ledger": "Stock Ledger Entry",
    "Sales Analytics": "Sales Order", "Purchase Analytics": "Purchase Order",
    "Accounts Receivable": "Sales Invoice", "Accounts Payable": "Purchase Invoice",
    "Sales Order Analysis": "Sales Order", "Purchase Order Analysis": "Purchase Order",
}
_REPORT_FIELDS = {
    "company": "companyId", "item_code": "sku", "item_name": "productName", "warehouse": "warehouse",
    "stock_uom": "stockUom", "uom": "uom", "qty": "quantity", "actual_qty": "actualQty",
    "bal_qty": "balanceQty", "qty_after_transaction": "balanceQty", "in_qty": "inQty", "out_qty": "outQty",
    "party": "partnerId", "entity": "partnerId", "customer": "partnerId", "supplier": "partnerId",
    "voucher_no": "docId", "sales_order": "docId", "purchase_order": "docId", "name": "docId",
    "posting_date": "transactionDate", "transaction_date": "transactionDate", "date": "transactionDate",
    "currency": "currency", "entity_name": "partnerName",
    "total": "baseNetTotal", "grand_total": "grandTotal", "amount": "amount", "outstanding": "outstanding",
    "paid": "paidAmount", "invoiced": "invoiced", "status": "status", "is_return": "isReturn",
    "delivered_qty": "deliveredQty", "received_qty": "receivedQty", "pending_qty": "pendingQty",
}


def _analytics_project(row, fields):
    projected = {}
    for key, public in fields.items():
        if key not in row:
            continue
        value = row[key]
        if isinstance(value, (date, Decimal, float)):
            value = str(value)
        if value is None or isinstance(value, (int, str, bool)):
            projected[public] = value
    return projected


def _native_report(operator, report, company, warehouses, args, limit):
    from frappe.desk.query_report import run

    if not company:
        raise ApiError(422, "INVALID_REQUEST", "请选择一家授权公司。")
    today = date.today()
    filters = {"company": company, "from_date": args.get("dateFrom") or today.replace(day=1).isoformat(),
               "to_date": args.get("dateTo") or today.isoformat()}
    if report.startswith("Stock"):
        if warehouses is not None:
            filters["warehouse"] = sorted(warehouses)
    elif warehouses is not None and not report.endswith(" Order Analysis"):
        raise ApiError(403, "FORBIDDEN", "此原生报表无法保证分仓范围，请查询授权单据。")
    currency = None
    if report.endswith(" Analytics"):
        # ERPNext Analytics uses base_net_total (company currency, excluding tax).
        companies = frappe.get_list("Company", filters={"name": company}, fields=["name", "default_currency"],
                                    limit_page_length=1)
        if not companies or companies[0].get("name") != company:
            raise ApiError(403, "FORBIDDEN", "公司超出授权。")
        currency = companies[0].get("default_currency")
        sales = report.startswith("Sales")
        filters.update(tree_type="Customer" if sales else "Supplier", doc_type=_REPORTS[report],
                       value_quantity="Value", range="Monthly")
    elif report.startswith("Accounts"):
        filters.update(report_date=filters["to_date"], ageing_based_on="Due Date", range="30, 60, 90, 120")
    # Use this session's request, never prepared/cached results or saved defaults.
    if not frappe.has_permission(_REPORTS[report], "report"):
        raise ApiError(403, "FORBIDDEN", "无原生报表读取权限。")
    result = run(report, filters=filters, user=operator, ignore_prepared_report=True, are_default_filters=False)
    if not isinstance(result, dict) or not isinstance(result.get("result"), list):
        raise ApiError(503, "REPORT_UNAVAILABLE", "原生报表未返回可核实结果。")
    keys = [c.get("fieldname") if isinstance(c, dict) else None for c in result.get("columns", [])]
    rows = []
    # Frappe appends a presentation total. Passing it to a second aggregation double-counts it.
    records = result["result"]
    if result.get("add_total_row") and records:
        records = records[:-1]
    for raw in records:
        record = dict(zip(keys, raw)) if isinstance(raw, (list, tuple)) else raw
        if not isinstance(record, dict):
            raise ApiError(503, "REPORT_UNAVAILABLE", "报表格式无法核实。")
        row = _analytics_project(record, _REPORT_FIELDS)
        if not row or row.get("companyId", company) != company:
            continue
        if warehouses is not None and row.get("warehouse") not in warehouses:
            continue
        if any(args.get(key) and args[key] != row.get(key) for key in ("partnerId", "status")):
            continue
        if currency:
            row["currency"] = currency
        rows.append(row)
        if len(rows) > limit:
            break
    return rows


def _analytics_query(operator, args):
    mode = args.get("mode", "doctype")
    if mode not in ("doctype", "report"):
        raise ApiError(422, "INVALID_REQUEST", "查询模式无效。")
    for key in ("doctype", "reportName", "dateFrom", "dateTo", "status", "partnerId", "warehouse", "companyId"):
        if key in args and (not isinstance(args[key], str) or len(args[key]) > 200):
            raise ApiError(422, "INVALID_REQUEST", "筛选条件无效。")
    report = args.get("reportName") if mode == "report" else None
    dt = _REPORTS.get(report) if mode == "report" else args.get("doctype")
    if not dt or (mode == "doctype" and dt not in _ANALYTICS_PARTIES and dt not in _ANALYTICS_MASTERS):
        raise ApiError(403, "FORBIDDEN", "此单据或报表不在授权目录内。")
    if not frappe.has_permission(dt, "read"):
        raise ApiError(403, "FORBIDDEN", "没有该资料的读取权限。")
    companies = _user_restricted_values(operator, "Company")
    warehouses = _user_restricted_values(operator, "Warehouse")
    company = args.get("companyId") or (next(iter(companies)) if companies and len(companies) == 1 else None)
    if companies is not None and (not companies or company and company not in companies):
        raise ApiError(403, "FORBIDDEN", "公司超出授权。")
    if company:
        companies = {company}
    elif report:
        company = frappe.defaults.get_user_default("Company")
        if companies is not None and company not in companies:
            raise ApiError(403, "FORBIDDEN", "请选择授权公司。")
        companies = {company} if company else None
    requested = args.get("warehouses")
    if requested is not None:
        if not isinstance(requested, list) or not all(isinstance(w, str) and w for w in requested):
            raise ApiError(422, "INVALID_REQUEST", "仓库范围无效。")
        warehouses = set(requested) if warehouses is None else warehouses.intersection(requested)
    wh = args.get("warehouse")
    if warehouses is not None and (not warehouses or wh and wh not in warehouses):
        raise ApiError(403, "FORBIDDEN", "仓库超出授权。")
    if wh:
        warehouses = {wh}
    if wh or dt == "Bin" or report and report.startswith("Stock") and warehouses is not None:
        if not frappe.has_permission("Warehouse", "read"):
            raise ApiError(403, "FORBIDDEN", "无仓库读取权限。")
        scope = {"company": ["in", sorted(companies)]} if companies is not None else {}
        if warehouses is not None:
            scope["name"] = ["in", sorted(warehouses)]
        visible = {r["name"] for r in _read_pages("Warehouse", scope, ["name", "company"])
                   if companies is None or r.get("company") in companies}
        warehouses = visible if warehouses is None else warehouses & visible
        if not warehouses:
            raise ApiError(403, "FORBIDDEN", "仓库超出授权。")
    start, end = args.get("dateFrom"), args.get("dateTo")
    limit = args.get("limit", 100)
    try:
        if start:
            date.fromisoformat(start)
        if end:
            date.fromisoformat(end)
        if start and end and start > end or type(limit) is not int or limit < 1:
            raise ValueError
    except ValueError:
        raise ApiError(422, "INVALID_REQUEST", "日期范围或行数无效。") from None
    limit = min(limit, 500)
    basis = str(args.get("docstatus", 1))
    basis = {"submitted": "1", "draft": "0"}.get(basis, basis)
    returns = args.get("isReturn", None if args.get("includeReturns", True) else False)
    if basis not in ("0", "1", "2", "all") or type(args.get("includeReturns", True)) is not bool or (
            returns is not None and (type(returns) not in (bool, int) or returns not in (0, 1))):
        raise ApiError(422, "INVALID_REQUEST", "单据或退货状态无效。")
    if report:
        if basis != "1" or returns is not None:
            raise ApiError(422, "INVALID_REQUEST", "原生报表沿用原生口径，指定单据状态或退货请查询单据。")
        basis = "native"
        rows = _native_report(operator, report, company, warehouses, args, limit)
    else:
        filters, fields = {}, {"name": "docId"}
        if dt in _ANALYTICS_MASTERS:
            basis = "master"
            fields.update(_ANALYTICS_MASTERS[dt])
            if dt == "Bin":
                filters["warehouse"] = ["in", sorted(warehouses)]
            if dt in ("Customer", "Supplier") and args.get("partnerId"):
                filters["name"] = args["partnerId"]
            if start or end or args.get("status") or returns:
                raise ApiError(422, "INVALID_REQUEST", "基础资料不支持此筛选条件。")
        else:
            date_field = "transaction_date" if dt in ("Quotation", "Sales Order", "Purchase Order") else "posting_date"
            partner = _ANALYTICS_PARTIES[dt]
            fields.update({partner: "partnerId", date_field: "transactionDate", "company": "companyId",
                           "status": "status", "docstatus": "docstatus"})
            if dt == "Quotation":
                fields["valid_till"] = "validTill"
            if dt == "Payment Entry":
                fields.update(paid_amount="paidAmount", paid_from_account_currency="currency")
                if warehouses is not None:
                    raise ApiError(403, "FORBIDDEN", "收付款凭证无法按仓库授权。")
            else:
                fields.update(currency="currency", grand_total="grandTotal")
            if dt in ("Delivery Note", "Purchase Receipt", "Sales Invoice", "Purchase Invoice"):
                fields["is_return"] = "isReturn"
                if returns is not None:
                    filters["is_return"] = int(returns)
            elif returns:
                raise ApiError(422, "INVALID_REQUEST", "此类单据不支持退货。")
            if companies is not None:
                filters["company"] = ["in", sorted(companies)]
            if basis != "all":
                filters["docstatus"] = int(basis)
            if args.get("partnerId"):
                filters[partner] = args["partnerId"]
            if args.get("status"):
                filters["status"] = args["status"]
            if start or end:
                filters[date_field] = (["between", [start, end]] if start and end
                                       else [">=", start] if start else ["<=", end])
        rows = []
        headers = frappe.get_list(dt, filters=filters, fields=list(fields), order_by="name asc",
                                  limit_page_length=limit + 1)
        for header in headers:
            if dt in _ANALYTICS_PARTIES:
                if companies is not None and header.get("company") not in companies:
                    continue
                if warehouses is not None:
                    doc = frappe.get_doc(dt, header["name"])
                    lines = doc.get("items") or []
                    if not frappe.has_permission(dt, "read", doc=doc) or not lines or any(
                            line.get("warehouse") not in warehouses for line in lines):
                        continue
            if dt == "Bin" and header.get("warehouse") not in warehouses:
                continue
            projected = _analytics_project(header, fields)
            if dt == "Quotation":
                ds = int(header.get("docstatus") or 0)
                erp_st = str(header.get("status") or "")
                vt = str(header.get("valid_till") or "")
                meta = _quotation_status_meta(ds, erp_st, vt)
                projected["validTill"] = vt
                projected.update(meta)
                if meta["isCancelled"]:
                    projected["warning"] = "该报价单已撤销，不可作为有效报价引用"
                elif meta["isExpired"]:
                    projected["warning"] = "该报价单已过期，请重新核价"
                elif erp_st == "Lost":
                    projected["warning"] = "该报价单已失单失效，不可作为有效报价引用"
            rows.append(projected)
        if dt in ("Item", "Bin"):
            _add_inventory_fields(rows, warehouses, companies)
    complete = len(rows if report else headers) <= limit
    coverage = f"{report or dt} · docstatus={basis} · 授权范围 {min(len(rows), limit)} 行"
    if report and report.endswith(" Analytics"):
        coverage += " · 已提交订单本位币未税净额"
    if report and report.startswith("Accounts"):
        coverage += " · 截至 " + (end or date.today().isoformat())
    elif start or end or report:
        first = start or (date.today().replace(day=1).isoformat() if report else "不限")
        last = end or (date.today().isoformat() if report else "不限")
        coverage += f" · {first} 至 {last}"
    if not report and dt in ("Delivery Note", "Purchase Receipt", "Sales Invoice", "Purchase Invoice"):
        coverage += " · " + ("含退货" if returns is None else "仅退货" if returns else "不含退货")
    if not complete:
        coverage += "（已截断）"
    return {"source": "erpnext", "asOf": datetime.now(timezone.utc).isoformat(), "mode": mode,
            "doctype": dt, "reportName": report or "", "docstatusBasis": basis,
            "complete": complete, "coverage": coverage, "rows": rows[:limit]}


_CONTROL_FIELDS = {
    "reserved_stock_qty": "reservedStockQty", "unsettled_out_qty": "unsettledOutQty",
    "pending_so_qty": "pendingSoQty", "unsettled_in_qty": "unsettledInQty",
    "pending_po_qty": "pendingPoQty", "free_available_qty": "freeAvailableQty",
    "projected_available_qty": "projectedAvailableQty", "amount": "amount",
}
_OUT_BREAKDOWN_FIELDS = {
    "covered_draft_out_qty": "coveredDraftOutQty",
    "uncovered_draft_out_qty": "uncoveredDraftOutQty",
}


def _add_inventory_fields(rows, warehouses=None, companies=None):
    """Extend authorized Bin rows or aggregate product options over visible warehouses only."""
    import frappe
    from hardware_erp.inventory_control import _collect, _row, resolve_rate

    if not rows:
        return
    codes = {r.get("sku") or r.get("id") for r in rows}
    codes.discard(None)
    for r in rows:
        existing_projected = r.get("projectedAvailableQty")
        r.update(dict.fromkeys(("impaCode", "shortName", "taxInclusiveRate",
                                *_CONTROL_FIELDS.values(), *_OUT_BREAKDOWN_FIELDS.values())))
        if existing_projected is not None:
            r["projectedAvailableQty"] = existing_projected
    if not codes or not frappe.has_permission("Item", "read"):
        return
    fields = ["name", "custom_impa_code", "custom_trade_short_name", "custom_tax_inclusive_rate",
              "custom_tax_price_set", "custom_trade_reference_cost"]
    items = {r["name"]: r for r in _read_pages("Item", {"name": ["in", sorted(codes)]}, fields)
             if r.get("name") in codes}
    if not items:
        return
    visible = set()
    if frappe.has_permission("Bin", "read") and frappe.has_permission("Warehouse", "read"):
        scope = {"company": ["in", sorted(companies)]} if companies is not None else {}
        visible = {w["name"] for w in _read_pages("Warehouse", scope, ["name", "company"])
                   if (companies is None or w.get("company") in companies)
                   and (warehouses is None or w["name"] in warehouses)}
    bins = {}
    events = {}
    if visible:
        filters = {"item_code": ["in", list(items)], "warehouse": ["in", sorted(visible)]}
        bins = {(b.get("warehouse"), b.get("item_code")): b for b in _read_pages(
            "Bin", filters, ["warehouse", "item_code", "actual_qty", "valuation_rate"])}
        events = _collect(visible, items)
    for r in rows:
        code = r.get("sku") or r.get("id")
        item = items.get(code)
        if not item:
            continue
        r.update(impaCode=item.get("custom_impa_code") or "", shortName=item.get("custom_trade_short_name") or "")
        rate, _ = resolve_rate(item)
        selected = visible & {r["warehouse"]} if r.get("warehouse") else visible
        controls = [_row(item, wh, bins.get((wh, code), {}), events[wh, code]) for wh in selected]
        rates = {c["tax_inclusive_rate"] for c in controls if c["tax_inclusive_rate"] is not None}
        if rates:
            rate = next(iter(rates)) if len(rates) == 1 else None
        r["taxInclusiveRate"] = format_quantity(rate) if rate is not None else None
        for source, target in _CONTROL_FIELDS.items():
            values = [c[source] for c in controls if source != "amount" or c["qty"] or c[source] is not None]
            if values and None not in values:
                r[target] = format_quantity(sum(values))
        for source, target in _OUT_BREAKDOWN_FIELDS.items():
            values = [(c.get("unsettled_out_breakdown") or {}).get(source) for c in controls]
            if values and None not in values:
                r[target] = format_quantity(sum(values))


def _add_order_reservations(rows, base):
    """Read only visible SO lines. Missing access or an unavailable SRE table is unknown, never zero."""
    import frappe

    if not rows:
        return
    dt = "Stock Reservation Entry"
    filters = {"voucher_type": "Sales Order", "voucher_no": ["in", sorted({r["salesOrderId"] for r in rows})],
               "docstatus": 1, "status": ["in", ["Reserved", "Partially Reserved", "Partially Delivered"]]}
    locked = {}
    try:
        readable = frappe.has_permission(dt, "read")
        if readable:
            fields = ["voucher_no", "voucher_detail_no", "reserved_qty", "delivered_qty", "warehouse"]
            locations = {(r["salesOrderId"], r["salesOrderLineId"]): r["warehouse"] for r in rows}
            for entry in _read_pages(dt, filters, fields):
                key = entry.get("voucher_no"), entry.get("voucher_detail_no")
                if key not in locations or (entry.get("warehouse") and entry["warehouse"] != locations[key]):
                    continue
                reserved = _known_qty(entry.get("reserved_qty"))
                delivered = _known_qty(entry.get("delivered_qty") or 0)
                if reserved is None or delivered is None:
                    readable = False
                    break
                locked[key] = locked.get(key, Decimal(0)) + max(Decimal(0), reserved - delivered)
    except Exception:
        # Older sites may lack the DocType or reject a paged read. Discard any partial totals.
        readable = False
    for row in rows:
        if not readable or not row["salesOrderLineId"]:
            base["complete"] = False
            row.update(ownLockedQty=None, unreservedDemandQty=None)
            continue
        own = locked.get((row["salesOrderId"], row["salesOrderLineId"]), Decimal(0))
        row.update(ownLockedQty=format_quantity(own),
                   unreservedDemandQty=format_quantity(max(Decimal(0), Decimal(row["demandQty"]) - own)))


def _read_business(action, operator, args):
    import frappe

    kinds = {"quotation": ("Quotation", "party_name"), "sales_order": ("Sales Order", "customer"),
             "purchase_order": ("Purchase Order", "supplier")}
    kind = args.get("docType") if action == "documents" else "sales_order"
    if kind not in kinds:
        raise ApiError(422, "INVALID_DOCTYPE", "不支持该单据类型。")
    dt, partner = kinds[kind]
    dt = {"stock": "Bin", "shipments": "Delivery Note"}.get(action, dt)
    if not frappe.has_permission(dt, "read"):
        raise ApiError(403, "FORBIDDEN", "没有该资料的读取权限。")
    companies = _user_restricted_values(operator, "Company")
    warehouses = _user_restricted_values(operator, "Warehouse")
    if args.get("companyId"):
        company = args["companyId"]
        if companies is not None and company not in companies:
            raise ApiError(403, "FORBIDDEN", "公司超出授权。")
        companies = {company}
    requested = {x.strip() for x in (args.get("warehouses") or "").split(",") if x.strip()}
    if requested:
        warehouses = requested if warehouses is None else warehouses & requested
    filters = {"company": ["in", sorted(companies)]} if companies is not None else {}
    base = {"source": "erpnext", "asOf": datetime.now(timezone.utc).isoformat(), "complete": True}
    rows = []
    if action == "stock":
        if not frappe.has_permission("Warehouse", "read"):
            raise ApiError(403, "FORBIDDEN", "没有仓库读取权限。")
        visible = {w["name"]: w.get("company") for w in _read_pages("Warehouse", filters, ["name", "company"])
                   if (companies is None or w.get("company") in companies)
                   and (warehouses is None or w["name"] in warehouses)}
        skus = {x.strip() for x in (args.get("skus") or "").split(",") if x.strip()}
        filters = {"warehouse": ["in", sorted(visible)]}
        if skus:
            filters["item_code"] = ["in", sorted(skus)]
        fields = ["item_code", "warehouse", "actual_qty", "reserved_qty", "ordered_qty", "stock_uom"]
        basis = "实际可发为现存减占用，预计可用另加在途"
        for b in _read_pages("Bin", filters, fields) if visible else []:
            wh, sku = b.get("warehouse"), b.get("item_code")
            if wh not in visible or (skus and sku not in skus):
                continue
            actual, held, transit = (_known_qty(b.get(k)) for k in ("actual_qty", "reserved_qty", "ordered_qty"))
            available = actual - held if None not in (actual, held) else None
            projected = available + transit if None not in (available, transit) else None
            quantities = dict(actualQty=actual, reservedQty=held, inTransitQty=transit,
                              actualAvailableQty=available, projectedAvailableQty=projected)
            rows.append({"sku": sku, "productId": sku, "warehouse": wh, "companyId": visible[wh],
                         "stockUom": b.get("stock_uom"), "basis": basis, "asOf": base["asOf"], "source": "erpnext",
                         **{k: format_quantity(v) if v is not None else None for k, v in quantities.items()}})
        _add_inventory_fields(rows, set(visible), companies)
        for row in rows:
            if row.get("freeAvailableQty") is not None:
                basis = "实际现存、硬锁仓与扣除硬锁仓及未覆盖出库草稿后的自由可发库存，预计可用沿用台账全量口径"
                row.update(actualAvailableQty=row["freeAvailableQty"], basis=basis)
        return {**base, "rows": rows, "basis": basis, "coverage": f"授权仓库 {len(visible)} 个，库存 {len(rows)} 行"}

    include_cancelled = False
    raw_status = ""
    if action == "documents":
        try:
            page = int(args.get("page", 1))
            size = min(100, int(args.get("pageSize", 20)))
            if page < 1 or size < 1:
                raise ValueError
        except (ValueError, TypeError):
            raise ApiError(422, "INVALID_PAGE", "分页参数无效。") from None
        include_cancelled = _parse_bool(args.get("includeCancelled"))
        raw_status = str(args.get("status") or "").strip()
        if raw_status:
            lowered = raw_status.lower()
            if lowered == "cancelled":
                filters["docstatus"] = 2
                include_cancelled = True
            elif lowered == "draft":
                filters["docstatus"] = 0
            elif lowered == "submitted":
                filters["docstatus"] = 1
            else:
                filters["status"] = raw_status
                if raw_status == "Cancelled":
                    include_cancelled = True
        if not include_cancelled and "docstatus" not in filters:
            filters["docstatus"] = ["!=", 2]
    else:
        filters["docstatus"] = 1
    if action == "backorders" and args.get("salesOrderId"):
        filters["name"] = args["salesOrderId"]
    party = args.get("partnerId") or args.get("customerId")
    if party:
        filters[partner] = party
    date_key = "posting_date" if action == "shipments" else "transaction_date"
    start, end = args.get("dateFrom"), args.get("dateTo")
    try:
        if start:
            date.fromisoformat(start)
        if end:
            date.fromisoformat(end)
        if start and end and start > end:
            raise ValueError
    except ValueError:
        raise ApiError(422, "INVALID_DATE", "日期范围无效。") from None
    if start or end:
        filters[date_key] = ["between", [start, end]] if start and end else ([">=", start] if start else ["<=", end])
    fields = ["name", "company", partner, date_key, "status", "docstatus"]
    if action == "documents":
        fields += ["currency", "grand_total"]
        if kind == "quotation":
            fields.append("valid_till")
    for header in _read_pages(dt, filters, fields):
        if companies is not None and header.get("company") not in companies:
            continue
        name = header["name"]
        if party and header.get(partner) != party:
            continue
        header_docstatus = int(header.get("docstatus") or 0)
        if action != "documents" and header_docstatus != 1:
            continue
        if action == "documents":
            if not include_cancelled and header_docstatus == 2:
                continue
            if raw_status:
                lowered = raw_status.lower()
                if lowered == "cancelled" and header_docstatus != 2:
                    continue
                if lowered == "draft" and header_docstatus != 0:
                    continue
                if lowered == "submitted" and header_docstatus != 1:
                    continue
        lines = []
        if action != "documents" or warehouses is not None:
            doc = frappe.get_doc(dt, name)
            if not frappe.has_permission(dt, "read", doc=doc):
                continue
            lines = doc.get("items") or []
        if action == "documents":
            # A total containing even one unauthorized warehouse must not be revealed.
            if warehouses is not None and (not lines or any(i.get("warehouse") not in warehouses for i in lines)):
                continue
            erp_status = str(header.get("status") or "")
            item_row = {
                "docId": name,
                "docType": kind,
                "partnerId": header.get(partner),
                "companyId": header.get("company"),
                "docstatus": header_docstatus,
                "status": _docstatus_label(header_docstatus),
                "erpStatus": erp_status,
                "transactionDate": str(header[date_key]),
                "currency": header.get("currency"),
                "grandTotal": str(header["grand_total"]) if header.get("grand_total") is not None else None,
            }
            if kind == "quotation":
                vt = str(header["valid_till"]) if header.get("valid_till") else ""
                item_row.update(validTill=vt, **_quotation_status_meta(header_docstatus, erp_status, vt))
            rows.append(item_row)
            continue
        if action == "backorders" and header.get("status") in ("Closed", "Completed", "Cancelled"):
            continue
        for item in lines:
            wh = item.get("warehouse")
            if warehouses is not None and wh not in warehouses:
                continue
            row = {"rowId": item.get("name"), "warehouse": wh, "companyId": header["company"],
                   "customerId": header[partner], "sku": item.get("item_code"), "productId": item.get("item_code"),
                   "productName": item.get("item_name"), "uom": item.get("uom"),
                   "stockUom": item.get("stock_uom"), "transactionDate": str(header[date_key])}
            qty = _known_qty(item.get("qty"))
            if action == "backorders":
                sent = _known_qty(item.get("delivered_qty"))
                if None in (qty, sent):
                    base["complete"] = False
                    continue
                if qty <= sent:
                    continue
                row.update(salesOrderId=name, salesOrderLineId=item.get("name"),
                           quantity=format_quantity(qty), deliveredQty=format_quantity(sent),
                           backorderQty=format_quantity(qty - sent), demandQty=format_quantity(qty - sent))
            else:
                order = item.get("against_sales_order")
                if args.get("salesOrderId") and order != args["salesOrderId"]:
                    continue
                row.update(shipmentId=name, salesOrderId=order, orderLineId=item.get("so_detail"),
                           shippedQty=format_quantity(qty) if qty is not None else None)
            rows.append(row)
    if action == "backorders":
        _add_order_reservations(rows, base)
    if action == "documents":
        offset = (page - 1) * size
        total = len(rows)
        return {**base, "items": rows[offset:offset + size], "total": total, "page": page, "pageSize": size,
                "complete": page == 1 and total <= size, "hasMore": offset + size < total,
                "coverage": f"授权单据共 {total} 份，第 {page} 页，每页 {size} 份"}
    return {**base, "rows": rows, "coverage": f"授权范围内{dt} 明细 {len(rows)} 行"}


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

    _add_inventory_fields(products, {w["id"] for w in warehouses}, company_ids)
    can_save_native = _can_create_draft(doctype, companies)
    lang = "en" if _request_is_english() else "zh"
    view_preset = resolve_effective_preset(list_presets(kind), set(frappe.get_roles()), can_save_native, lang=lang)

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


def validate_quotation_payload(body) -> None:
    if not isinstance(body, dict):
        raise ApiError(400, "INVALID_REQUEST", "报价草稿应为 JSON 对象。")

    issues: list[dict] = []

    def issue(path: str, message: str) -> None:
        issues.append({"path": path, "message": message})

    allowed = {"companyId", "customerId", "transactionDate", "validTill", "currency", "remarks", "lines"}
    for extra in sorted(body.keys() - allowed):
        issue(extra, "此字段不在报价单录单范围内。")

    if not isinstance(body.get("companyId"), str) or not body.get("companyId"):
        issue("companyId", "请选择有效公司。")
    if not isinstance(body.get("customerId"), str) or not body.get("customerId"):
        issue("customerId", "请选择有效客户。")

    tx_date = body.get("transactionDate")
    try:
        if not isinstance(tx_date, str) or date.fromisoformat(tx_date).isoformat() != tx_date:
            raise ValueError
    except ValueError:
        issue("transactionDate", "请输入有效的报价日期。")

    valid_till = body.get("validTill")
    if valid_till is not None:
        try:
            if not isinstance(valid_till, str) or date.fromisoformat(valid_till).isoformat() != valid_till:
                raise ValueError
        except ValueError:
            issue("validTill", "请输入有效的报价有效期。")

    lines = body.get("lines")
    if not isinstance(lines, list) or not 1 <= len(lines) <= 100:
        issue("lines", "请输入 1 至 100 行报价商品。")
    else:
        for index, line in enumerate(lines):
            path = f"lines.{index}"
            if not isinstance(line, dict):
                issue(path, "商品行格式无效。")
                continue
            for extra in sorted(line.keys() - {"productId", "quantity", "rate", "uom", "remark"}):
                issue(f"{path}.{extra}", "此字段不在报价明细范围内。")
            if not isinstance(line.get("productId"), str) or not line.get("productId"):
                issue(f"{path}.productId", "请选择有效商品。")
            quantity = line.get("quantity")
            if (
                not isinstance(quantity, str)
                or not QUANTITY_RE.fullmatch(quantity)
                or not quantity.replace(".", "").strip("0")
            ):
                issue(f"{path}.quantity", "数量须大于零，整数最多九位，小数最多六位。")
            rate = line.get("rate")
            if rate is not None:
                if not isinstance(rate, str) or not QUANTITY_RE.fullmatch(rate):
                    issue(f"{path}.rate", "单价格式无效。")

    if issues:
        raise ApiError(422, "VALIDATION_ERROR", "请修正报价单内容。", issues)


def _docstatus_label(docstatus) -> str:
    idx = int(docstatus or 0)
    return ("draft", "submitted", "cancelled")[idx] if idx in (0, 1, 2) else "draft"


def _quotation_status_meta(docstatus, erp_status, valid_till) -> dict:
    ds = int(docstatus or 0)
    erp_st = str(erp_status or "").strip()
    vt = str(valid_till or "").strip()
    is_cancelled = ds == 2 or erp_st == "Cancelled"
    is_expired = erp_st == "Expired"
    if not is_expired and vt:
        try:
            is_expired = date.fromisoformat(vt[:10]) < _site_today()
        except ValueError:
            pass
    is_effective = bool(
        ds == 1 and not is_cancelled and not is_expired and erp_st not in ("Lost", "Expired", "Cancelled")
    )
    return {
        "status": _docstatus_label(ds),
        "erpStatus": erp_st,
        "isCancelled": is_cancelled,
        "isExpired": is_expired,
        "isEffective": is_effective,
    }


def serialize_quotation(doc) -> dict:
    lines = []
    for i, row in enumerate(doc.get("items") or [], 1):
        lines.append({
            "lineNo": int(getattr(row, "idx", None) or i), "lineId": row.get("name"),
            "productId": row.item_code, "warehouseId": row.get("warehouse"),
            "productName": row.get("item_name") or row.item_code,
            "englishName": row.get("custom_trade_name_en") or "",
            "specification": row.get("custom_trade_specification") or "",
            "model": row.get("custom_trade_model") or "",
            "uom": row.get("uom") or row.get("stock_uom") or "",
            "quantity": format_quantity(row.qty),
            "rate": format_quantity(row.rate),
            "amount": format_quantity(row.get("amount") or (Decimal(str(row.qty or 0)) * Decimal(str(row.rate or 0)))),
            "remark": row.get("description") or "",
        })
    ds = int(doc.get("docstatus") or 0)
    valid_till = str(doc.valid_till) if doc.get("valid_till") else ""
    status_meta = _quotation_status_meta(ds, doc.get("status"), valid_till)
    return {
        "id": doc.name,
        "companyId": doc.company,
        "customerId": doc.party_name, "version": str(doc.modified), "revision": str(doc.modified),
        "docstatus": ds,
        "customerName": doc.get("customer_name") or doc.party_name,
        "priceList": doc.get("selling_price_list") or "",
        "transactionDate": str(doc.transaction_date),
        "validTill": valid_till,
        "currency": doc.get("currency") or "CNY",
        "grandTotal": format_quantity(doc.get("grand_total") or doc.get("net_total") or 0),
        **status_meta,
        "lines": lines,
    }


def _handle_quotation_options() -> tuple[int, dict, str, str]:
    if not frappe.has_permission("Quotation", "read"):
        raise ApiError(403, "FORBIDDEN", "当前身份无权访问报价单。")
    companies = [
        {"id": row["name"], "label": row.get("company_name") or row["name"]}
        for row in frappe.get_list("Company", fields=["name", "company_name"], order_by="name asc", limit_page_length=100)
    ]
    customers = [
        {
            "id": row["name"],
            "label": row.get("customer_name") or row["name"],
            "priceList": row.get("default_price_list") or "",
            "customerGroup": row.get("customer_group") or "",
        }
        for row in frappe.get_list(
            "Customer",
            filters={"disabled": 0},
            fields=["name", "customer_name", "default_price_list", "customer_group"],
            order_by="name asc",
            limit_page_length=500,
        )
    ]
    products = [
        {
            "id": row["name"],
            "label": row.get("item_name") or row["name"],
            "englishName": row.get("custom_trade_name_en") or "",
            "specification": row.get("custom_trade_specification") or "",
            "model": row.get("custom_trade_model") or "",
            "uom": row.get("stock_uom") or "",
            "minimumSale": format_quantity(row.get("custom_trade_minimum_sale") or 0),
        }
        for row in frappe.get_list(
            "Item",
            filters={"disabled": 0, "is_sales_item": 1},
            fields=[
                "name",
                "item_name",
                "custom_trade_name_en",
                "custom_trade_specification",
                "custom_trade_model",
                "stock_uom",
                "custom_trade_minimum_sale",
            ],
            order_by="name asc",
            limit_page_length=5000,
        )
    ]
    _add_inventory_fields(products, companies={c["id"] for c in companies})
    return 200, {
        "data": {
            "companies": companies,
            "customers": customers,
            "products": products,
            "defaults": {
                "companyId": companies[0]["id"] if companies else "",
                "transactionDate": date.today().isoformat(),
            },
        }
    }, "Quotation", ""


TRADE_TYPES = {"quotation": "Quotation", "sales_order": "Sales Order", "purchase_order": "Purchase Order"}


def _trade_scope(operator, company, warehouses):
    companies = _user_restricted_values(operator, "Company")
    allowed = _user_restricted_values(operator, "Warehouse")
    if (not company or (companies is not None and company not in companies)
            or (allowed is not None and any(w not in allowed for w in warehouses))):
        raise ApiError(403, "FORBIDDEN", "公司或仓库超出授权。")


def _order_options(operator, kind):
    if kind not in ("sales_order", "purchase_order"):
        raise ApiError(422, "INVALID_ORDER_TYPE", "不支持该订单类型。")
    if not frappe.has_permission(TRADE_TYPES[kind], "read"):
        raise ApiError(403, "FORBIDDEN", "无权查看订单资料。")
    sales = kind == "sales_order"
    partner = "Customer" if sales else "Supplier"
    label = "customer_name" if sales else "supplier_name"
    scope = _user_restricted_values(operator, "Company")
    allowed = _user_restricted_values(operator, "Warehouse")
    companies = [{"id": r["name"], "label": r.get("company_name") or r["name"]}
                 for r in _read_pages("Company", {}, ["name", "company_name"])
                 if scope is None or r["name"] in scope]
    warehouses = [{"id": r["name"], "label": r["name"], "companyId": r["company"]}
                  for r in _read_pages("Warehouse", {"disabled": 0, "is_group": 0}, ["name", "company"])
                  if (allowed is None or r["name"] in allowed) and r["company"] in {c["id"] for c in companies}]
    partners = [{"id": r["name"], "label": r.get(label) or r["name"], "aliases": []}
                for r in _read_pages(partner, {"disabled": 0}, ["name", label])]
    fields = ["name", "item_name", "stock_uom", "custom_trade_name_en", "custom_trade_model", "custom_trade_specification"]
    products = [{"id": r["name"], "label": r.get("item_name") or r["name"], "uom": r.get("stock_uom"),
                 "englishName": r.get("custom_trade_name_en") or "", "model": r.get("custom_trade_model") or "",
                 "specification": r.get("custom_trade_specification") or ""}
                for r in _read_pages("Item", {"disabled": 0, ("is_sales_item" if sales else "is_purchase_item"): 1}, fields)]
    _add_inventory_fields(products, {w["id"] for w in warehouses}, {c["id"] for c in companies})
    return {"orderType": kind, "companies": companies, "warehouses": warehouses, "partners": partners,
            "customers": partners if sales else [], "suppliers": [] if sales else partners, "products": products,
            "defaults": {"companyId": companies[0]["id"] if companies else "", "transactionDate": date.today().isoformat(),
                         "deliveryDate": (date.today() + timedelta(days=7)).isoformat()}}


def _trade_doc(operator, doc_id, *, quotation=False, writing=False):
    kinds = ["quotation"] if quotation else ["sales_order", "purchase_order"]
    for kind in kinds:
        dt = TRADE_TYPES[kind]
        if not frappe.db.exists(dt, doc_id):
            continue
        doc = frappe.get_doc(dt, doc_id, for_update=True) if writing else frappe.get_doc(dt, doc_id)
        if not doc.has_permission("read") or (writing and not doc.has_permission("write")):
            raise ApiError(403, "FORBIDDEN", "无权访问此单据。")
        _trade_scope(operator, doc.company, [r.get("warehouse") for r in doc.get("items") or []])
        return kind, doc
    raise ApiError(404, "DRAFT_NOT_FOUND", "找不到单据。")


def _serialize_trade(kind, doc):
    if kind == "quotation":
        return serialize_quotation(doc)
    sales = kind == "sales_order"
    status = int(doc.docstatus)
    version = str(doc.modified)
    lines = []
    for i, r in enumerate(doc.get("items") or [], 1):
        shipped = format_quantity(r.get("delivered_qty" if sales else "received_qty") or 0)
        lines.append({"lineNo": int(getattr(r, "idx", None) or i), "lineId": r.get("name"),
                      "productId": r.get("item_code"), "productName": r.get("item_name"),
                      "englishName": r.get("custom_trade_name_en") or "", "uom": r.get("uom"),
                      "quantity": format_quantity(r.get("qty")), "rate": format_quantity(r.get("rate")),
                      "amount": format_quantity(r.get("amount")), "warehouseId": r.get("warehouse"),
                      "shippedQty": shipped, "deliveredQty": shipped})
    return {"id": doc.name, "orderType": kind, "companyId": doc.company, "version": version, "revision": version,
            "docstatus": status, "status": ("draft", "submitted", "cancelled")[status],
            "partnerId": doc.get("customer" if sales else "supplier"),
            "partnerName": doc.get("customer_name" if sales else "supplier_name") or doc.get("customer" if sales else "supplier"),
            "currency": doc.get("currency"), "grandTotal": format_quantity(doc.get("grand_total")),
            "transactionDate": str(doc.get("transaction_date")),
            "deliveryDate": str(doc.get("delivery_date" if sales else "schedule_date")), "lines": lines}


def _check_trade_edit(doc, body):
    if int(doc.docstatus) != 0:
        raise ApiError(409, "DRAFT_NOT_EDITABLE", "仅可更新可编辑草稿。")
    version = body.get("revision", body.get("version", body.get("modified")))
    if not version or str(version) != str(doc.modified):
        raise ApiError(409, "STALE_REVISION", "单据版本已变化，须重新核对。")
    lines = body.get("lines") or []
    for i, old in enumerate(doc.get("items") or []):
        shipped = Decimal(str(old.get("delivered_qty") or old.get("received_qty") or 0))
        if not shipped:
            continue
        new = lines[i] if isinstance(lines, list) and i < len(lines) and isinstance(lines[i], dict) else {}
        if (new.get("productId") != old.get("item_code") or new.get("uom") != old.get("uom")
                or new.get("lineId", old.get("name")) != old.get("name")
                or (_known_qty(new.get("quantity")) or 0) < shipped):
            raise ApiError(422, "AMENDMENT_SHIPPED_LOCKED", "不能移除已发货行或低于已发数量。")


def _trade_payload(kind, operator, body):
    company, lines = body.get("companyId"), body.get("lines")
    quote = kind == "quotation"
    party = body.get("customerId" if quote else "partnerId")
    if not isinstance(company, str) or not isinstance(party, str) or not party or not isinstance(lines, list) or not 1 <= len(lines) <= 100:
        raise ApiError(422, "VALIDATION_ERROR", "公司、往来单位与商品行必填。")
    sales = kind != "purchase_order"
    for dt, filters in (("Company", {"name": company}),
                        ("Customer" if sales else "Supplier", {"name": party, "disabled": 0})):
        if not frappe.get_list(dt, filters=filters, fields=["name"], limit_page_length=1):
            raise ApiError(403, "FORBIDDEN", "公司或往来单位不可用。")
    tx = body.get("transactionDate") or date.today().isoformat()
    due = body.get("validTill" if quote else "deliveryDate") or (date.today() + timedelta(days=7)).isoformat()
    try:
        if date.fromisoformat(due) < date.fromisoformat(tx):
            raise ValueError
    except (ValueError, TypeError):
        raise ApiError(422, "INVALID_DATE", "单据日期或交期无效。") from None
    due_key = "valid_till" if quote else "delivery_date" if sales else "schedule_date"
    payload = {"company": company, "transaction_date": tx, due_key: due, "currency": body.get("currency") or "CNY"}
    if quote:
        payload.update(quotation_to="Customer", party_name=party)
        price_list = frappe.db.get_value("Customer", party, "default_price_list")
        if price_list:
            payload["selling_price_list"] = price_list
    else:
        payload["customer" if sales else "supplier"] = party
        if sales and body.get("externalPoNo"):
            payload["po_no"] = body["externalPoNo"]
    items = []
    for r in lines:
        if not isinstance(r, dict) or not isinstance(r.get("productId"), str) or not r["productId"]:
            raise ApiError(422, "INVALID_ITEM", "商品编号必填。")
        if not frappe.get_list("Item", filters={"name": r["productId"], "disabled": 0,
                               ("is_sales_item" if sales else "is_purchase_item"): 1},
                               fields=["name"], limit_page_length=1):
            raise ApiError(403, "FORBIDDEN", "商品不可用或超出授权。")
        quantity, rate = str(r.get("quantity")), str(r.get("rate"))
        if (not QUANTITY_RE.fullmatch(quantity) or Decimal(quantity) <= 0
                or not QUANTITY_RE.fullmatch(rate) or Decimal(rate) <= 0):
            raise ApiError(422, "VALIDATION_ERROR", "请核对数量和单价。")
        row = {"item_code": r["productId"], "qty": float(quantity), "rate": float(rate)}
        if not quote:
            row[due_key] = due
        if r.get("uom"):
            row["uom"] = r["uom"]
        if r.get("remark"):
            row["description"] = r["remark"]
        wh = r.get("warehouseId") or r.get("warehouse")
        if wh:
            if not isinstance(wh, str) or not frappe.get_list("Warehouse", filters={
                    "name": wh, "company": company, "disabled": 0, "is_group": 0}, fields=["name"], limit_page_length=1):
                raise ApiError(403, "FORBIDDEN", "仓库不可用。")
            row["warehouse"] = wh
        items.append(row)
    _trade_scope(operator, company, [r.get("warehouse") for r in items])
    return payload, items


def _save_trade(operator, kind, target=""):
    key = frappe.get_request_header("Idempotency-Key") or ""
    if not IDEMPOTENCY_KEY_RE.fullmatch(key):
        raise ApiError(400, "INVALID_IDEMPOTENCY_KEY", "缺少有效的保存标识。")
    body = _read_json_body()
    if not isinstance(body, dict) or any(k in body for k in ("docstatus", "workflow_state", "submit")):
        raise ApiError(422, "INVALID_REQUEST", "只允许保存草稿。")
    if kind == "order":
        kind = body.get("orderType") or (_trade_doc(operator, target)[0] if target else None)
        if kind not in ("sales_order", "purchase_order"):
            raise ApiError(422, "INVALID_ORDER_TYPE", "不支持的订单类型。")
    dt = TRADE_TYPES[kind]
    action = ("update_" if target else "create_") + kind
    digest = canonical_digest(body)
    lock = _idempotency_lock_name(operator, action, target, key)
    if frappe.db.sql("SELECT GET_LOCK(%s, 10)", (lock,))[0][0] != 1:
        raise ApiError(409, "CONCURRENT_SAVE", "保存请求正在执行。")
    try:
        frappe.db.rollback()
        if target:
            actual, doc = _trade_doc(operator, target, quotation=kind == "quotation", writing=True)
            if actual != kind:
                raise ApiError(409, "WRONG_DOCUMENT", "单据类型不一致。")
        elif not frappe.has_permission(dt, "create") or not frappe.has_permission(dt, "read"):
            raise ApiError(403, "FORBIDDEN", "没有草稿创建或回读权限。")
        existing = _lookup_idempotency(operator, action, target, key)
        if existing:
            if existing["request_digest"] != digest:
                raise ApiError(409, "IDEMPOTENCY_CONFLICT", "相同标识已用于其他内容。")
            saved = json.loads(existing["response_json"])
            name = saved["data"]["id"]
            _trade_doc(operator, name, quotation=kind == "quotation")
            return int(existing["response_status"]), saved, dt, name
        if target:
            _check_trade_edit(doc, body)
        payload, items = _trade_payload(kind, operator, body)
        if target:
            if doc.company != payload["company"]:
                raise ApiError(409, "COMPANY_MISMATCH", "不得变更原草稿所属公司。")
            doc.update(payload)
            old = list(doc.get("items") or [])
            for i, item in enumerate(items):
                if i < len(old):
                    old[i].update(item)
                else:
                    doc.append("items", item)
            for line in old[len(items):]:
                doc.remove(line)
            doc.save()
        else:
            doc = frappe.get_doc({"doctype": dt, **payload, "items": items})
            doc.insert()
        doc.reload()
        if int(doc.docstatus) != 0:
            raise ApiError(409, "DRAFT_NOT_EDITABLE", "禁止提交或过账。")
        if not doc.has_permission("read"):
            raise ApiError(403, "FORBIDDEN", "无法核实草稿。")
        _trade_scope(operator, doc.company, [r.get("warehouse") for r in doc.get("items") or []])
        status, result = (200 if target else 201), {"data": _serialize_trade(kind, doc)}
        _insert_idempotency(operator, action, target, key, digest, status, result)
        _record_audit(operator, action, dt, doc.name, status, "OK", commit=False)
        frappe.db.commit()
        return status, result, dt, doc.name
    finally:
        frappe.db.sql("SELECT RELEASE_LOCK(%s)", (lock,))


def _trade_receipt(operator, kind):
    key = frappe.get_request_header("Idempotency-Key") or ""
    if kind not in TRADE_TYPES or not IDEMPOTENCY_KEY_RE.fullmatch(key):
        raise ApiError(422, "INVALID_REQUEST", "保存标识或单据类型无效。")
    entry = _lookup_idempotency(operator, "create_" + kind, "", key)
    if not entry:
        raise ApiError(404, "RECEIPT_UNKNOWN", "尚未查到保存回执。")
    name = json.loads(entry["response_json"])["data"]["id"]
    _trade_doc(operator, name, quotation=kind == "quotation")
    return {"id": name}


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


ROLE_PRIORITY = [
    ("System Manager", "system_manager"),
    ("R1业务负责人", "director"),
    ("R1销售经理", "sales_manager"),
    ("R1采购经理", "purchase_manager"),
    ("R1销售经办", "sales_clerk"),
    ("R1采购经办", "purchase_clerk"),
    ("R1库存经办", "warehouse_clerk"),
]


@frappe.whitelist(allow_guest=True, methods=["GET", "POST", "PUT", "DELETE"])
def dispatch(**kwargs):
    import frappe
    from hardware_erp.approval import ApprovalBoundaryError

    method = frappe.request.method.upper()
    raw_route = frappe.get_request_header("X-Business-API-Route") or frappe.form_dict.get("_route") or ""
    parsed = parse_route(raw_route)
    statement_route = raw_route.strip("/").partition("/")
    statement_request = statement_route[0] == "statement-invoices"
    operation = "statement_write" if statement_request else f"{method} /{raw_route.strip('/')}"
    is_write = method in ("POST", "PUT", "DELETE")
    operator = getattr(frappe.session, "user", "Guest")
    doctype = ""
    doc_id = ""

    try:
        operator = _require_auth(
            is_write=is_write and parsed != ("analytics_query", None),
            browser_only=parsed == ("connector_credentials", None),
            require_token=statement_request or bool(parsed and parsed[0] in ("orders", "order", "quotations", "quotation")),
        )
        if statement_request:
            from hardware_erp.statement_invoice import service

            doctype = service.DOCTITLE
            return service.dispatch(method, statement_route[2], operator, set(frappe.get_roles()))
        if parsed is None:
            raise ApiError(404, "NOT_FOUND", "找不到此功能。")
        action, draft_id = parsed

        if action == "connector_credentials":
            return _connector_credentials(operator, method)

        if method == "POST" and action == "analytics_query":
            operation = "analytics_query"
            body = _read_json_body()
            snapshot = _analytics_query(operator, body)
            _record_audit(operator, operation, snapshot["doctype"], snapshot["reportName"], 200, "OK")
            return _json_response(200, {"data": snapshot})

        if method == "GET" and action in {"documents", "stock", "backorders", "shipments"}:
            return _json_response(200, {"data": _read_business(action, operator, frappe.request.args)})

        if method == "GET" and action == "whoami":
            operation = "whoami"
            roles = sorted(set(frappe.get_roles(operator)))
            full_name = frappe.db.get_value("User", operator, "full_name") or operator
            primary_role = next((code for name, code in ROLE_PRIORITY if name in roles), "unmapped")
            companies = _user_restricted_values(operator, "Company")
            warehouses = _user_restricted_values(operator, "Warehouse")
            return _json_response(
                200,
                {
                    "data": {
                        "authenticated": True,
                        "user": operator,
                        "fullName": full_name,
                        "roles": roles,
                        "primaryRole": primary_role,
                        "csrfToken": "" if _native_token() else _session_csrf_token(ensure=True),
                        "scopes": {
                            "companies": sorted(companies) if companies is not None else None,
                            "warehouses": sorted(warehouses) if warehouses is not None else None,
                        },
                    }
                },
            )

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

        if method == "GET" and action == "quotation_options":
            operation = "quotation_options"
            status, payload, doctype, doc_id = _handle_quotation_options()
            return _json_response(status, payload)

        if method == "GET" and action == "order_options":
            return _json_response(200, {"data": _order_options(operator, frappe.request.args.get("orderType"))})
        if method == "GET" and action in ("orders", "quotations"):
            kind = "quotation" if action == "quotations" else frappe.request.args.get("orderType")
            return _json_response(200, {"data": _trade_receipt(operator, kind)})
        if method == "GET" and action in ("order", "quotation"):
            kind, doc = _trade_doc(operator, draft_id, quotation=action == "quotation")
            return _json_response(200, {"data": _serialize_trade(kind, doc)})
        if ((method == "POST" and action in ("orders", "quotations"))
                or (method == "PUT" and action in ("order", "quotation"))):
            kind = "quotation" if action.startswith("quotation") else "order"
            status, payload, doctype, doc_id = _save_trade(operator, kind, draft_id or "")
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
        if is_write:
            frappe.db.rollback()
            _record_audit(operator, operation, doctype, doc_id, error.status, error.code, commit=True)
        return _json_response(error.status, {"error": _localize_error_dict(error.error, _request_is_english())})

    except (frappe.PermissionError, ApprovalBoundaryError) as error:
        if is_write:
            frappe.db.rollback()
            _record_audit(operator, operation, doctype, doc_id, 403, "FORBIDDEN", commit=True)
        err = {"code": "FORBIDDEN", "message": str(error) or "当前身份无权执行此操作。", "issues": []}
        return _json_response(403, {"error": _localize_error_dict(err, _request_is_english())})

    except frappe.ValidationError as error:
        if is_write:
            frappe.db.rollback()
            _record_audit(operator, operation, doctype, doc_id, 422, "VALIDATION_ERROR", commit=True)
        err = {"code": "VALIDATION_ERROR", "message": str(error) or "单据校验未通过。", "issues": []}
        return _json_response(422, {"error": _localize_error_dict(err, _request_is_english())})
