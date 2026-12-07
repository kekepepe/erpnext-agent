"""HTTP acceptance using native synthetic stock movement documents in the dedicated site."""

from contextlib import contextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import partial
from io import BytesIO
import json
from urllib.parse import urlencode
from xml.etree import ElementTree
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from openpyxl import load_workbook

from erp_export_compat_purchase_gate import SUPPLIER, delete, native_snapshot
from erp_export_compat_sales_gate import (
    COMPANY, CUSTOMER, MAIN, OTHER, ERPNextAPI, find, request, require, submit, user,
)

ROUTE = "/api/business/v1/reports/stock-movement-documents"
report = partial(request, route=ROUTE)

BOLT = "XCOMPAT-B4-BOLT"
NUT = "XCOMPAT-B4-NUT"
VAL_ITEM = "XCOMPAT-B4-VAL"


def ensure_item(api, item_code, item_name, valuation_rate):
    if not api.get_doc("Item", item_code):
        api.insert("Item", {
            "item_code": item_code,
            "item_name": item_name,
            "item_group": "P0 Hand Tools",
            "stock_uom": "Piece",
            "is_stock_item": 1,
            "valuation_rate": valuation_rate,
            "standard_rate": valuation_rate * 2,
        })


def marked(api, doctype, field, marker):
    matches = find(api, doctype, [["company", "=", COMPANY], [field, "=", "XCOMPAT-B4-" + marker]])
    require(len(matches) < 2, f"unique synthetic marker {doctype}:{marker}")
    return matches[0] if matches else None


def ensure_pr(api, marker, payload_fn, docstatus=1):
    doc = marked(api, "Purchase Receipt", "remarks", marker)
    if doc is None:
        payload = payload_fn()
        payload["remarks"] = "XCOMPAT-B4-" + marker
        doc = api.insert("Purchase Receipt", payload)
    if doc["docstatus"] == 0 and docstatus > 0:
        doc = api.submit(doc)
    require(doc["docstatus"] == docstatus, f"PR {marker} docstatus")
    return doc


def ensure_dn(api, marker, payload_fn, docstatus=1):
    doc = marked(api, "Delivery Note", "custom_trade_summary", marker)
    if doc is None:
        payload = payload_fn()
        payload["custom_trade_summary"] = "XCOMPAT-B4-" + marker
        doc = api.insert("Delivery Note", payload)
    if doc["docstatus"] == 0 and docstatus > 0:
        doc = api.submit(doc)
    require(doc["docstatus"] == docstatus, f"DN {marker} docstatus")
    return doc


def ensure_se(api, marker, payload_fn, docstatus=1):
    doc = marked(api, "Stock Entry", "remarks", marker)
    if doc is None:
        payload = payload_fn()
        payload["remarks"] = "XCOMPAT-B4-" + marker
        doc = api.insert("Stock Entry", payload)
    if doc["docstatus"] == 0 and docstatus > 0:
        doc = api.submit(doc)
    if doc["docstatus"] == 1 and docstatus == 2:
        doc = api.cancel(doc)
    require(doc["docstatus"] == docstatus, f"SE {marker} docstatus")
    return doc


def ensure_invoice(api, doctype, marker, payload_fn):
    doc = marked(api, doctype, "remarks", marker)
    if doc is None:
        payload = payload_fn()
        payload["remarks"] = "XCOMPAT-B4-" + marker
        doc = submit(api, doctype, payload)
    elif doc["docstatus"] == 0:
        doc = api.submit(doc)
    require(doc["docstatus"] == 1, f"{doctype} {marker} docstatus")
    return doc


def ensure_value_reconciliation(api, adjustment_account, posting_day):
    candidates = find(api, "Stock Reconciliation", [
        ["company", "=", COMPANY], ["purpose", "=", "Stock Reconciliation"], ["docstatus", "=", 1],
    ])
    for doc in candidates:
        rows = doc.get("items") or []
        if len(rows) == 1 and rows[0]["item_code"] == VAL_ITEM and rows[0]["warehouse"] == MAIN:
            return doc
    return submit(api, "Stock Reconciliation", {
        "company": COMPANY,
        "purpose": "Stock Reconciliation",
        "posting_date": posting_day,
        "posting_time": "11:10:00",
        "set_posting_time": 1,
        "expense_account": adjustment_account,
        "items": [{
            "item_code": VAL_ITEM,
            "warehouse": MAIN,
            "qty": 10,
            "valuation_rate": 25,
        }],
    })


