"""Current warehouse ledger and Excel export share a single column definition."""

import frappe
from frappe.desk.query_report import get_report_doc
from frappe.utils import today
from hardware_erp.inventory_control import inventory_grid


def columns(tiers, currency):
    def field(name, label, fieldtype="Data", width=125):
        entry = dict(fieldname=name, label=label, fieldtype=fieldtype, width=width)
        if fieldtype == "Currency":
            entry["options"] = currency
        return entry

    return [
        field("warehouse_name", "仓库"), field("impa_code", "IMPA码"),
        field("item_name", "商品名称", width=190), field("short_name", "简名"),
        field("english_name", "英文名称", width=190), field("specification", "规格"),
        field("model", "型号"), field("brand", "品牌"),
        field("qty", "数量", "Float"), field("uom", "单位", width=85),
        field("tax_inclusive_rate", "含税单价", "Currency"), field("amount", "金额", "Currency"),
        field("reserved_stock_qty", "锁仓数量", "Float"),
        field("unsettled_out_qty", "已出库未核算", "Float"),
        field("pending_so_qty", "销售待发货", "Float"),
        field("unsettled_in_qty", "已入库未核算", "Float"),
        field("pending_po_qty", "采购在途", "Float"),
        field("free_available_qty", "可用数量", "Float"),
        *(field(f"tier_{t['number']}", t["label"], "Currency") for t in tiers),
    ]


def execute(filters=None):
    filters = frappe._dict(filters or {})
    get_report_doc("Stock Balance")
    if filters.to_date and str(filters.to_date) != today():
        frappe.throw("锁仓及未核算数量仅支持实时查询，请选择今天。")
    data = inventory_grid(filters, report=True)
    for row in data["rows"]:
        for tier in data["price_tiers"]:
            row[f"tier_{tier['number']}"] = row["prices"][tier["name"]]
    return columns(data["price_tiers"], data["currency"]), data["rows"]


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def download_inventory(filters: str):
    from io import BytesIO
    from frappe.desk.utils import provide_binary_file
    from xlsxwriter import Workbook

    frappe.has_permission("Stock Ledger Entry", "export", throw=True)
    filters = frappe._dict(frappe.parse_json(filters) or {})
    if filters.to_date and str(filters.to_date) != today():
        frappe.throw("锁仓及未核算数量仅支持实时查询，请选择今天。")
    data = inventory_grid(filters, report=True)
    for row in data["rows"]:
        for tier in data["price_tiers"]:
            row[f"tier_{tier['number']}"] = row["prices"][tier["name"]]
    report_columns, result = columns(data["price_tiers"], data["currency"]), data["rows"]
    output = BytesIO()
    with Workbook(output, {"strings_to_formulas": False, "strings_to_urls": False}) as book:
        sheet = book.add_worksheet("商品库存")
        header = book.add_format({"bold": True, "align": "center", "border": 1, "bg_color": "#E8EFF7"})
        money = book.add_format({"num_format": "0.00"})
        for index, column in enumerate(report_columns):
            sheet.set_column(index, index, column["width"] / 7,
                             money if column["fieldtype"] == "Currency" else None)
            sheet.write(0, index, column["label"], header)
        for index, row in enumerate(result, 1):
            sheet.write_row(index, 0, [row.get(c["fieldname"]) for c in report_columns])
        sheet.freeze_panes(1, 3)
        sheet.autofilter(0, 0, len(result), len(report_columns) - 1)
    provide_binary_file(f"库存状况表-商品库存-{today()}", "xlsx", output.getvalue())
