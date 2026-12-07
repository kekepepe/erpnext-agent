"""Read-only, session-scoped Stock Movement document query and compatibility XLSX."""

from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from urllib.parse import quote

import frappe
from frappe.permissions import can_export
from frappe.utils import get_system_timezone
from werkzeug.wrappers import Response

from .business_api import ApiError
from .export_access import AuthorizedExport, _number, _sum, format_selected_label, parse_csv_ids
from .export_layouts_v1 import STOCK
from .export_xlsx import render_xlsx


LAYOUT = "stock_movement_documents"
MAX_DOCS_PER_TYPE = 500
MAX_TOTAL_DOCS = 1000
MAX_LINES = 10000
ZERO = Decimal(0)

SOURCES = {
    "purchase_receipt": {
        "doctype": "Purchase Receipt",
        "child": "Purchase Receipt Item",
        "label": "采购入库单",
        "party_doctype": "Supplier",
        "party_field": "supplier",
        "party_name_field": "supplier_name",
        "update_stock_only": False,
    },
    "delivery_note": {
        "doctype": "Delivery Note",
        "child": "Delivery Note Item",
        "label": "销售出库单",
        "party_doctype": "Customer",
        "party_field": "customer",
        "party_name_field": "customer_name",
        "update_stock_only": False,
    },
    "stock_entry": {
        "doctype": "Stock Entry",
        "child": "Stock Entry Detail",
        "label": "库存移动单",
        "party_doctype": "Supplier",
        "party_field": "supplier",
        "party_name_field": "supplier_name",
        "update_stock_only": False,
    },
    "stock_reconciliation": {
        "doctype": "Stock Reconciliation",
        "child": "Stock Reconciliation Item",
        "label": "库存盘点调整单",
        "party_doctype": None,
        "party_field": None,
        "party_name_field": None,
        "update_stock_only": False,
    },
    "sales_invoice": {
        "doctype": "Sales Invoice",
        "child": "Sales Invoice Item",
        "label": "销售发票（更新库存）",
        "party_doctype": "Customer",
        "party_field": "customer",
        "party_name_field": "customer_name",
        "update_stock_only": True,
    },
    "purchase_invoice": {
        "doctype": "Purchase Invoice",
        "child": "Purchase Invoice Item",
        "label": "采购发票（更新库存）",
        "party_doctype": "Supplier",
        "party_field": "supplier",
        "party_name_field": "supplier_name",
        "update_stock_only": True,
    },
}

STATUSES = {
    "all": "全部",
    "active": "未撤销",
    "draft": "草稿",
    "submitted": "已提交",
    "cancelled": "已撤销",
}
DOCSTATUSES = {
    "all": [0, 1, 2],
    "active": [0, 1],
    "draft": [0],
    "submitted": [1],
    "cancelled": [2],
}
DOCSTATUS_LABELS = {0: "草稿", 1: "已提交", 2: "已撤销"}

STOCK_ENTRY_PURPOSES = {
    "Material Receipt": ("material_receipt", "物料移入"),
    "Material Issue": ("material_issue", "物料移出"),
    "Material Transfer": ("material_transfer", "跨仓调拨"),
    "Material Transfer for Manufacture": ("transfer_for_manufacture", "生产领料调拨"),
    "Material Consumption for Manufacture": ("consumption_for_manufacture", "生产耗用"),
    "Manufacture": ("manufacture", "生产入库"),
    "Repack": ("repack", "重新包装"),
    "Disassemble": ("disassemble", "拆解"),
    "Send to Subcontractor": ("send_to_subcontractor", "委外发料"),
    "Receive from Customer": ("receive_from_customer", "客供料入库"),
    "Return Raw Material to Customer": ("return_raw_material", "客供料退回"),
    "Subcontracting Delivery": ("subcontracting_delivery", "委外出库"),
    "Subcontracting Return": ("subcontracting_return", "委外退回"),
}

BUSINESS_TYPES = {
    "purchase_receipt": "采购入库",
    "purchase_return": "采购退货",
    "sales_delivery": "销售出库",
    "sales_return": "销售退货",
    "purchase_invoice_receipt": "采购发票入库",
    "purchase_invoice_return": "采购发票退货",
    "sales_invoice_delivery": "销售发票出库",
    "sales_invoice_return": "销售发票退货",
    "opening_stock": "期初库存",
    "stock_reconciliation": "库存盘点调整",
    "value_adjustment": "价值调整",
    **{code: label for code, label in STOCK_ENTRY_PURPOSES.values()},
}

