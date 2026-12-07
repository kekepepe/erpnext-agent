"""Session-scoped Sales Order management report and compatibility workbook."""

from datetime import date, datetime, timedelta
from decimal import Decimal
import os
from urllib.parse import quote

import frappe
from frappe.permissions import can_export
from frappe.utils import get_system_timezone
from werkzeug.wrappers import Response

from .business_api import ApiError
from .export_access import AuthorizedExport, _number, _sum, format_selected_label, parse_csv_ids
from .export_layouts_v1 import SALES
from .export_xlsx import render_xlsx


ORDER = "Sales Order"
DELIVERY = "Delivery Note"
INVOICE = "Sales Invoice"
PAYMENT = "Payment Entry"
MAX_ORDERS = 500
MAX_SOURCES = 2000
MAX_LINES = 10000
TOLERANCE = Decimal("0.000001")
FILTER_KEYS = {
    "order_status", "party", "item", "created_by", "warehouse", "order_id",
    "completion_status", "time_type",
}
UNAVAILABLE = {field.key for field in SALES.snapshot} - FILTER_KEYS - {"period"}
PENDING = {
    "generation_status": "待确认：生单对应出库还是开票。",
    "receivable_amount": "待确认：待收款的结算范围及跨单分配规则。",
    "collection_status": "待确认：收款状态及退款归属规则。",
    "completed_amount": "待确认：完成金额的计价、税费及退货规则。",
    "difference_amount": "待确认：完成金额口径确定后计算。",
}
STATUS = {
    "Draft": "草稿", "To Deliver and Bill": "待交货和开票",
    "To Bill": "待开票", "To Deliver": "待交货", "Completed": "已完成",
    "Cancelled": "已撤销", "Closed": "已关闭", "On Hold": "暂挂",
}


def _invalid(message):
    return ApiError(400, "INVALID_SALES_EXPORT_QUERY", message)


def _forbidden(message):
    return ApiError(403, "SALES_EXPORT_FORBIDDEN", message)


def _limit():
    return ApiError(422, "SALES_EXPORT_LIMIT", "结果超过查询上限，请缩小时间范围或指定单号。")


def _day(value):
    try:
        day = date.fromisoformat(value)
        if value != day.isoformat() or day < date(1900, 1, 1) or day == date.max:
            raise ValueError
        return day
    except ValueError:
        raise _invalid("请使用 YYYY-MM-DD 格式的日期。") from None


def _query(args):
    if set(args) - FILTER_KEYS - {"company", "from_date", "to_date", "preview", "order_ids"}:
        raise _invalid("包含不可用筛选项。")
    query = {}
    for key in args:
        value = args.get(key)
        if len(args.getlist(key)) != 1 or not value or not value.strip():
            raise _invalid("筛选项必须为单个有效值。")
        if key == "order_ids":
            query[key] = parse_csv_ids(value, MAX_ORDERS, _invalid)
            continue
        if len(value) > 140:
            raise _invalid("筛选项必须为单个有效值。")
        query[key] = value.strip()
    if "company" not in query:
        raise _invalid("请选择公司。")
    query.setdefault("time_type", "transaction_date")
    if query["time_type"] not in {"transaction_date", "creation"}:
        raise _invalid("时间类型仅支持订单日期或录入时间。")
    for key in ("from_date", "to_date"):
        if key in query:
            query[key] = _day(query[key])
    if "from_date" in query and "to_date" in query and query["from_date"] > query["to_date"]:
        raise _invalid("起始日期不得晚于结束日期。")
    if "preview" in query and (
        query["preview"] != "synthetic"
        or os.environ.get("ERP_EXPORT_SYNTHETIC_SITE") != frappe.local.site
    ):
        raise _invalid("合成预览仅在专用验收站启用。")
    return query


def _status(doc, fields, full_order):
    if doc.docstatus == 0:
        return "草稿"
    if doc.docstatus == 2:
        return "已撤销"
    if not full_order:
        return "已提交"
    workflow = doc.get("workflow_state") if "workflow_state" in fields else None
    status = STATUS.get(doc.status) if "status" in fields else None
    return workflow or status or "已提交"


def _order_warehouse(doc, row, fields):
    return row.warehouse or (doc.get("set_warehouse") if "set_warehouse" in fields else None)


