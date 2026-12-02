"""Read permission-checked ERPNext Sales Orders and Delivery Notes for commerce."""

from datetime import datetime, timezone
from decimal import InvalidOperation
from zoneinfo import ZoneInfo

import frappe
from frappe.permissions import get_user_permissions
from frappe.utils import get_datetime, get_system_timezone, get_time, getdate

from .catalog import decimal, exact
from .fulfillment import detail, fulfill_command, issue
from .model import CommerceError, ID_PATTERN
from .native import native_values
from .sales_draft_native import native_name
from .store import ORDER_QUERY, order_scope


DELIVERY = "Delivery Note"
SALES = "Sales Order"
MAX_DOCUMENTS = 100


def scoped_doc(doctype, name, order, access):
    try:
        doc = frappe.get_doc(doctype, name)
    except frappe.DoesNotExistError:
        return None
    permissions = get_user_permissions(access.actor) or {}
    warehouses = native_values(permissions, "Warehouse", doctype)
    if (not doc.has_permission("read")
            or doc.company != order["company_id"] or doc.customer != order["customer_id"]
            or warehouses is not None and any(row.warehouse not in warehouses for row in doc.items)
            or doctype == SALES and any(row.warehouse not in access.warehouses for row in doc.items)):
        raise CommerceError(403, "COMMERCE_NATIVE_READ_FORBIDDEN", "当前会话无权读取完整的关联原生单据。")
    return doc


def authorize(order, link, snapshot, access):
    doc = None
    if link and link["verified"] and link["native_name"] == native_name(order):
        doc = scoped_doc(SALES, link["native_name"], order, access)
    if snapshot:
        if snapshot["sales_order_id"] and doc is None:
            raise CommerceError(409, "FULFILLMENT_REFRESH_REQUIRED", "原生单据已变化，请重新读取履约。")
        for entry in snapshot["documents"]:
            if scoped_doc(DELIVERY, entry["id"], order, access) is None:
                raise CommerceError(409, "FULFILLMENT_REFRESH_REQUIRED", "原生单据已变化，请重新读取履约。")


def observed_time(value, site_tz):
    if not value:
        return None
    dt = get_datetime(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=site_tz)
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def linked_notes(name, source_items, order, access):
    if not frappe.has_permission(DELIVERY, "read", user=access.actor):
        raise CommerceError(403, "COMMERCE_NATIVE_READ_FORBIDDEN", "当前会话无权读取出库或退货单。")
    filters = [[DELIVERY, "company", "=", order["company_id"]], [DELIVERY, "customer", "=", order["customer_id"]],
               [DELIVERY, "docstatus", "in", [1, 2]]]

    def find(extra):
        return set(frappe.get_list(DELIVERY, filters=[*filters, extra], pluck="name", distinct=True,
                                   order_by="name asc", limit_page_length=MAX_DOCUMENTS + 1))

    names = find(["Delivery Note Item", "against_sales_order", "=", name])
    if source_items:
        names |= find(["Delivery Note Item", "so_detail", "in", list(source_items)])
    if names:
        names |= find([DELIVERY, "return_against", "in", sorted(names)])
    if len(names) > MAX_DOCUMENTS:
        raise CommerceError(503, "NATIVE_DELIVERY_LIMIT", "原生履约单数量超出本次读取范围。")
    docs = [scoped_doc(DELIVERY, candidate, order, access) for candidate in sorted(names)]
    if any(doc is None for doc in docs):
        raise CommerceError(503, "NATIVE_DELIVERY_CHANGED", "原生履约单在读取期间变化，请重试。")
    return docs


def verify_sales(doc, order, lines, differences):
    if doc.po_no != order["external_order_no"]:
        differences.append(issue("SALES_ORDER_SOURCE_MISMATCH"))
        return {}
    original = {line["line_number"]: line for line in lines}
    mapped = {}
    for row in doc.items:
        line = original.get(row.idx)
        if (not line or (row.item_code, row.warehouse, row.uom, row.stock_uom) != (
                line["variant_id"] or line["item_id"], order["warehouse_id"], line["sales_uom"], line["stock_uom"])
                or decimal(row.conversion_factor) != decimal(line["units_per_pack"])):
            differences.append(issue("SALES_ORDER_LINE_MISMATCH", line_number=row.idx))
            continue
        mapped[row.name] = line
        if decimal(row.qty) != decimal(line["quantity"]):
            differences.append(issue("NATIVE_ORDER_QUANTITY_MISMATCH", line_number=row.idx, unit=line["sales_uom"],
                                     expected=line["quantity"], actual=exact(decimal(row.qty))))
    for number in sorted(original.keys() - {line["line_number"] for line in mapped.values()}):
        differences.append(issue("SALES_ORDER_LINE_MISSING", line_number=number))
    if doc.currency != order["currency"]:
        differences.append(issue("NATIVE_ORDER_CURRENCY_MISMATCH", expected=order["currency"], actual=doc.currency))
    elif decimal(doc.grand_total) != decimal(order["total_amount"]):
        differences.append(issue("NATIVE_ORDER_AMOUNT_MISMATCH", currency=doc.currency, expected=order["total_amount"],
                                 actual=exact(decimal(doc.grand_total))))
    return mapped


