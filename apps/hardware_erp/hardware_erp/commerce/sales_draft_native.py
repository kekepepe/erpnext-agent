"""Create or recover an ERPNext Sales Order draft under the current operator."""

from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json
from zoneinfo import ZoneInfo

import frappe

from .catalog_native import check_native_mapping
from .model import CommerceError, ID_PATTERN, utc_now


DOCTYPE = "Sales Order"


def native_name(order):
    source = json.dumps([order["company_id"], order["channel_id"], order["external_order_no"]],
                        ensure_ascii=False, separators=(",", ":"))
    return "COM-SO-" + sha256(source.encode()).hexdigest()


def draft_fields(order, confirmation, lines):
    # A synthetic draft has no delivery promise. Use the confirmation business
    # date as the native mandatory date until staff set the actual delivery date.
    day = datetime.fromisoformat(confirmation["occurred_at"]).astimezone(ZoneInfo("Asia/Shanghai")).date()
    return {
        "doctype": DOCTYPE, "company": order["company_id"], "customer": order["customer_id"],
        "currency": order["currency"], "transaction_date": str(day), "delivery_date": str(day),
        "po_no": order["external_order_no"], "set_warehouse": order["warehouse_id"],
        "ignore_pricing_rule": 1, "reserve_stock": 0,
        "items": [{
            "item_code": line["variant_id"] or line["item_id"], "warehouse": order["warehouse_id"],
            "delivery_date": str(day), "uom": line["sales_uom"], "stock_uom": line["stock_uom"],
            "conversion_factor": float(line["units_per_pack"]), "qty": float(line["quantity"]),
            "rate": float(line["unit_price"]),
        } for line in lines],
    }


def verify_native(doc, fields, order, lines):
    doc.check_permission("read")
    if int(doc.docstatus) != 0:
        raise CommerceError(409, "NATIVE_ORDER_NOT_DRAFT", "关联的原生销售订单已离开草稿状态。")

    header = ("company", "customer", "currency", "po_no", "transaction_date", "delivery_date")
    text_fields = ("item_code", "warehouse", "delivery_date", "uom", "stock_uom")
    numeric_fields = (("conversion_factor", "units_per_pack"), ("qty", "quantity"), ("rate", "unit_price"))
    matches = (
        all(str(doc.get(field)) == fields[field] for field in header)
        and Decimal(str(doc.grand_total)) == Decimal(order["total_amount"])
        and len(doc.items) == len(lines)
        and all(
            all(str(item.get(field)) == expected[field] for field in text_fields)
            and all(Decimal(str(item.get(field))) == Decimal(line[snapshot_field])
                    for field, snapshot_field in numeric_fields)
            and Decimal(str(item.amount)) == Decimal(line["line_amount"])
            for item, expected, line in zip(doc.items, fields["items"], lines)
        )
    )
    if not matches:
        raise CommerceError(409, "NATIVE_DRAFT_MISMATCH", "原生草稿与已确认订单的范围、商品或金额不一致。")


def load_or_create(name, order, confirmation, lines, *, linked):
    fields = draft_fields(order, confirmation, lines)
    try:
        # Keep the draft stable while checking its native fields and linking it.
        doc = frappe.get_doc(DOCTYPE, name, for_update=True)
    except frappe.DoesNotExistError:
        if linked:
            raise CommerceError(409, "NATIVE_DRAFT_MISSING", "关联的原生草稿不存在，请核对原单。") from None
        doc = None

    if doc is None:
        doc = frappe.get_doc(fields)
        doc.check_permission("create")
        try:
            for line in lines:
                check_native_mapping(dict(line))
            doc.insert(set_name=name)
            verify_native(doc, fields, order, lines)
        except Exception:
            # Business API serializes expected domain errors as responses. Roll
            # back here before handing one off, including errors after insert.
            frappe.db.rollback()
            raise
        # The native transaction must precede the extension link. A lost
        # response or a failed link write can recover this deterministic name.
        frappe.db.commit()
    else:
        verify_native(doc, fields, order, lines)
    return doc.name


def bridge(store, access, order_id, body, key):
    access.require_review()
    if (not isinstance(body, dict) or set(body) != {"expected_version"}
            or type(body["expected_version"]) is not int or body["expected_version"] < 1):
        raise CommerceError(422, "INVALID_SALES_DRAFT_REQUEST", "请提供已确认订单的正整数版本。")
    if not isinstance(key, str) or not ID_PATTERN.fullmatch(key):
        raise CommerceError(400, "INVALID_IDEMPOTENCY_KEY", "请求缺少有效的 Idempotency-Key。")

    # Serialize bridge/review/intake decisions in the existing site-local store.
    # Frappe's native document primary key additionally prevents duplicate inserts.
    with store._transaction(write=True) as db:
        order = store._order(db, access, order_id)
        if body["expected_version"] != order["version"]:
            raise CommerceError(409, "COMMERCE_VERSION_CONFLICT", "订单状态已变化，请回读后重试。")
        if order["order_state"] != "confirmed":
            raise CommerceError(409, "ORDER_NOT_CONFIRMED", "只有人工确认的渠道订单可以生成销售草稿。")
        if db.execute(
            """SELECT 1 FROM channel_order WHERE channel_id = ? AND external_order_no = ?
               AND source_revision > ? LIMIT 1""",
            (order["channel_id"], order["external_order_no"], order["source_revision"]),
        ).fetchone():
            raise CommerceError(409, "SOURCE_REVISION_SUPERSEDED", "该来源修订已被更新的修订替代。")
        receipt = db.execute("SELECT * FROM order_receipt WHERE order_id = ?", (order_id,)).fetchone()
        confirmation = db.execute(
            """SELECT event_id, occurred_at FROM order_transition WHERE order_id = ?
               AND axis = 'order' AND previous_state = 'pending_review' AND next_state = 'confirmed'
               ORDER BY version DESC LIMIT 1""",
            (order_id,),
        ).fetchone()
        if not receipt or receipt["issues"] != "[]" or not confirmation:
            raise CommerceError(409, "SALES_DRAFT_CONFIRMATION_REQUIRED", "缺少已通过的接单快照或人工复核记录。")
        lines = db.execute(
            "SELECT * FROM order_line WHERE order_id = ? ORDER BY line_number", (order_id,),
        ).fetchall()
        if not lines:
            raise CommerceError(409, "SALES_DRAFT_LINES_REQUIRED", "缺少已确认商品行。")

        name = native_name(order)
        link = db.execute("SELECT * FROM sales_draft_link WHERE order_id = ? OR native_name = ?",
                          (order_id, name)).fetchone()
        identity = (order_id, name, confirmation["event_id"], receipt["request_digest"])
        if link and tuple(link[field] for field in (
            "order_id", "native_name", "confirmation_id", "receipt_digest",
        )) != identity:
            raise CommerceError(409, "SALES_DRAFT_LINK_CONFLICT", "当前确认快照与已关联的来源不一致。")
        # Authentication and scope resolution opened a read snapshot before
        # this lock. Start a fresh native transaction after the preceding
        # bridge has committed. This command has made no ERP writes yet.
        frappe.db.rollback()
        load_or_create(name, order, confirmation, lines, linked=link is not None)
        if link is None:
            db.execute("INSERT INTO sales_draft_link VALUES (?, ?, ?, ?, ?, ?)",
                       (*identity, utc_now(), access.actor))
        return {"order_id": order_id, "source_revision": order["source_revision"],
                "version": order["version"], "sales_order_id": name, "docstatus": 0}