class SalesOrderReport(AuthorizedExport):
    limit_error = staticmethod(_limit)

    def __init__(self, query, download):
        super().__init__(query, download)
        self.notes = set(PENDING.values())

    def orders(self):
        query = self.query
        fields = self.readable_fields(ORDER)
        line_fields = self.readable_fields("Sales Order Item", ORDER)
        required = {"company", "items", query["time_type"]}
        required.update({"party": "customer", "created_by": "owner", "order_id": "name", "order_ids": "name"}[key]
                        for key in ("party", "created_by", "order_id", "order_ids") if key in query)
        if not required <= fields or "warehouse" not in line_fields or (
            "item" in query and "item_code" not in line_fields
        ):
            raise _forbidden("无权读取筛选项或订单范围字段。")
        if not self.in_scope("Company", self.company, ORDER, "Sales Order Item"):
            raise _forbidden("无权访问所选公司。")
        if "warehouse" in query and not self.in_scope(
            "Warehouse", query["warehouse"], ORDER, "Sales Order Item"
        ):
            raise _forbidden("无权访问所选仓库。")
        if not frappe.get_list("Company", filters={"name": self.company}, fields=["name"], limit=1):
            raise _forbidden("无权访问所选公司。")

        filters = [[ORDER, "company", "=", self.company]]
        for key, field in (("party", "customer"), ("created_by", "owner"), ("order_id", "name")):
            if key in query:
                filters.append([ORDER, field, "=", query[key]])
        if "order_ids" in query:
            filters.append([ORDER, "name", "in", query["order_ids"]])
        time_field = query["time_type"]
        if "from_date" in query:
            filters.append([ORDER, time_field, ">=", query["from_date"].isoformat()])
        if "to_date" in query:
            filters.append([ORDER, time_field, "<", (query["to_date"] + timedelta(days=1)).isoformat()])

        line_count = 0
        for doc in self.documents(ORDER, filters, MAX_ORDERS):
            if self.download and not doc.has_permission("export"):
                continue
            items = doc.get("items") or []
            line_count += len(items)
            if line_count > MAX_LINES:
                raise _limit()
            visible = [row for row in items if self.in_scope(
                "Warehouse", _order_warehouse(doc, row, fields), ORDER, row.doctype
            )]
            if query.get("warehouse"):
                visible = [row for row in visible
                           if _order_warehouse(doc, row, fields) == query["warehouse"]]
            if not visible or ("item" in query and not any(row.item_code == query["item"] for row in visible)):
                continue
            full_order = len(visible) == len(items)
            order_status = _status(doc, fields, full_order)
            if "order_status" in query and order_status != query["order_status"]:
                continue
            yield doc, visible, full_order, order_status

    def sources(self, doctype, child, table, reference, keys, parent_fields, child_fields,
                extra=()):
        """Load only native-readable submitted parents linked to the scoped order lines."""
        if not keys:
            return []
        if not frappe.has_permission(doctype, "read") or not (
            {"company", table, *parent_fields} <= self.readable_fields(doctype)
            and {reference, *child_fields} <= self.readable_fields(child, doctype)
        ):
            return None
        if not self.in_scope("Company", self.company, doctype, child):
            return None
        filters = [[doctype, "company", "=", self.company], [doctype, "docstatus", "=", 1],
                   [child, reference, "in", sorted(keys)], *extra]
        documents = []
        line_count = 0
        for doc in self.documents(doctype, filters, MAX_SOURCES, child=child):
            if doc.docstatus != 1:
                continue
            line_count += len(doc.get(table) or [])
            if line_count > MAX_LINES:
                raise _limit()
            documents.append(doc)
        return documents

    def delivery_evidence(self, orders):
        keys = {row.name for doc, rows, _, _ in orders if doc.docstatus == 1 for row in rows}
        tracking = {"warehouse", "stock_qty", "qty", "stock_uom", "item_code"}
        deliveries = self.sources(
            DELIVERY, "Delivery Note Item", "items", "so_detail", keys,
            {"is_return", "return_against"}, tracking | {"against_sales_order", "dn_detail"},
        )
        stock_invoices = self.sources(
            INVOICE, "Sales Invoice Item", "items", "so_detail", keys,
            {"is_return", "return_against", "update_stock"},
            tracking | {"sales_order", "sales_invoice_item"},
            [[INVOICE, "update_stock", "=", 1]],
        )
        if deliveries is None or stock_invoices is None:
            return None
        matches = {}
        for docs, parent_link, original_link in (
            (deliveries, "against_sales_order", "dn_detail"),
            (stock_invoices, "sales_order", "sales_invoice_item"),
        ):
            originals = {row.name: (doc, row) for doc in docs if not doc.is_return
                         for row in doc.items if row.so_detail in keys}
            for doc in docs:
                for row in doc.items:
                    if row.so_detail not in keys:
                        continue
                    valid = self.in_scope("Warehouse", row.warehouse, doc.doctype, row.doctype)
                    stock_qty, qty = _number(row.stock_qty), _number(row.qty)
                    valid = valid and stock_qty is not None and qty is not None
                    if doc.is_return:
                        original = originals.get(row.get(original_link))
                        valid = valid and original is not None and stock_qty < 0 and qty < 0
                        if valid:
                            original_doc, original_row = original
                            valid = (doc.return_against == original_doc.name
                                     and row.so_detail == original_row.so_detail
                                     and self.in_scope("Warehouse", original_row.warehouse,
                                                       doc.doctype, row.doctype))
                    else:
                        valid = valid and stock_qty >= 0 and qty >= 0
                    matches.setdefault(row.so_detail, []).append(
                        (valid, row.get(parent_link), row.warehouse, row.item_code,
                         row.stock_uom, stock_qty, qty, bool(doc.is_return))
                    )
        return matches

    @staticmethod
    def completed(doc, row, warehouse_scope, matches):
        if doc.docstatus == 0:
            return Decimal(0)
        if doc.docstatus != 1 or matches is None:
            return None
        native_net, native_returns = _number(row.delivered_qty), _number(row.returned_qty)
        if native_net is None or native_returns is None:
            return None
        stock_qty = raw_net = raw_returns = Decimal(0)
        for valid, order_id, warehouse, item, uom, stock, qty, is_return in matches.get(row.name, []):
            # A differently sourced warehouse may be visible on the native order.
            # Its movement cannot be used for the warehouse-filtered line total.
            if not valid or (order_id, warehouse, item, uom) != (
                doc.name, warehouse_scope, row.item_code, row.stock_uom
            ):
                return None
            stock_qty += stock
            raw_net += qty
            if is_return:
                raw_returns -= qty
        # A native aggregate alone can include a document the session cannot read.
        # Require both signed delivery and return sums to match the authorized source rows.
        if abs(native_net - raw_net) > TOLERANCE or abs(native_returns - raw_returns) > TOLERANCE:
            return None
        return stock_qty

    def normalize(self, doc, lines, full_order, order_status, delivery):
        fields = self.readable_fields(ORDER)
        line_fields = self.readable_fields("Sales Order Item", ORDER)
        result = dict.fromkeys(column.key for column in SALES.columns)
        result.update({
            "customer": ((doc.get("customer_name") if "customer_name" in fields else None)
                         or (doc.customer if "customer" in fields else None)),
            "warehouse": "、".join(sorted({_order_warehouse(doc, row, fields) for row in lines}
                                         - {None, ""})) or None,
            "order_id": doc.name, "order_status": order_status,
        })
        ordered_at = doc.get(self.query["time_type"])
        if ordered_at:
            result["ordered_at"] = (datetime.fromisoformat(str(ordered_at)) if self.query["time_type"] == "creation"
                                    else date.fromisoformat(str(ordered_at)))
        currency = doc.currency if "currency" in fields else None
        if full_order and currency and "grand_total" in fields:
            result["ordered_amount"] = _number(doc.grand_total)
        if full_order and currency and {"advance_paid", "party_account_currency"} <= fields:
            advance = _number(doc.advance_paid)
            # Native advance is in the party-account currency. No inferred conversion.
            if doc.party_account_currency == currency or (not doc.party_account_currency and advance == 0):
                result["advance_amount"] = advance
        unit = None
        basic = {"stock_qty", "stock_uom"} <= line_fields
        if basic:
            units = {row.stock_uom for row in lines}
            if len(units) == 1 and None not in units and "" not in units:
                unit = units.pop()
                result["ordered_qty"] = _sum([_number(row.stock_qty) for row in lines])
        if basic and {"delivered_qty", "returned_qty", "item_code"} <= line_fields:
            completed = [self.completed(doc, row, _order_warehouse(doc, row, fields), delivery) for row in lines]
            ordered = [_number(row.stock_qty) for row in lines]
            if unit:
                result["completed_qty"] = _sum(completed)
                if result.get("ordered_qty") is not None and result["completed_qty"] is not None:
                    result["difference_qty"] = result["ordered_qty"] - result["completed_qty"]
            if None not in completed + ordered:
                if all(done >= required for done, required in zip(completed, ordered)):
                    result["completion_status"] = "已完成"
                elif any(done > 0 for done in completed):
                    result["completion_status"] = "部分完成"
                else:
                    result["completion_status"] = "未完成"
        return result, {"currency": currency, "quantity_unit": unit}

    def preview(self, orders, rows):
        # Count accessible source documents from explicit row references. Combined
        # invoice and payment totals never become a single order's settlement.
        selected = {row["order_id"] for row in rows}
        order_lines = {doc.name: {row.name for row in lines} for doc, lines, full, _ in orders
                       if full and doc.name in selected}
        invoices = self.sources(
            INVOICE, "Sales Invoice Item", "items", "sales_order", set(order_lines),
            {"is_return"}, {"so_detail", "warehouse"},
        )
        if invoices is None:
            return {}
        by_order = {order_id: {"invoices": set(), "credit_notes": set()}
                    for order_id in order_lines}
        for invoice in invoices:
            for item in invoice.items:
                if (item.so_detail in order_lines.get(item.sales_order, ())
                        and self.in_scope("Warehouse", item.warehouse, INVOICE, item.doctype)):
                    key = "credit_notes" if invoice.is_return else "invoices"
                    by_order[item.sales_order][key].add(invoice.name)
        invoice_ids = set().union(*(record["invoices"] | record["credit_notes"] for record in by_order.values()))
        payments = self.sources(
            PAYMENT, "Payment Entry Reference", "references", "reference_name",
            set(order_lines) | invoice_ids, {"payment_type"}, {"reference_doctype", "allocated_amount"},
        )
        result = {}
        for order_id, evidence in by_order.items():
            result[order_id] = {key: len(ids) for key, ids in evidence.items()}
            if payments is not None:
                related_invoices = evidence["invoices"] | evidence["credit_notes"]
                result[order_id]["order_allocation_entries"] = sum(
                    any(ref.reference_doctype == ORDER and ref.reference_name == order_id
                        and _number(ref.allocated_amount)
                        for ref in payment.references) for payment in payments
                )
                result[order_id]["linked_invoice_allocation_entries"] = sum(
                    any(ref.reference_doctype == INVOICE and ref.reference_name in related_invoices
                        and _number(ref.allocated_amount)
                        for ref in payment.references) for payment in payments
                )
        return result

    def read(self):
        if not frappe.has_permission(ORDER, "read"):
            raise _forbidden("无权读取销售订单。")
        if self.download and not (can_export(ORDER) or can_export(ORDER, is_owner=True)):
            raise _forbidden("无权导出销售订单。")
        orders = list(self.orders())
        delivery = self.delivery_evidence(orders)
        rows, units = [], []
        for doc, lines, full, status in orders:
            row, unit = self.normalize(doc, lines, full, status, delivery)
            if "completion_status" in self.query and row.get("completion_status") != self.query["completion_status"]:
                continue
            rows.append(row)
            units.append(unit)

        totals = {}
        for key, basis in (("advance_amount", "currency"), ("ordered_amount", "currency"),
                           ("ordered_qty", "quantity_unit"), ("completed_qty", "quantity_unit")):
            distinct = {unit[basis] for unit in units}
            if len(distinct) == 1 and None not in distinct:
                totals[key] = _sum([row.get(key) for row in rows])
        snapshot = {key: self.query.get(key, "全部") for key in FILTER_KEYS}
        if "order_ids" in self.query and "order_id" not in self.query:
            snapshot["order_id"] = format_selected_label(self.query["order_ids"], "单")
            self.notes.add(f"已勾选订单导出范围：{format_selected_label(self.query['order_ids'], '单')}。")
        snapshot.update({key: "不可用" for key in UNAVAILABLE})
        for key in PENDING.keys() & UNAVAILABLE:
            snapshot[key] = "待确认"
        if self.query.get("preview"):
            self.notes.add("合成预览：统计原生关联单据及分配证据，待确认的业务列留空。")
        zone = get_system_timezone()
        snapshot["time_type"] = "订单日期" if self.query["time_type"] == "transaction_date" else f"录入时间（{zone}）"
        start, end = self.query.get("from_date"), self.query.get("to_date")
        snapshot["period"] = f"{start or '不限'} 至 {end or '不限'}"
        self.notes.update({
            "订货金额：订单交易币种、含税总额（舍入前）。订单行受限时留空。",
            "预收款：原生已分配预收，限同币种，独立列示；发票分配不重复计入。",
            "数量按库存单位比较；混合或无可核对的授权来源时留空。跨币种或单位的合计留空。",
        })
        return {
            "rows": rows, "units": units, "totals": totals, "snapshot": snapshot,
            "notes": sorted(self.notes), "pending_fields": PENDING, "timezone": zone,
            "unavailable_filters": sorted(UNAVAILABLE),
            "synthetic_evidence": self.preview(orders, rows) if self.query.get("preview") else None,
        }


def sales_order_export(args, download=False):
    result = SalesOrderReport(_query(args), download).read()
    if not download:
        # JSON numbers are serialized as decimal strings to preserve precision.
        def json_value(value):
            if isinstance(value, (date, datetime)):
                return value.isoformat()
            return str(value) if isinstance(value, Decimal) else value

        result["rows"] = [{key: json_value(value) for key, value in row.items()} for row in result["rows"]]
        result["totals"] = {key: json_value(value) for key, value in result["totals"].items()}
        return result

    content = render_xlsx(
        "sales_order_management", result["rows"], snapshot=result["snapshot"], totals=result["totals"],
        notes="\n".join(result["notes"]), units=result["units"],
    )
    filename = quote("销售订单管理-v1.xlsx")
    return Response(content, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={
        "Content-Disposition": f"attachment; filename=sales-order-management-v1.xlsx; filename*=UTF-8''{filename}",
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
    })