def normalize_notes(notes, order, doc, mapped, site_tz, differences):
    deliveries = {note.name: note for note in notes}
    matched = {}
    documents = []
    now = datetime.now(timezone.utc)
    for note in sorted(notes, key=lambda note: (bool(note.is_return), note.name)):
        is_return = bool(note.is_return)
        posting = datetime.combine(getdate(note.posting_date), get_time(note.posting_time))
        observation = {"id": note.name, "docstatus": int(note.docstatus), "is_return": is_return,
                       "return_against": None, "currency": note.currency, "return_amount": None,
                       "changed_at": observed_time(note.modified, site_tz),
                       "posted_at": observed_time(posting, site_tz),
                       "lines": []}
        original = deliveries.get(note.return_against) if is_return else None
        if original and not original.is_return:
            observation["return_against"] = original.name
        if int(note.docstatus) == 1 and datetime.fromisoformat(observation["posted_at"]) > now:
            differences.append(issue("FUTURE_NATIVE_POSTING", document_id=note.name))
            documents.append(observation)
            continue
        for row in note.items:
            original_line = matched.get((note.return_against, row.dn_detail)) if is_return else None
            if row.against_sales_order != doc.name and row.so_detail not in mapped and not original_line:
                continue
            line = mapped.get(row.so_detail)
            if (not line or row.against_sales_order != doc.name
                    or is_return and (not original or original.is_return or original_line != row.so_detail
                                      or int(note.docstatus) == 1 and int(original.docstatus) != 1)):
                differences.append(issue("NATIVE_RETURN_LINK_MISSING" if is_return else "NATIVE_DELIVERY_LINK_MISSING",
                                         document_id=note.name, line_number=line["line_number"] if line else None))
                continue
            qty = decimal(row.stock_qty)
            if ((row.item_code, row.warehouse, row.stock_uom) != (
                    line["variant_id"] or line["item_id"], order["warehouse_id"], line["stock_uom"])
                    or (qty >= 0 if is_return else qty <= 0)):
                differences.append(issue("NATIVE_MOVEMENT_LINE_MISMATCH", document_id=note.name,
                                         line_number=line["line_number"]))
                continue
            if not is_return:
                matched[(note.name, row.name)] = row.so_detail
            observation["lines"].append({"line_number": line["line_number"], "native_line_id": row.name,
                                         "original_line_id": row.dn_detail if is_return else None,
                                         "stock_uom": row.stock_uom, "quantity": exact(abs(qty))})
        if not observation["lines"]:
            differences.append(issue("NATIVE_RETURN_LINK_MISSING" if is_return else "NATIVE_DELIVERY_LINK_MISSING",
                                     document_id=note.name))
        if is_return and int(note.docstatus) == 1:
            if len(observation["lines"]) != len(note.items):
                differences.append(issue("RETURN_AMOUNT_UNALLOCATED", document_id=note.name))
            else:
                observation["return_amount"] = exact(abs(decimal(note.grand_total)))
        documents.append(observation)
    return documents