# Legacy red-ink reversal (红冲) is pending formal confirmation and never alters
# the default scope. Explicit native evidence filters stay separate and labeled.
REVERSAL_FILTERS = {
    "pending": "待确认",
    "exclude_returns": "仅排除原生退货（非正式红冲口径）",
    "only_returns": "仅原生退货（非正式红冲口径）",
    "exclude_cancelled": "仅排除已撤销单据（非正式红冲口径）",
    "only_cancelled": "仅已撤销单据（非正式红冲口径）",
    "only_value_adjustment": "仅价值调整（非正式红冲口径）",
    "exclude_value_adjustment": "仅排除价值调整（非正式红冲口径）",
}

PENDING = {
    "reversal_filter": "待确认：旧系统红冲与 ERPNext 退货、撤销或红字调整的正式对应口径尚未确认，默认不改变查询范围。",
    "accounting_status": "待确认：单据状态与库存/总账过账证据分开判定，已提交不代表财务核算成功。",
}

ALLOWED_QUERY_KEYS = {
    "company", "from_date", "to_date", "time_type", "document_type",
    "document_status", "business_type", "reversal_filter", "warehouse",
    "document_id", "document_ids", "party",
}


def _invalid(message):
    return ApiError(400, "INVALID_STOCK_EXPORT_QUERY", message)


def _forbidden(message):
    return ApiError(403, "STOCK_EXPORT_FORBIDDEN", message)


def _limit():
    return ApiError(422, "STOCK_EXPORT_LIMIT", "结果超过查询上限，请缩小时间范围或指定单据类型与编号。")


def _parse_day(value):
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value or parsed < date(1900, 1, 1) or parsed == date.max:
            raise ValueError
        return parsed
    except ValueError:
        raise _invalid("请使用 YYYY-MM-DD 格式的日期。") from None


def parse_query(args):
    if set(args) - ALLOWED_QUERY_KEYS:
        raise _invalid("包含不可用筛选项。")
    query = {}
    for key in args:
        value = args.get(key)
        if len(args.getlist(key)) != 1 or not value or not value.strip():
            raise _invalid("筛选项必须为单个有效值。")
        if key == "document_ids":
            query[key] = parse_csv_ids(value, MAX_TOTAL_DOCS, _invalid)
            continue
        if len(value) > 140:
            raise _invalid("筛选项必须为单个有效值。")
        query[key] = value.strip()
    if "company" not in query:
        raise _invalid("请选择公司。")
    for key in ("from_date", "to_date"):
        if key in query:
            query[key] = _parse_day(query[key])
    if "from_date" in query and "to_date" in query and query["from_date"] > query["to_date"]:
        raise _invalid("起始日期不得晚于结束日期。")
    query.setdefault("time_type", "creation")
    if query["time_type"] not in {"creation", "posting_date"}:
        raise _invalid("时间基准仅支持录单时间或过账日期。")
    if "document_type" in query and query["document_type"] not in SOURCES:
        raise _invalid("请选择有效的单据类型。")
    query.setdefault("document_status", "all")
    if query["document_status"] not in STATUSES:
        raise _invalid("请选择有效的单据状态。")
    if "business_type" in query and query["business_type"] not in BUSINESS_TYPES:
        raise _invalid("请选择有效的业务类型。")
    query.setdefault("reversal_filter", "pending")
    if query["reversal_filter"] not in REVERSAL_FILTERS:
        raise _invalid("请选择有效的红冲过滤选项。")
    return query


def _sr_qty_diff(row, line_fields):
    if "quantity_difference" in line_fields and row.get("quantity_difference") not in (None, ""):
        return _number(row.get("quantity_difference"))
    if {"qty", "current_qty"} <= line_fields:
        qty = _number(row.get("qty"))
        cur = _number(row.get("current_qty"))
        if qty is not None and cur is not None:
            return qty - cur
    return None