def fixtures(api, site_today, early_day):
    for price_list in ("Standard Buying", "Standard Selling"):
        if api.get_doc("Price List", price_list)["currency"] != "CNY":
            api.update("Price List", price_list, {"currency": "CNY"})
    ensure_item(api, BOLT, "Synthetic Hex Bolt B4", 10)
    ensure_item(api, NUT, "Synthetic Hex Nut B4", 5)
    ensure_item(api, VAL_ITEM, "Synthetic Valuation Item B4", 20)
    company_doc = api.get_doc("Company", COMPANY)
    adjustment_account = company_doc["stock_adjustment_account"]

    # 1. Multi-item Purchase Receipt with backdated posting_date (early_day) vs site_today creation.
    pr_multi = ensure_pr(api, "PR-MULTI", lambda: {
        "company": COMPANY, "supplier": SUPPLIER, "buying_price_list": "Standard Buying",
        "currency": "CNY", "conversion_rate": 1,
        "posting_date": early_day, "posting_time": "09:00:00", "set_posting_time": 1,
        "items": [
            {"item_code": BOLT, "qty": 20, "rate": 10, "warehouse": MAIN, "uom": "Piece", "conversion_factor": 1},
            {"item_code": NUT, "qty": 25, "rate": 5, "warehouse": MAIN, "uom": "Piece", "conversion_factor": 1},
        ],
    })

    # 2. Purchase Return against PR-MULTI (-4 BOLT).
    def make_pr_return():
        payload = api.call(
            "erpnext.stock.doctype.purchase_receipt.purchase_receipt.make_purchase_return",
            {"source_name": pr_multi["name"]},
        )
        bolt_row = next(row for row in payload["items"] if row["item_code"] == BOLT)
        bolt_row.update(qty=-4, stock_qty=-4, received_qty=-4)
        payload["items"] = [bolt_row]
        payload.update(posting_date=site_today, posting_time="10:00:00", set_posting_time=1)
        return payload

    pr_return = ensure_pr(api, "PR-RETURN", make_pr_return)

    # 3. Inter-warehouse Material Transfer (2 items: 5 BOLT + 3 NUT = 8 one-way, MAIN -> OTHER).
    se_transfer = ensure_se(api, "SE-TRANSFER", lambda: {
        "company": COMPANY, "stock_entry_type": "Material Transfer", "purpose": "Material Transfer",
        "posting_date": site_today, "posting_time": "10:15:00", "set_posting_time": 1,
        "from_warehouse": MAIN, "to_warehouse": OTHER,
        "items": [
            {"item_code": BOLT, "qty": 5, "s_warehouse": MAIN, "t_warehouse": OTHER},
            {"item_code": NUT, "qty": 3, "s_warehouse": MAIN, "t_warehouse": OTHER},
        ],
    })

    # 4. Material Receipt into OTHER (7 BOLT) — also tests unauthorized warehouse isolation.
    se_receipt = ensure_se(api, "SE-RECEIPT", lambda: {
        "company": COMPANY, "stock_entry_type": "Material Receipt", "purpose": "Material Receipt",
        "posting_date": site_today, "posting_time": "10:20:00", "set_posting_time": 1,
        "to_warehouse": OTHER,
        "items": [{"item_code": BOLT, "qty": 7, "basic_rate": 10, "t_warehouse": OTHER}],
    })

    # 5. Material Issue from MAIN (2 BOLT).
    se_issue = ensure_se(api, "SE-ISSUE", lambda: {
        "company": COMPANY, "stock_entry_type": "Material Issue", "purpose": "Material Issue",
        "posting_date": site_today, "posting_time": "10:25:00", "set_posting_time": 1,
        "from_warehouse": MAIN,
        "items": [{"item_code": BOLT, "qty": 2, "s_warehouse": MAIN}],
    })

    # 6. Draft and Cancelled Stock Entries to separate docstatus from return/value adjustment.
    se_draft = ensure_se(api, "SE-DRAFT", lambda: {
        "company": COMPANY, "stock_entry_type": "Material Issue", "purpose": "Material Issue",
        "posting_date": site_today, "posting_time": "10:30:00", "set_posting_time": 1,
        "from_warehouse": MAIN,
        "items": [{"item_code": BOLT, "qty": 1, "s_warehouse": MAIN}],
    }, docstatus=0)
    se_cancel = ensure_se(api, "SE-CANCEL", lambda: {
        "company": COMPANY, "stock_entry_type": "Material Receipt", "purpose": "Material Receipt",
        "posting_date": site_today, "posting_time": "10:35:00", "set_posting_time": 1,
        "to_warehouse": MAIN,
        "items": [{"item_code": NUT, "qty": 3, "basic_rate": 5, "t_warehouse": MAIN}],
    }, docstatus=2)

    # 7. Sales Delivery Note (3 BOLT) and Sales Return (-1 BOLT).
    dn_sale = ensure_dn(api, "DN-SALE", lambda: {
        "company": COMPANY, "customer": CUSTOMER, "selling_price_list": "Standard Selling",
        "currency": "CNY", "conversion_rate": 1, "set_warehouse": MAIN,
        "posting_date": site_today, "posting_time": "10:40:00", "set_posting_time": 1,
        "items": [{"item_code": BOLT, "qty": 3, "rate": 20, "warehouse": MAIN, "uom": "Piece", "conversion_factor": 1}],
    })

    def make_dn_return():
        payload = api.call(
            "erpnext.stock.doctype.delivery_note.delivery_note.make_sales_return",
            {"source_name": dn_sale["name"]},
        )
        payload["items"][0].update(qty=-1, stock_qty=-1)
        payload.update(posting_date=site_today, posting_time="10:45:00", set_posting_time=1)
        return payload

    dn_return = ensure_dn(api, "DN-RETURN", make_dn_return)

    # 8. Stock-updating invoices (included) vs non-stock invoices (excluded).
    si_stock = ensure_invoice(api, "Sales Invoice", "SI-STOCK", lambda: {
        "company": COMPANY, "customer": CUSTOMER, "selling_price_list": "Standard Selling",
        "currency": "CNY", "conversion_rate": 1, "update_stock": 1,
        "posting_date": site_today, "posting_time": "10:50:00", "set_posting_time": 1, "due_date": site_today,
        "items": [{"item_code": BOLT, "qty": 2, "rate": 20, "warehouse": MAIN, "uom": "Piece", "conversion_factor": 1}],
    })
    si_nostock = ensure_invoice(api, "Sales Invoice", "SI-NOSTOCK", lambda: {
        "company": COMPANY, "customer": CUSTOMER, "selling_price_list": "Standard Selling",
        "currency": "CNY", "conversion_rate": 1, "update_stock": 0,
        "posting_date": site_today, "posting_time": "10:55:00", "set_posting_time": 1, "due_date": site_today,
        "items": [{"item_code": BOLT, "qty": 2, "rate": 20, "warehouse": MAIN, "uom": "Piece", "conversion_factor": 1}],
    })
    pi_stock = ensure_invoice(api, "Purchase Invoice", "PI-STOCK", lambda: {
        "company": COMPANY, "supplier": SUPPLIER, "buying_price_list": "Standard Buying",
        "currency": "CNY", "conversion_rate": 1, "update_stock": 1,
        "posting_date": site_today, "posting_time": "11:00:00", "set_posting_time": 1, "due_date": site_today,
        "items": [{"item_code": NUT, "qty": 4, "rate": 5, "warehouse": MAIN, "uom": "Piece", "conversion_factor": 1}],
    })
    pi_nostock = ensure_invoice(api, "Purchase Invoice", "PI-NOSTOCK", lambda: {
        "company": COMPANY, "supplier": SUPPLIER, "buying_price_list": "Standard Buying",
        "currency": "CNY", "conversion_rate": 1, "update_stock": 0,
        "posting_date": site_today, "posting_time": "11:05:00", "set_posting_time": 1, "due_date": site_today,
        "items": [{"item_code": NUT, "qty": 4, "rate": 5, "warehouse": MAIN, "uom": "Piece", "conversion_factor": 1}],
    })

    # 9. Zero-quantity valuation adjustment: seed 10 VAL_ITEM @ 20 on early_day, then revalue to 25 on site_today.
    se_val_init = ensure_se(api, "SE-VAL-INIT", lambda: {
        "company": COMPANY, "stock_entry_type": "Material Receipt", "purpose": "Material Receipt",
        "posting_date": early_day, "posting_time": "09:30:00", "set_posting_time": 1,
        "to_warehouse": MAIN,
        "items": [{"item_code": VAL_ITEM, "qty": 10, "basic_rate": 20, "t_warehouse": MAIN}],
    })
    sr_value = ensure_value_reconciliation(api, adjustment_account, site_today)

    return {
        "pr_multi": pr_multi, "pr_return": pr_return,
        "se_transfer": se_transfer, "se_receipt": se_receipt, "se_issue": se_issue,
        "se_draft": se_draft, "se_cancel": se_cancel, "se_val_init": se_val_init,
        "dn_sale": dn_sale, "dn_return": dn_return,
        "si_stock": si_stock, "si_nostock": si_nostock,
        "pi_stock": pi_stock, "pi_nostock": pi_nostock,
        "sr_value": sr_value,
    }