def read_native(order, lines, link, previous, access):
    state = {"association": "missing", "id": None, "docstatus": None, "status": None, "updated_at": None,
             "quantities_complete": False, "documents": [], "differences": []}
    if link is None or not link["verified"] or link["native_name"] != native_name(order):
        state["differences"].append(issue("SALES_ORDER_LINK_MISSING" if link is None else "SALES_ORDER_LINK_CONFLICT"))
        return state
    try:
        doc = scoped_doc(SALES, link["native_name"], order, access)
        if doc is None:
            state["differences"].append(issue("NATIVE_SALES_ORDER_MISSING"))
            return state
        site_tz = ZoneInfo(get_system_timezone())
        differences = state["differences"]
        mapped = verify_sales(doc, order, lines, differences)
        notes = linked_notes(doc.name, {row.name for row in doc.items}, order, access)
        documents = normalize_notes(notes, order, doc, mapped, site_tz, differences)
        if previous:
            observed = {entry["id"] for entry in documents}
            for entry in previous["documents"]:
                if entry["id"] in observed:
                    continue
                old_doc = scoped_doc(DELIVERY, entry["id"], order, access)
                if old_doc is not None or entry["docstatus"] == 1:
                    differences.append(issue("PREVIOUS_NATIVE_DELIVERY_NOT_OBSERVED", document_id=entry["id"]))
        if int(doc.docstatus) == 0 and any(entry["docstatus"] == 1 for entry in documents):
            differences.append(issue("NATIVE_ORDER_NOT_SUBMITTED"))
        incomplete = {
            "SALES_ORDER_SOURCE_MISMATCH", "SALES_ORDER_LINE_MISMATCH", "SALES_ORDER_LINE_MISSING",
            "NATIVE_DELIVERY_LINK_MISSING", "NATIVE_RETURN_LINK_MISSING", "NATIVE_MOVEMENT_LINE_MISMATCH",
            "FUTURE_NATIVE_POSTING", "NATIVE_ORDER_NOT_SUBMITTED", "PREVIOUS_NATIVE_DELIVERY_NOT_OBSERVED",
        }
        state.update(association="linked", id=doc.name, docstatus=int(doc.docstatus), status=doc.status,
                     updated_at=max([observed_time(doc.modified, site_tz), *(d["changed_at"] for d in documents)]),
                     quantities_complete=bool(mapped) and not any(row["code"] in incomplete for row in differences),
                     documents=documents)
        return state
    except frappe.PermissionError as error:
        raise CommerceError(403, "COMMERCE_NATIVE_READ_FORBIDDEN", "当前会话无权读取原生履约。") from error
    except (frappe.QueryTimeoutError, frappe.QueryDeadlockError, InvalidOperation, ValueError) as error:
        raise CommerceError(503, "NATIVE_FULFILLMENT_UNAVAILABLE", "原生履约暂不可读，请重试。") from error


def dispatch_order(store, access, method, order_id, endpoint, read_json_body):
    def check(order, link, snapshot):
        authorize(order, link, snapshot, access)

    if method == "GET" and endpoint == "fulfillment":
        if frappe.request.args:
            raise CommerceError(400, "INVALID_COMMERCE_QUERY", "履约详情不接受查询参数。")
        with store._transaction() as db:
            return detail(store, db, access, order_id, check, with_audit=True)
    if method == "POST" and endpoint in {"fulfillment", "aftersales"}:
        def read(order, lines, link, previous):
            return read_native(order, lines, link, previous, access)

        return fulfill_command(store, access, order_id, "refresh" if endpoint == "fulfillment" else endpoint,
                               read_json_body(), frappe.get_request_header("Idempotency-Key"), read, check)
    raise CommerceError(404, "NOT_FOUND", "找不到此功能。")


def reconciliation(store, access, args):
    access.require_staff()
    after, limit = args.get("after", ""), args.get("limit", "20")
    if (set(args) - {"after", "limit"} or (after and not ID_PATTERN.fullmatch(after))
            or limit not in {str(value) for value in range(1, 51)}):
        raise CommerceError(400, "INVALID_COMMERCE_QUERY", "对账分页参数无效。")
    def check(order, link, snapshot):
        authorize(order, link, snapshot, access)

    page_size = int(limit)
    where, params = order_scope(access)
    rows = []
    with store._transaction() as db:
        scoped = list(db.execute(
            f"""SELECT o.id {ORDER_QUERY} WHERE {where} AND o.id > ?
                AND EXISTS (SELECT 1 FROM fulfillment_snapshot f WHERE f.order_id = o.id)
                ORDER BY o.id LIMIT ?""", (*params, after, page_size + 1),
        ))
        for summary in scoped[:page_size]:
            try:
                item = detail(store, db, access, summary["id"], check)
            except CommerceError as error:
                if error.code not in {"COMMERCE_NATIVE_READ_FORBIDDEN", "FULFILLMENT_REFRESH_REQUIRED"}:
                    raise
                continue
            snapshot = item["snapshot"]
            fields = ("source", "version", "observed_at", "native_updated_at", "association",
                      "reconciliation_state", "settlement", "differences")
            rows.append({"order_id": item["order_id"], **{field: snapshot[field] for field in fields}})
    return {"orders": rows, "next_after": scoped[page_size - 1]["id"] if len(scoped) > page_size else None}