class StockMovementReport(AuthorizedExport):
    limit_error = staticmethod(_limit)

    def __init__(self, query, download):
        super().__init__(query, download)
        self.party_access = {}
        self.item_uoms = {}

    def _check_company(self):
        if not frappe.get_list("Company", filters={"name": self.company}, pluck="name", limit=1):
            raise _forbidden("无权访问所选公司。")

    def _target_sources(self):
        if "document_type" in self.query:
            keys = [self.query["document_type"]]
        else:
            keys = list(SOURCES)
        allowed = []
        excluded = []
        for key in keys:
            spec = SOURCES[key]
            dt, child = spec["doctype"], spec["child"]
            if not frappe.has_permission(dt, "read"):
                excluded.append({"document_type": key, "doctype": dt, "reason": "no_read_permission"})
                continue
            if self.download and not (can_export(dt) or can_export(dt, is_owner=True)):
                excluded.append({"document_type": key, "doctype": dt, "reason": "no_export_permission"})
                continue
            if not self.in_scope("Company", self.company, dt, child):
                excluded.append({"document_type": key, "doctype": dt, "reason": "company_out_of_scope"})
                continue
            fields = self.readable_fields(dt)
            line_fields = self.readable_fields(child, dt)
            required_parent = {"company", "items", "creation", "docstatus"}
            if self.query["time_type"] == "posting_date":
                required_parent.add("posting_date")
            if spec["update_stock_only"]:
                required_parent.add("update_stock")
            required_child = {"s_warehouse", "t_warehouse"} if dt == "Stock Entry" else {"warehouse"}
            if not required_parent <= fields or not required_child <= line_fields:
                excluded.append({"document_type": key, "doctype": dt, "reason": "field_permission_restricted"})
                continue
            allowed.append((key, spec))
        if "document_type" in self.query and not allowed:
            action = "导出" if self.download else "读取"
            raise _forbidden(f"无权{action}所选单据类型。")
        if not allowed:
            action = "导出" if self.download else "读取"
            raise _forbidden(f"当前身份无权{action}任何库存变动源单。")
        return allowed, excluded

    def _check_warehouse_filter(self, allowed_sources):
        wh = self.query.get("warehouse")
        if not wh:
            return
        if not frappe.get_list(
            "Warehouse", filters={"name": wh, "company": self.company}, pluck="name", limit=1
        ):
            raise _forbidden("无权访问所选仓库。")
        doctypes = []
        for _, spec in allowed_sources:
            doctypes.extend((spec["doctype"], spec["child"]))
        if not self.in_scope("Warehouse", wh, *doctypes):
            raise _forbidden("无权访问所选仓库。")

    def _can_read_party(self, party_doctype, party_code, source_doctype):
        if not party_doctype or not party_code:
            return False
        key = (party_doctype, party_code, source_doctype)
        if key not in self.party_access:
            ok = (
                frappe.has_permission(party_doctype, "read")
                and self.in_scope(party_doctype, party_code, source_doctype, party_doctype)
                and bool(frappe.get_list(
                    party_doctype, filters={"name": party_code}, pluck="name", limit=1
                ))
            )
            self.party_access[key] = ok
        return self.party_access[key]

    def _resolve_party(self, doc, spec, fields):
        party_doctype = spec["party_doctype"]
        party_field = spec["party_field"]
        party_name_field = spec["party_name_field"]
        if not party_doctype or not party_field or party_field not in fields:
            return None, None
        code = doc.get(party_field)
        if not code:
            return None, None
        if not self._can_read_party(party_doctype, code, doc.doctype):
            return None, None
        name = doc.get(party_name_field) if party_name_field in fields else None
        return code, (name or code)

    def _item_stock_uom(self, item_code):
        if not item_code:
            return None
        if item_code not in self.item_uoms:
            uom = None
            if (frappe.has_permission("Item", "read")
                    and "stock_uom" in self.readable_fields("Item")
                    and self.in_scope("Item", item_code, "Item")):
                rows = frappe.get_list(
                    "Item", filters={"name": item_code}, fields=["stock_uom"], limit=1
                )
                if rows:
                    uom = rows[0].get("stock_uom") or None
            self.item_uoms[item_code] = uom
        return self.item_uoms[item_code]

    def _row_warehouses(self, doc, row, fields, line_fields):
        dt = doc.doctype
        if dt == "Stock Entry":
            s_wh = row.get("s_warehouse") or None
            t_wh = row.get("t_warehouse") or None
            all_whs = [w for w in (s_wh, t_wh) if w]
            return s_wh, t_wh, all_whs
        wh = row.get("warehouse") or (doc.get("set_warehouse") if "set_warehouse" in fields else None)
        all_whs = [wh] if wh else []
        # Include rejected_warehouse in permission scope check if rejected_qty is present.
        if dt in ("Purchase Receipt", "Purchase Invoice"):
            rej_qty = _number(row.get("rejected_qty")) if "rejected_qty" in line_fields else None
            rej_wh = (
                (row.get("rejected_warehouse") if "rejected_warehouse" in line_fields else None)
                or (doc.get("rejected_warehouse") if "rejected_warehouse" in fields else None)
            )
            if rej_qty and rej_wh:
                all_whs.append(rej_wh)
        is_return = bool(doc.get("is_return")) if "is_return" in fields else False
        if dt in ("Delivery Note", "Sales Invoice"):
            return (None, wh, all_whs) if is_return else (wh, None, all_whs)
        if dt in ("Purchase Receipt", "Purchase Invoice"):
            return (wh, None, all_whs) if is_return else (None, wh, all_whs)
        return None, wh, all_whs

    def _visible_lines(self, doc, spec, fields, line_fields):
        dt, child = spec["doctype"], spec["child"]
        wh_filter = self.query.get("warehouse")
        visible = []
        for row in (doc.get("items") or []):
            item_code = row.get("item_code") if "item_code" in line_fields else None
            if item_code and not self.in_scope("Item", item_code, dt, child):
                continue
            s_wh, t_wh, all_whs = self._row_warehouses(doc, row, fields, line_fields)
            if not all_whs:
                continue
            # Every warehouse touched by the line must be within user scope;
            # a cross-warehouse transfer touching an unauthorized warehouse is hidden.
            if not all(self.in_scope("Warehouse", w, dt, child) for w in all_whs):
                continue
            if wh_filter and wh_filter not in all_whs:
                continue
            visible.append((row, s_wh, t_wh, all_whs))
        return visible

    def _load_candidates(self, allowed_sources):
        q = self.query
        seen = set()
        candidates = []
        total_lines = 0
        for key, spec in allowed_sources:
            dt, child = spec["doctype"], spec["child"]
            fields = self.readable_fields(dt)
            line_fields = self.readable_fields(child, dt)
            filters = [
                [dt, "company", "=", self.company],
                [dt, "docstatus", "in", DOCSTATUSES[q["document_status"]]],
            ]
            if spec["update_stock_only"]:
                filters.append([dt, "update_stock", "=", 1])
            if "document_id" in q:
                filters.append([dt, "name", "=", q["document_id"]])
            if "document_ids" in q:
                filters.append([dt, "name", "in", q["document_ids"]])
            if q["time_type"] == "creation":
                if "from_date" in q:
                    filters.append([dt, "creation", ">=", q["from_date"].isoformat()])
                if "to_date" in q:
                    filters.append([dt, "creation", "<", (q["to_date"] + timedelta(days=1)).isoformat()])
            else:
                if "from_date" in q:
                    filters.append([dt, "posting_date", ">=", q["from_date"].isoformat()])
                if "to_date" in q:
                    filters.append([dt, "posting_date", "<=", q["to_date"].isoformat()])

            for doc in self.documents(dt, filters, MAX_DOCS_PER_TYPE):
                if self.download and not doc.has_permission("export"):
                    continue
                if spec["update_stock_only"] and not doc.get("update_stock"):
                    continue
                # Enforce native party User Permission scope on the document if set.
                p_dt, p_field = spec["party_doctype"], spec["party_field"]
                if p_dt and p_field and p_field in fields and doc.get(p_field):
                    if not self.in_scope(p_dt, doc.get(p_field), dt, child):
                        continue
                doc_key = (dt, doc.name)
                if doc_key in seen:
                    continue
                seen.add(doc_key)
                if len(candidates) >= MAX_TOTAL_DOCS:
                    raise _limit()
                items = doc.get("items") or []
                total_lines += len(items)
                if total_lines > MAX_LINES:
                    raise _limit()
                visible = self._visible_lines(doc, spec, fields, line_fields)
                if not visible:
                    continue
                party_code, party_label = self._resolve_party(doc, spec, fields)
                if "party" in q and q["party"] not in {party_code, party_label}:
                    continue
                candidates.append((key, spec, doc, fields, line_fields, visible, party_code, party_label))
        return candidates

    def _load_sle_evidence(self, candidates):
        """Read authorized Stock Ledger Entries for candidate vouchers when permitted."""
        required = {"voucher_type", "voucher_no", "warehouse", "actual_qty", "stock_value_difference", "is_cancelled"}
        if (not frappe.has_permission("Stock Ledger Entry", "read")
                or not self.in_scope("Company", self.company, "Stock Ledger Entry")
                or not required <= self.readable_fields("Stock Ledger Entry")):
            return None
        by_type = defaultdict(set)
        for _, spec, doc, *_ in candidates:
            if doc.docstatus in (1, 2):
                by_type[spec["doctype"]].add(doc.name)
        evidence = defaultdict(list)
        for dt, names in by_type.items():
            rows = frappe.get_list(
                "Stock Ledger Entry",
                filters=[
                    ["Stock Ledger Entry", "company", "=", self.company],
                    ["Stock Ledger Entry", "voucher_type", "=", dt],
                    ["Stock Ledger Entry", "voucher_no", "in", sorted(names)],
                ],
                fields=["voucher_type", "voucher_no", "warehouse", "actual_qty",
                        "stock_value_difference", "is_cancelled"],
                limit_page_length=MAX_LINES + 1,
            )
            if len(rows) > MAX_LINES:
                raise _limit()
            for row in rows:
                if self.in_scope("Warehouse", row.get("warehouse"), "Stock Ledger Entry"):
                    evidence[(dt, row["voucher_no"])].append(row)
        return evidence

    def _load_gl_evidence(self, candidates):
        """Read authorized GL Entries for candidate vouchers when permitted."""
        required = {"voucher_type", "voucher_no", "is_cancelled"}
        if (not frappe.has_permission("GL Entry", "read")
                or not self.in_scope("Company", self.company, "GL Entry")
                or not required <= self.readable_fields("GL Entry")):
            return None
        by_type = defaultdict(set)
        for _, spec, doc, *_ in candidates:
            if doc.docstatus in (1, 2):
                by_type[spec["doctype"]].add(doc.name)
        evidence = defaultdict(list)
        for dt, names in by_type.items():
            rows = frappe.get_list(
                "GL Entry",
                filters=[
                    ["GL Entry", "company", "=", self.company],
                    ["GL Entry", "voucher_type", "=", dt],
                    ["GL Entry", "voucher_no", "in", sorted(names)],
                ],
                fields=["voucher_type", "voucher_no", "is_cancelled"],
                limit_page_length=MAX_LINES + 1,
            )
            if len(rows) > MAX_LINES:
                raise _limit()
            for row in rows:
                evidence[(dt, row["voucher_no"])].append(row)
        return evidence

    def _classify_business_type(self, doc, fields, line_fields, visible, sle_rows):
        dt = doc.doctype
        is_return = bool(doc.get("is_return")) if "is_return" in fields else False
        is_value_adj = False
        if dt == "Purchase Receipt":
            code = "purchase_return" if is_return else "purchase_receipt"
        elif dt == "Delivery Note":
            code = "sales_return" if is_return else "sales_delivery"
        elif dt == "Purchase Invoice":
            code = "purchase_invoice_return" if is_return else "purchase_invoice_receipt"
        elif dt == "Sales Invoice":
            code = "sales_invoice_return" if is_return else "sales_invoice_delivery"
        elif dt == "Stock Entry":
            purpose = doc.get("purpose") if "purpose" in fields else None
            if purpose in STOCK_ENTRY_PURPOSES:
                code = STOCK_ENTRY_PURPOSES[purpose][0]
            else:
                return None, "未识别", is_return, False
        elif dt == "Stock Reconciliation":
            purpose = doc.get("purpose") if "purpose" in fields else None
            if purpose == "Opening Stock":
                code = "opening_stock"
            else:
                rows_only = [row for row, *_ in visible]
                qty_diffs = [_sr_qty_diff(row, line_fields) for row in rows_only]
                all_zero = bool(qty_diffs) and all(q == ZERO for q in qty_diffs)
                has_val_change = False
                if all_zero:
                    for row in rows_only:
                        if "amount_difference" in line_fields:
                            amt = _number(row.get("amount_difference"))
                            if amt is not None and amt != ZERO:
                                has_val_change = True
                                break
                        if {"valuation_rate", "current_valuation_rate"} <= line_fields:
                            v_new = _number(row.get("valuation_rate"))
                            v_cur = _number(row.get("current_valuation_rate"))
                            if v_new is not None and v_cur is not None and v_new != v_cur:
                                has_val_change = True
                                break
                    if not has_val_change and sle_rows:
                        has_val_change = any(
                            _number(s.get("stock_value_difference")) not in (None, ZERO)
                            for s in sle_rows
                        )
                if all_zero and has_val_change:
                    code = "value_adjustment"
                    is_value_adj = True
                else:
                    code = "stock_reconciliation"
        else:
            return None, "未识别", is_return, False
        return code, BUSINESS_TYPES[code], is_return, is_value_adj

    def _format_warehouses(self, doc, visible):
        source_set, target_set, pairs = set(), set(), set()
        for _, s_wh, t_wh, _ in visible:
            if s_wh and t_wh:
                pairs.add((s_wh, t_wh))
                source_set.add(s_wh)
                target_set.add(t_wh)
            elif s_wh:
                source_set.add(s_wh)
            elif t_wh:
                target_set.add(t_wh)
        if doc.doctype == "Stock Entry":
            if pairs and len(pairs) == len({(s, t) for _, s, t, _ in visible if s or t}):
                display = "、".join(f"{s} → {t}" for s, t in sorted(pairs))
            elif source_set and target_set:
                display = f"{'、'.join(sorted(source_set))} → {'、'.join(sorted(target_set))}"
            else:
                display = "、".join(sorted(source_set | target_set)) or None
        else:
            display = "、".join(sorted(source_set | target_set)) or None
        return display, sorted(source_set), sorted(target_set)

    def _compute_quantity(self, doc, line_fields, visible):
        dt = doc.doctype
        units = set()
        values = []
        basis = "stock_qty"

        if dt == "Stock Entry":
            if "transfer_qty" not in line_fields:
                return None, None, "transfer_qty_restricted"
            # Avoid netting bilateral transfers to zero or double-counting transfer legs:
            # - Transfer lines (both s_warehouse and t_warehouse) carry one-way transfer_qty.
            # - Pure receipt or pure issue entries sum their single-side transfer_qty.
            # - Mixed source-only + target-only entries (e.g. Repack/Manufacture) count output (target) side only.
            transfer_rows = [(r, s, t) for r, s, t, _ in visible if s and t]
            source_only = [(r, s, t) for r, s, t, _ in visible if s and not t]
            target_only = [(r, s, t) for r, s, t, _ in visible if t and not s]
            if transfer_rows and not source_only and not target_only:
                selected = [r for r, _, _ in transfer_rows]
                basis = "transfer_qty_one_way"
            elif target_only and not source_only and not transfer_rows:
                selected = [r for r, _, _ in target_only]
                basis = "transfer_qty_receipt"
            elif source_only and not target_only and not transfer_rows:
                selected = [r for r, _, _ in source_only]
                basis = "transfer_qty_issue"
            elif target_only and source_only and not transfer_rows:
                selected = [r for r, _, _ in target_only]
                basis = "transfer_qty_output_one_way"
            else:
                selected = [r for r, _, _ in (transfer_rows or target_only or source_only)]
                basis = "transfer_qty_one_way"
            for row in selected:
                uom = row.get("stock_uom") if "stock_uom" in line_fields else None
                units.add(uom or None)
                values.append(_number(row.get("transfer_qty")))
        elif dt == "Stock Reconciliation":
            basis = "quantity_difference"
            for row, *_ in visible:
                uom = (row.get("stock_uom") if "stock_uom" in line_fields else None)
                if not uom and "item_code" in line_fields:
                    uom = self._item_stock_uom(row.get("item_code"))
                units.add(uom or None)
                values.append(_sr_qty_diff(row, line_fields))
        else:
            if "stock_qty" not in line_fields:
                return None, None, "stock_qty_restricted"
            for row, *_ in visible:
                uom = row.get("stock_uom") if "stock_uom" in line_fields else None
                units.add(uom or None)
                values.append(_number(row.get("stock_qty")))

        if None in values or not values:
            return None, None, basis
        if all(v == ZERO for v in values):
            unit = next(iter(units)) if len(units) == 1 else None
            return ZERO, unit, basis
        if len(units) == 1 and None not in units:
            return _sum(values), units.pop(), basis
        return None, None, f"{basis}_mixed_uom"

    @staticmethod
    def _posting_statuses(doc, sle_map, gl_map, is_value_adj):
        key = (doc.doctype, doc.name)
        if doc.docstatus == 0:
            return "draft", "draft", None
        if sle_map is None:
            sle_status, sle_net = "unavailable", None
        else:
            sles = sle_map.get(key, [])
            active = [s for s in sles if not s.get("is_cancelled")]
            cancelled = [s for s in sles if s.get("is_cancelled")]
            if doc.docstatus == 2:
                sle_status = "cancelled" if (cancelled or sles) else "not_posted"
                sle_net = None
            elif active:
                all_zero_qty = all(_number(s.get("actual_qty")) == ZERO for s in active)
                has_val = any(_number(s.get("stock_value_difference")) not in (None, ZERO) for s in active)
                sle_status = "value_only_posted" if (is_value_adj and all_zero_qty and has_val) else "posted"
                sle_net = _sum([_number(s.get("actual_qty")) for s in active])
            else:
                sle_status = "not_posted"
                sle_net = None

        if gl_map is None:
            gl_status = "unavailable"
        else:
            gls = gl_map.get(key, [])
            active_gl = [g for g in gls if not g.get("is_cancelled")]
            cancelled_gl = [g for g in gls if g.get("is_cancelled")]
            if doc.docstatus == 2:
                gl_status = "cancelled" if (cancelled_gl or gls) else "not_posted"
            else:
                gl_status = "posted" if active_gl else "not_posted"
        return sle_status, gl_status, sle_net

    @staticmethod
    def _matches_reversal_filter(reversal_filter, is_return, is_cancelled, is_value_adj):
        if reversal_filter == "pending":
            return True
        if reversal_filter == "exclude_returns":
            return not is_return
        if reversal_filter == "only_returns":
            return is_return
        if reversal_filter == "exclude_cancelled":
            return not is_cancelled
        if reversal_filter == "only_cancelled":
            return is_cancelled
        if reversal_filter == "only_value_adjustment":
            return is_value_adj
        if reversal_filter == "exclude_value_adjustment":
            return not is_value_adj
        return True

    def read(self):
        self._check_company()
        allowed_sources, excluded_sources = self._target_sources()
        self._check_warehouse_filter(allowed_sources)
        candidates = self._load_candidates(allowed_sources)
        sle_map = self._load_sle_evidence(candidates)
        gl_map = self._load_gl_evidence(candidates)

        q = self.query
        records = []
        for _, spec, doc, fields, line_fields, visible, party_code, party_label in candidates:
            sle_rows = sle_map.get((doc.doctype, doc.name), []) if sle_map is not None else None
            biz_code, biz_label, is_return, is_value_adj = self._classify_business_type(
                doc, fields, line_fields, visible, sle_rows
            )
            if "business_type" in q and biz_code != q["business_type"]:
                continue
            is_cancelled = doc.docstatus == 2
            if not self._matches_reversal_filter(q["reversal_filter"], is_return, is_cancelled, is_value_adj):
                continue

            created_at = datetime.fromisoformat(str(doc.creation)) if doc.creation else None
            wh_display, src_whs, dst_whs = self._format_warehouses(doc, visible)
            quantity, unit, qty_basis = self._compute_quantity(doc, line_fields, visible)
            sle_status, gl_status, sle_net = self._posting_statuses(doc, sle_map, gl_map, is_value_adj)
            doc_status = DOCSTATUS_LABELS.get(doc.docstatus, "未知")

            categories = []
            if is_return:
                categories.append("return")
            if is_cancelled:
                categories.append("cancelled")
            if is_value_adj:
                categories.append("value_adjustment")
            reversal_category = "+".join(categories) if categories else "normal"

            row = {
                "row_number": 0,
                "document_id": doc.name,
                "created_at": created_at,
                "document_status": doc_status,
                "document_type": spec["label"],
                "business_type": biz_label,
                "warehouse": wh_display,
                "party": party_label,
                "quantity": quantity,
            }
            ev = {
                "doctype": doc.doctype,
                "document_id": doc.name,
                "docstatus": doc.docstatus,
                "native_status": doc.get("status") if "status" in fields else None,
                "workflow_state": doc.get("workflow_state") if "workflow_state" in fields else None,
                "posting_date": str(doc.posting_date) if "posting_date" in fields and doc.get("posting_date") else None,
                "posting_time": str(doc.posting_time) if "posting_time" in fields and doc.get("posting_time") else None,
                "business_type_code": biz_code,
                "stock_ledger_status": sle_status,
                "stock_ledger_net_qty": sle_net,
                "gl_posting_status": gl_status,
                "accounting_status": "待确认",
                "is_return": is_return,
                "is_cancelled": is_cancelled,
                "is_value_adjustment": is_value_adj,
                "has_zero_qty_value_change": bool(is_value_adj and quantity == ZERO),
                "reversal_category": reversal_category,
                "source_warehouses": src_whs,
                "target_warehouses": dst_whs,
                "party_code": party_code,
                "quantity_unit": unit,
                "quantity_basis": qty_basis,
            }
            records.append((created_at or datetime.min, doc.doctype, doc.name, row, ev))

        records.sort(key=lambda item: (item[0], item[1], item[2]))
        rows, units, evidence = [], [], []
        for index, (_, _, _, row, ev) in enumerate(records, 1):
            row["row_number"] = index
            rows.append(row)
            units.append({"quantity_unit": ev["quantity_unit"]})
            evidence.append(ev)

        zone = get_system_timezone()
        snapshot = {
            "period": f"{q.get('from_date', '不限')} 至 {q.get('to_date', '不限')}",
            "document_type": SOURCES[q["document_type"]]["label"] if "document_type" in q else "全部",
            "document_status": STATUSES[q["document_status"]],
            "business_type": BUSINESS_TYPES[q["business_type"]] if "business_type" in q else "全部",
            "reversal_filter": REVERSAL_FILTERS[q["reversal_filter"]],
        }
        time_label = "录单时间（源单 creation）" if q["time_type"] == "creation" else "过账日期（源单 posting_date）"
        notes = [
            f"录单时间取自源单原生 creation，站点时区：{zone}；当前时间筛选基准：{time_label}。",
            "单据状态按原生 docstatus 展示，与库存流水/总账过账证据分开判定，不从已提交推断财务核算成功。",
            "跨仓调拨保留来源与目标仓库，数量按单向移动（transfer_qty）计量，避免双边净成零或重复计数。",
            "仅保留启用库存更新（update_stock=1）的发票，排除未更新库存的普通发票；保留零数量价值调整。",
            "往来单位仅在具备对应客户/供应商授权时显示，内部调拨与盘点调整留空。",
            *PENDING.values(),
        ]
        extra_labels = {"company": "公司", "warehouse": "仓库", "document_id": "单号", "party": "往来单位"}
        extra_parts = [f"{label} {q[k]}" for k, label in extra_labels.items() if k in q]
        if "document_ids" in q:
            extra_parts.append(f"已勾选单据 {format_selected_label(q['document_ids'], '单')}")
        extra = "；".join(extra_parts)
        if extra:
            notes.append(extra)
        if excluded_sources:
            notes.append("权限未覆盖的源单类型已自动排除：" + "、".join(e["doctype"] for e in excluded_sources))
        return {
            "rows": rows,
            "units": units,
            "snapshot": snapshot,
            "notes": notes,
            "pending_fields": PENDING,
            "timezone": zone,
            "time_basis": q["time_type"],
            "authorized_doctypes": [spec["doctype"] for _, spec in allowed_sources],
            "excluded_doctypes": excluded_sources,
            "evidence": evidence,
        }


def stock_movement_export(args, download=False):
    data = StockMovementReport(parse_query(args), download).read()
    if not download:
        def json_value(value):
            if isinstance(value, (date, datetime)):
                return value.isoformat()
            return str(value) if isinstance(value, Decimal) else value

        data["rows"] = [{k: json_value(v) for k, v in row.items()} for row in data["rows"]]
        data["evidence"] = [{k: json_value(v) for k, v in ev.items()} for ev in data["evidence"]]
        return data

    content = render_xlsx(
        LAYOUT, data["rows"], snapshot=data["snapshot"], totals=None,
        notes="\n".join(data["notes"]), units=data["units"],
    )
    filename = quote("库存变动单据查询-v1.xlsx")
    return Response(content, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={
        "Content-Disposition": f"attachment; filename=stock-movement-documents-v1.xlsx; filename*=UTF-8''{filename}",
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
    })