def stock_snapshot(api):
    result = native_snapshot(api)
    for doctype, fields in (
        ("Stock Entry", ["name", "modified", "docstatus", "purpose"]),
        ("Stock Reconciliation", ["name", "modified", "docstatus", "purpose"]),
    ):
        rows = api.list_docs(doctype, fields, [["company", "=", COMPANY]], limit=1000)
        require(len(rows) < 1000, f"bounded snapshot for {doctype}")
        result[doctype] = sorted(rows, key=lambda row: row["name"])
    return result


def index_by_doc(data):
    out = {}
    for row, ev in zip(data["rows"], data["evidence"]):
        key = (ev["doctype"], row["document_id"])
        require(key not in out, f"duplicate document key {key}")
        out[key] = (row, ev)
    return out


@contextmanager
def load_download(api, query):
    raw = report(api, query, download=True)
    with ZipFile(BytesIO(raw)) as archive:
        require(archive.testzip() is None, "XLSX zip integrity")
        ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        root = ElementTree.fromstring(archive.read("xl/worksheets/sheet1.xml"))
        require(not root.findall(f".//{ns}f"), "no formulas in downloaded workbook")
        require(not root.findall(f".//{ns}hyperlink"), "no hyperlinks in downloaded workbook")
    book = load_workbook(BytesIO(raw))
    try:
        require(book.sheetnames == ["Sheet0"], "single v1 sheet")
        require(book.custom_doc_props["ERP Export Layout"].value == "stock_movement_documents:v1", "layout version")
        yield book["Sheet0"]
    finally:
        book.close()


def assert_native_stock_xlsx(api, name):
    path = "/api/method/frappe.core.doctype.data_import.data_import.download_template"
    query = urlencode({
        "doctype": "Stock Entry",
        "export_fields": json.dumps({"Stock Entry": ["name", "stock_entry_type"]}),
        "export_records": "by_filter",
        "export_filters": json.dumps({"name": name}),
        "file_type": "Excel",
    })
    with api.opener.open(api.base_url + path + "?" + query, timeout=30) as response:
        book = load_workbook(BytesIO(response.read()))
        try:
            require(any(name in cells for cells in book.active.values), "native Stock Entry Excel workbook")
        finally:
            book.close()


def acceptance(api, run):
    docs = {}
    probe = report(api, {"company": COMPANY, "document_id": "XCOMPAT-B4-PROBE-NONE"})
    site_tz = probe["timezone"]
    site_today_date = datetime.now(ZoneInfo(site_tz)).date()
    site_today = site_today_date.isoformat()
    early_day = (site_today_date - timedelta(days=2)).isoformat()

    def prepare():
        docs.update(fixtures(api, site_today, early_day))
        return {"vouchers": len(docs), "non_stock_invoices_excluded_fixtures": 2, "timezone": site_tz}

    run("native-synthetic-stock-fixtures", prepare)
    pr_posting_day = docs["pr_multi"]["posting_date"]
    pr_creation_day = docs["pr_multi"]["creation"][:10]
    stock_reader, reader_name = user(api, "stock-read", ["Stock User"])
    no_access, _ = user(api, "stock-denied", ["Support Team"])
    before = stock_snapshot(api)

    def semantics_and_dedup():
        data = report(api, {"company": COMPANY})
        require(data["timezone"] == site_tz, "site timezone recorded")
        by_doc = index_by_doc(data)

        # Multi-item Purchase Receipt: 1 row, sum 20+25=45, creation != backdated posting_date.
        pr_row, pr_ev = by_doc[("Purchase Receipt", docs["pr_multi"]["name"])]
        require(Decimal(pr_row["quantity"]) == 45, "multi-item PR deduplicated sum")
        require(pr_row["document_type"] == "采购入库单" and pr_row["business_type"] == "采购入库", "PR type mapping")
        require(pr_row["document_status"] == "已提交" and pr_row["document_status"] != "财务核算成功", "status separation")
        require(pr_row["warehouse"] == MAIN and pr_row["party"] == SUPPLIER, "PR warehouse and party")
        require(datetime.fromisoformat(pr_row["created_at"]) == datetime.fromisoformat(docs["pr_multi"]["creation"]),
                "creation matches native creation")
        require(pr_ev["posting_date"] == pr_posting_day and pr_row["created_at"][:10] != pr_ev["posting_date"],
                "recording time separated from backdated posting date")
        require(pr_ev["stock_ledger_status"] == "posted" and pr_ev["gl_posting_status"] == "posted"
                and pr_ev["accounting_status"] == "待确认", "posting evidence separate from accounting confirmation")

        # Purchase Return (-4 BOLT)
        pr_ret_row, pr_ret_ev = by_doc[("Purchase Receipt", docs["pr_return"]["name"])]
        require(pr_ret_row["business_type"] == "采购退货" and Decimal(pr_ret_row["quantity"]) == -4
                and pr_ret_ev["is_return"] and pr_ret_ev["reversal_category"] == "return", "purchase return")

        # Sales Delivery (3 BOLT) and Sales Return (-1 BOLT)
        dn_row, _ = by_doc[("Delivery Note", docs["dn_sale"]["name"])]
        require(dn_row["document_type"] == "销售出库单" and dn_row["business_type"] == "销售出库"
                and Decimal(dn_row["quantity"]) == 3 and dn_row["party"] == CUSTOMER, "sales delivery")
        dn_ret_row, dn_ret_ev = by_doc[("Delivery Note", docs["dn_return"]["name"])]
        require(dn_ret_row["business_type"] == "销售退货" and Decimal(dn_ret_row["quantity"]) == -1
                and dn_ret_ev["is_return"], "sales return")

        # Inter-warehouse Transfer: 5+3=8 one-way (not 0, not 16), MAIN -> OTHER, party blank.
        tr_row, tr_ev = by_doc[("Stock Entry", docs["se_transfer"]["name"])]
        require(tr_row["document_type"] == "库存移动单" and tr_row["business_type"] == "跨仓调拨", "transfer mapping")
        require(tr_row["warehouse"] == f"{MAIN} → {OTHER}", "transfer preserves source and target warehouses")
        require(tr_ev["source_warehouses"] == [MAIN] and tr_ev["target_warehouses"] == [OTHER], "transfer direction evidence")
        require(Decimal(tr_row["quantity"]) == 8, "one-way transfer quantity avoids zero netting and double count")
        require(tr_row["party"] is None, "internal transfer party stays blank")

        # Material Receipt (移入) & Material Issue (移出)
        rc_row, _ = by_doc[("Stock Entry", docs["se_receipt"]["name"])]
        require(rc_row["business_type"] == "物料移入" and rc_row["warehouse"] == OTHER
                and Decimal(rc_row["quantity"]) == 7 and rc_row["party"] is None, "material receipt")
        is_row, _ = by_doc[("Stock Entry", docs["se_issue"]["name"])]
        require(is_row["business_type"] == "物料移出" and is_row["warehouse"] == MAIN
                and Decimal(is_row["quantity"]) == 2 and is_row["party"] is None, "material issue")

        # Draft & Cancelled Stock Entries
        dr_row, dr_ev = by_doc[("Stock Entry", docs["se_draft"]["name"])]
        require(dr_row["document_status"] == "草稿" and dr_ev["stock_ledger_status"] == "draft"
                and dr_ev["gl_posting_status"] == "draft", "draft docstatus and posting evidence")
        ca_row, ca_ev = by_doc[("Stock Entry", docs["se_cancel"]["name"])]
        require(ca_row["document_status"] == "已撤销" and ca_ev["is_cancelled"]
                and ca_ev["reversal_category"] == "cancelled"
                and ca_ev["stock_ledger_status"] == "cancelled", "cancelled docstatus separate from return")

        # Stock-updating invoices included; ordinary non-stock invoices strictly excluded!
        si_row, _ = by_doc[("Sales Invoice", docs["si_stock"]["name"])]
        require(si_row["document_type"] == "销售发票（更新库存）" and si_row["business_type"] == "销售发票出库"
                and Decimal(si_row["quantity"]) == 2 and si_row["party"] == CUSTOMER, "stock-updating SI")
        pi_row, _ = by_doc[("Purchase Invoice", docs["pi_stock"]["name"])]
        require(pi_row["document_type"] == "采购发票（更新库存）" and pi_row["business_type"] == "采购发票入库"
                and Decimal(pi_row["quantity"]) == 4 and pi_row["party"] == SUPPLIER, "stock-updating PI")
        require(("Sales Invoice", docs["si_nostock"]["name"]) not in by_doc, "non-stock SI excluded")
        require(("Purchase Invoice", docs["pi_nostock"]["name"]) not in by_doc, "non-stock PI excluded")
        require(not report(api, {"company": COMPANY, "document_id": docs["si_nostock"]["name"]})["rows"],
                "direct query for non-stock SI returns empty")
        require(not report(api, {"company": COMPANY, "document_id": docs["pi_nostock"]["name"]})["rows"],
                "direct query for non-stock PI returns empty")

        # Zero-quantity value adjustment preserved!
        val_row, val_ev = by_doc[("Stock Reconciliation", docs["sr_value"]["name"])]
        require(val_row["document_type"] == "库存盘点调整单" and val_row["business_type"] == "价值调整", "value adjustment type")
        require(Decimal(val_row["quantity"]) == 0 and val_row["warehouse"] == MAIN and val_row["party"] is None,
                "zero quantity value adjustment preserved")
        require(val_ev["has_zero_qty_value_change"] and val_ev["is_value_adjustment"]
                and val_ev["stock_ledger_status"] == "value_only_posted"
                and val_ev["reversal_category"] == "value_adjustment", "value-only SLE evidence")

        return {"checks": [
            "multi-item deduplication", "creation vs backdated posting_date", "status vs posting separation",
            "purchase receipt and return", "sales delivery and return", "inter-warehouse one-way transfer",
            "material receipt and issue", "draft and cancelled separation",
            "stock-updating invoices included", "non-stock invoices excluded", "zero-qty value adjustment",
        ]}

    def server_filters_and_reversal():
        # Default reversal_filter=pending leaves returns, cancellations, and value adjustments in scope!
        default_data = report(api, {"company": COMPANY})
        default_keys = set(index_by_doc(default_data))
        require(default_data["snapshot"]["reversal_filter"] == "待确认", "default reversal snapshot pending")
        require(("Purchase Receipt", docs["pr_return"]["name"]) in default_keys
                and ("Stock Entry", docs["se_cancel"]["name"]) in default_keys
                and ("Stock Reconciliation", docs["sr_value"]["name"]) in default_keys,
                "pending reversal filter never alters default scope")

        # Separate native evidence filters: returns vs cancelled vs value_adjustment
        only_ret = index_by_doc(report(api, {"company": COMPANY, "reversal_filter": "only_returns"}))
        require(("Purchase Receipt", docs["pr_return"]["name"]) in only_ret
                and ("Delivery Note", docs["dn_return"]["name"]) in only_ret
                and ("Stock Entry", docs["se_cancel"]["name"]) not in only_ret
                and ("Stock Reconciliation", docs["sr_value"]["name"]) not in only_ret,
                "only_returns isolates returns without conflating cancellations or value adjustments")

        only_can = index_by_doc(report(api, {"company": COMPANY, "reversal_filter": "only_cancelled"}))
        require(("Stock Entry", docs["se_cancel"]["name"]) in only_can
                and ("Purchase Receipt", docs["pr_return"]["name"]) not in only_can
                and ("Stock Reconciliation", docs["sr_value"]["name"]) not in only_can,
                "only_cancelled isolates cancellations separately")

        only_val = index_by_doc(report(api, {"company": COMPANY, "reversal_filter": "only_value_adjustment"}))
        require(("Stock Reconciliation", docs["sr_value"]["name"]) in only_val
                and all(ev["is_value_adjustment"] for _, ev in only_val.values()),
                "only_value_adjustment isolates value adjustments separately")

        ex_ret = index_by_doc(report(api, {"company": COMPANY, "reversal_filter": "exclude_returns"}))
        require(("Purchase Receipt", docs["pr_return"]["name"]) not in ex_ret
                and ("Delivery Note", docs["dn_return"]["name"]) not in ex_ret
                and ("Stock Entry", docs["se_cancel"]["name"]) in ex_ret
                and ("Stock Reconciliation", docs["sr_value"]["name"]) in ex_ret,
                "exclude_returns leaves cancellations and value adjustments intact")
        ex_can = index_by_doc(report(api, {"company": COMPANY, "reversal_filter": "exclude_cancelled"}))
        require(("Stock Entry", docs["se_cancel"]["name"]) not in ex_can
                and ("Purchase Receipt", docs["pr_return"]["name"]) in ex_can,
                "exclude_cancelled leaves returns intact")
        ex_val = index_by_doc(report(api, {"company": COMPANY, "reversal_filter": "exclude_value_adjustment"}))
        require(("Stock Reconciliation", docs["sr_value"]["name"]) not in ex_val
                and ("Purchase Receipt", docs["pr_multi"]["name"]) in ex_val,
                "exclude_value_adjustment leaves normal stock receipts intact")

        # Time range filter on creation vs posting_date
        by_creation = index_by_doc(report(api, {
            "company": COMPANY, "document_id": docs["pr_multi"]["name"],
            "from_date": pr_creation_day, "to_date": pr_creation_day,
        }))
        require(("Purchase Receipt", docs["pr_multi"]["name"]) in by_creation, "creation date filter matches")
        by_early_creation = report(api, {
            "company": COMPANY, "document_id": docs["pr_multi"]["name"],
            "from_date": pr_posting_day, "to_date": pr_posting_day,
        })
        require(not by_early_creation["rows"], "creation filter does not confuse backdated posting_date")
        by_posting = index_by_doc(report(api, {
            "company": COMPANY, "document_id": docs["pr_multi"]["name"],
            "time_type": "posting_date", "from_date": pr_posting_day, "to_date": pr_posting_day,
        }))
        require(("Purchase Receipt", docs["pr_multi"]["name"]) in by_posting, "posting_date filter works separately")

        # Document type, document status, business type, warehouse, invalid filters
        se_only = report(api, {"company": COMPANY, "document_type": "stock_entry",
                               "document_status": "submitted", "business_type": "material_transfer"})
        se_keys = set(index_by_doc(se_only))
        require(("Stock Entry", docs["se_transfer"]["name"]) in se_keys
                and all(r["document_type"] == "库存移动单" and r["business_type"] == "跨仓调拨"
                        and r["document_status"] == "已提交" for r in se_only["rows"]),
                "combined server filters")
        wh_other = index_by_doc(report(api, {"company": COMPANY, "warehouse": OTHER}))
        require(("Stock Entry", docs["se_transfer"]["name"]) in wh_other
                and ("Stock Entry", docs["se_receipt"]["name"]) in wh_other
                and ("Stock Entry", docs["se_issue"]["name"]) not in wh_other,
                "warehouse filter includes transfer touching target warehouse and excludes unrelated MAIN issue")
        report(api, {"company": COMPANY, "reversal_filter": "formal_red_ink"}, status=400)
        report(api, {"company": COMPANY, "document_type": "invalid"}, status=400)
        report(api, {"company": COMPANY, "from_date": pr_creation_day, "to_date": pr_posting_day}, status=400)
        return {"checks": [
            "default pending reversal unchanged", "returns/cancelled/value_adjustment separate",
            "creation vs posting_date filters", "document_type/status/business_type/warehouse filters",
            "invalid filter rejections",
        ]}

    def v1_workbook_readback():
        # Download a focused set with value adjustment + transfer + multi-item PR.
        all_query = {"company": COMPANY, "document_status": "submitted",
                     "from_date": pr_posting_day, "to_date": pr_creation_day}
        all_json = report(api, all_query)
        with load_download(api, all_query) as sheet:
            row_count = len(all_json["rows"])
            require(row_count >= 9, f"expected submitted stock documents ({row_count})")
            require(sheet.calculate_dimension() == f"A1:J{6 + row_count}", "physical A1:J{6+N} without total row")
            merges = {str(item) for item in sheet.merged_cells.ranges}
            require({"A1:J1", "B2:D2", "F2:G2", "B3:D3", "F3:G3", "A5:A6", "B5:I5"} == merges, "v1 stock merges")
            require(sheet["A1"].value == "库存变动单据查询", "title")
            require(sheet["B2"].value == f"{pr_posting_day} 至 {pr_creation_day}" and sheet["F2"].value == "全部"
                    and sheet["I2"].value == "已提交" and sheet["B3"].value == "全部"
                    and sheet["F3"].value == "待确认", "row 2-3 filter snapshot")
            require(sheet["A4"].comment and "红冲" in sheet["A4"].comment.text
                    and all_json["timezone"] in sheet["A4"].comment.text, "row 4 notes and timezone")
            require(sheet["A5"].value == "行号" and sheet["B5"].value == "主表信息", "group headers")
            require([sheet.cell(6, c).value for c in range(2, 10)] ==
                    ["单据编号", "录单时间", "单据状态", "单据类型", "业务类型", "仓库", "往来单位", "数量"],
                    "leaf headers A-I")
            # No total row & J column completely blank
            require(sheet.cell(6 + row_count, 1).value == row_count, "last row is data row, no total row")
            require(all(sheet.cell(r, 10).value is None for r in range(2, 7 + row_count)), "J column blank")
            # Check specific rows in XLSX!
            excel_by_id = {}
            for r in range(7, 7 + row_count):
                doc_id = sheet.cell(r, 2).value
                excel_by_id[doc_id] = [sheet.cell(r, c) for c in range(1, 10)]
            # Value adjustment zero quantity
            val_cells = excel_by_id[docs["sr_value"]["name"]]
            require(val_cells[4].value == "库存盘点调整单" and val_cells[5].value == "价值调整"
                    and val_cells[7].value is None and val_cells[8].value == 0 and val_cells[8].data_type == "n",
                    "XLSX zero-qty value adjustment numeric 0")
            # Transfer one-way quantity & source -> target warehouse & blank party
            tr_cells = excel_by_id[docs["se_transfer"]["name"]]
            require(tr_cells[5].value == "跨仓调拨" and tr_cells[6].value == f"{MAIN} → {OTHER}"
                    and tr_cells[7].value is None and tr_cells[8].value == 8,
                    "XLSX inter-warehouse transfer")
            # Multi-item PR creation datetime cell
            pr_cells = excel_by_id[docs["pr_multi"]["name"]]
            require(pr_cells[2].data_type == "d" and pr_cells[2].number_format == "yyyy-mm-dd hh:mm:ss"
                    and pr_cells[2].value.replace(microsecond=0) ==
                    datetime.fromisoformat(docs["pr_multi"]["creation"]).replace(microsecond=0)
                    and pr_cells[8].value == 45 and pr_cells[7].value == SUPPLIER,
                    "XLSX creation datetime, multi-item sum and supplier")
            # Non-stock invoices absent from XLSX
            require(docs["si_nostock"]["name"] not in excel_by_id and docs["pi_nostock"]["name"] not in excel_by_id,
                    "non-stock invoices absent from XLSX")

        # Filtered download verifies non-default filter snapshot labels in rows 2-3.
        filtered_query = {
            "company": COMPANY, "document_type": "stock_entry", "document_status": "submitted",
            "business_type": "material_transfer", "reversal_filter": "exclude_returns",
        }
        with load_download(api, filtered_query) as sheet:
            require(sheet["F2"].value == "库存移动单" and sheet["I2"].value == "已提交"
                    and sheet["B3"].value == "跨仓调拨"
                    and sheet["F3"].value == "仅排除原生退货（非正式红冲口径）",
                    "explicit filtered snapshot cells in rows 2-3")
            require(sheet.max_row >= 7 and sheet["F7"].value == "跨仓调拨" and sheet["H7"].value is None,
                    "filtered transfer workbook body")
        return {"checks": [
            "single Sheet0", "A1:J{6+N} no total row", "J blank column", "row 2-3 filter snapshot",
            "filtered snapshot labels", "row 4 timezone and pending notes", "numeric zero value adjustment",
            "transfer direction and one-way qty", "native creation datetime serial", "formula safety",
        ]}

    def restrict_field(doctype, field):
        name = f"{doctype}-{field}-permlevel"
        require(api.get_doc("Property Setter", name) is None, f"clean Property Setter {name}")
        return api.insert("Property Setter", {
            "doctype_or_field": "DocField", "doc_type": doctype, "field_name": field,
            "property": "permlevel", "property_type": "Int", "value": "2",
        })["name"]

    def permissions_and_revocation():
        base_query = {"company": COMPANY}
        # Guest 401, unauthorized role 403, company boundary 403
        report(ERPNextAPI(api.base_url), base_query, status=401)
        report(no_access, base_query, status=403)
        report(stock_reader, {"company": "XCOMPAT inaccessible company"}, status=403)

        # Stock User: read on PR/DN/SE only; NO read on SR/SI/PI; NO export; NO GL Entry read!
        read_data = report(stock_reader, base_query)
        read_docs = index_by_doc(read_data)
        require(("Stock Entry", docs["se_transfer"]["name"]) in read_docs, "Stock User reads Stock Entry")
        require(("Purchase Receipt", docs["pr_multi"]["name"]) in read_docs, "Stock User reads Purchase Receipt")
        require(("Stock Reconciliation", docs["sr_value"]["name"]) not in read_docs
                and ("Sales Invoice", docs["si_stock"]["name"]) not in read_docs
                and ("Purchase Invoice", docs["pi_stock"]["name"]) not in read_docs,
                "Stock User cannot see unauthorized Stock Reconciliation or Invoices")
        _, pr_ev = read_docs[("Purchase Receipt", docs["pr_multi"]["name"])]
        require(pr_ev["stock_ledger_status"] == "posted" and pr_ev["gl_posting_status"] == "unavailable",
                "Stock User sees SLE posted but GL unavailable without GL permission")
        # Explicit request for unauthorized DocType -> 403
        report(stock_reader, {"company": COMPANY, "document_type": "stock_reconciliation"}, status=403)
        report(stock_reader, {"company": COMPANY, "document_type": "sales_invoice"}, status=403)
        # Export denied without export permission -> 403
        report(stock_reader, base_query, download=True, status=403)
        report(stock_reader, {"company": COMPANY, "document_type": "stock_entry"}, download=True, status=403)

        # Live grant export on Stock Entry only
        require(not api.list_docs("Custom DocPerm", ["name"], [["parent", "=", "Stock Entry"]]),
                "clean Stock Entry Custom DocPerm")
        try:
            api.call("frappe.core.page.permission_manager.permission_manager.update", {
                "doctype": "Stock Entry", "role": "Stock User", "permlevel": 0, "ptype": "export", "value": 1,
            })
            # Download succeeds and ONLY exports Stock Entry (not PR/DN which lack export!)
            with load_download(stock_reader, base_query) as sheet:
                exported_types = {sheet.cell(r, 5).value for r in range(7, sheet.max_row + 1)}
                require(exported_types == {"库存移动单"}, f"only export-authorized Stock Entry exported: {exported_types}")
            # Explicit download for non-exportable DocType -> 403
            report(stock_reader, {"company": COMPANY, "document_type": "purchase_receipt"}, download=True, status=403)
            # Native ERPNext Excel export still works
            assert_native_stock_xlsx(stock_reader, docs["se_transfer"]["name"])

            # Live Warehouse User Permission (MAIN only)
            wh_grant = api.insert("User Permission", {
                "user": reader_name, "allow": "Warehouse", "for_value": MAIN, "apply_to_all_doctypes": 1,
            })
            try:
                report(stock_reader, {"company": COMPANY, "warehouse": OTHER}, status=403)
                report(stock_reader, {"company": COMPANY, "warehouse": OTHER}, download=True, status=403)
                scoped = index_by_doc(report(stock_reader, {"company": COMPANY, "document_type": "stock_entry"}))
                require(("Stock Entry", docs["se_issue"]["name"]) in scoped, "MAIN issue visible")
                require(("Stock Entry", docs["se_receipt"]["name"]) not in scoped, "OTHER receipt hidden")
                require(("Stock Entry", docs["se_transfer"]["name"]) not in scoped,
                        "cross-warehouse transfer touching unauthorized OTHER is hidden")
                with load_download(stock_reader, {"company": COMPANY, "document_type": "stock_entry"}) as sheet:
                    ids = {sheet.cell(r, 2).value for r in range(7, sheet.max_row + 1)}
                    require(docs["se_issue"]["name"] in ids
                            and docs["se_receipt"]["name"] not in ids
                            and docs["se_transfer"]["name"] not in ids,
                            "downloaded XLSX respects live warehouse User Permission")
            finally:
                delete(api, "User Permission", wh_grant["name"])

            # Live Field Permission revocation: transfer_qty on Stock Entry Detail & supplier on PR
            ps_names = []
            try:
                ps_names.append(restrict_field("Stock Entry Detail", "transfer_qty"))
                ps_names.append(restrict_field("Purchase Receipt", "supplier"))
                ps_names.append(restrict_field("Purchase Receipt", "supplier_name"))
                se_restricted = index_by_doc(report(stock_reader, {
                    "company": COMPANY, "document_type": "stock_entry", "document_id": docs["se_issue"]["name"],
                }))
                require(se_restricted[("Stock Entry", docs["se_issue"]["name"])][0]["quantity"] is None,
                        "revoked transfer_qty leaves quantity blank in JSON")
                with load_download(stock_reader, {
                    "company": COMPANY, "document_type": "stock_entry", "document_id": docs["se_issue"]["name"],
                }) as sheet:
                    require(sheet["I7"].value is None, "revoked transfer_qty blank in XLSX")
                pr_restricted = index_by_doc(report(stock_reader, {
                    "company": COMPANY, "document_type": "purchase_receipt", "document_id": docs["pr_multi"]["name"],
                }))
                require(pr_restricted[("Purchase Receipt", docs["pr_multi"]["name"])][0]["party"] is None,
                        "revoked supplier fields leave party blank")
            finally:
                for ps in reversed(ps_names):
                    delete(api, "Property Setter", ps)
        finally:
            api.call("frappe.core.page.permission_manager.permission_manager.reset", {"doctype": "Stock Entry"})

        # Live export revocation takes effect immediately
        report(stock_reader, base_query, download=True, status=403)
        report(stock_reader, {"company": COMPANY, "document_type": "stock_entry"}, download=True, status=403)
        return {"checks": [
            "guest 401", "unauthorized role 403", "company boundary 403",
            "partial DocType read scope", "GL unavailable separation", "read without export 403",
            "live export grant scoped per DocType", "native Stock Entry Excel",
            "live warehouse restriction on JSON and XLSX", "cross-warehouse transfer protection",
            "live quantity and party field permlevel revocation", "live export revocation",
        ]}

    def unchanged():
        after = stock_snapshot(api)
        require(before == after, "stock movement report and download left business state unchanged")
        return {"native_doctypes_compared": sorted(after), "differences": 0}

    run("stock-native-semantics-and-dedup", semantics_and_dedup)
    run("stock-server-filters-and-reversal", server_filters_and_reversal)
    run("stock-v1-workbook-readback", v1_workbook_readback)
    run("stock-native-permissions-and-revocation", permissions_and_revocation)
    run("stock-native-business-state-unchanged", unchanged)
