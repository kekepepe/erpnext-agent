"""HTTP acceptance using native synthetic purchase transactions in the dedicated site."""

from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal
from functools import partial
from io import BytesIO
import json
from urllib.parse import urlencode
from urllib.request import Request

from openpyxl import load_workbook
from PIL import Image

from erp_export_compat_sales_gate import (
    COMPANY, MAIN, OTHER, TODAY, ERPNextAPI, find, fingerprint, request, require, submit, user,
)

ORDER, RECEIPT = "Purchase Order", "Purchase Receipt"
SUPPLIER = "P0 General Hardware Supply"
ALT = "P0 Alternate Tool Supply"
SCREW, HAMMER = "P0-CO-SCREW", "P0-HT-HAMMER"
EARLY = (date.fromisoformat(TODAY) - timedelta(days=1)).isoformat()
ROUTE = "/api/business/v1/reports/purchase-item-summary"
report = partial(request, route=ROUTE)
MEASURES = ("ordered_qty", "ordered_amount", "received_qty", "received_amount",
            "difference_qty", "difference_amount")


def marked(api, doctype, field, marker):
    matches = find(api, doctype, [["company", "=", COMPANY], [field, "=", "XCOMPAT-P3-" + marker]])
    require(len(matches) < 2, "unique synthetic marker")
    return matches[0] if matches else None


def buy(item, qty, rate, uom="Piece", factor=1, warehouse=MAIN):
    return {"item_code": item, "qty": qty, "rate": rate, "warehouse": warehouse,
            "uom": uom, "conversion_factor": factor, "schedule_date": TODAY}


def order(api, marker, lines, docstatus=1, currency="CNY", supplier=SUPPLIER):
    doc = marked(api, ORDER, "custom_trade_summary", marker)
    if doc is None:
        doc = api.insert(ORDER, {
            "company": COMPANY, "supplier": supplier, "transaction_date": EARLY,
            "schedule_date": TODAY, "custom_trade_summary": "XCOMPAT-P3-" + marker,
            "currency": currency, "conversion_rate": 7 if currency == "USD" else 1,
            "buying_price_list": "Standard Buying", "plc_conversion_rate": 1, "items": lines,
        })
    if doc["docstatus"] == 0 and docstatus > 0:
        doc = api.submit(doc)
    if doc["docstatus"] == 1 and docstatus == 2:
        doc = api.cancel(doc)
    require(doc["docstatus"] == docstatus, "synthetic PO docstatus")
    return doc


def mapped_item(api, order_doc, index, qty, rate):
    source = order_doc["items"][index]
    payload = api.call("erpnext.buying.doctype.purchase_order.purchase_order.make_purchase_receipt",
                       {"source_name": order_doc["name"], "args": {"filtered_children": [source["name"]]}})
    require(len(payload["items"]) == 1, "one native PO line mapping")
    row = payload["items"][0]
    row.update(qty=qty, stock_qty=qty * row["conversion_factor"], received_qty=qty, rate=rate)
    return row


def receipt(api, marker, prepare, posting_date=TODAY, cancelled=False):
    doc = marked(api, RECEIPT, "remarks", marker)
    if doc is None:
        payload = prepare()
        payload.update(posting_date=posting_date, posting_time="12:00:00", set_posting_time=1,
                       remarks="XCOMPAT-P3-" + marker)
        doc = submit(api, RECEIPT, payload)
    elif doc["docstatus"] == 0:
        doc = api.submit(doc)
    if cancelled and doc["docstatus"] == 1:
        doc = api.cancel(doc)
    require(doc["docstatus"] == (2 if cancelled else 1), "synthetic PR docstatus")
    return doc


def purchase_receipt(*items):
    return {"company": COMPANY, "supplier": SUPPLIER, "buying_price_list": "Standard Buying",
            "currency": "CNY", "conversion_rate": 1, "items": list(items)}


def fixtures(api):
    if api.get_doc("Price List", "Standard Buying")["currency"] != "CNY":
        api.update("Price List", "Standard Buying", {"currency": "CNY"})
    a = order(api, "A", [buy(SCREW, 2, 25, "Box", 50), buy(SCREW, 10, 1), buy(HAMMER, 3, 20)])
    b = order(api, "B", [buy(SCREW, 20, 2)])
    foreign = order(api, "USD", [buy(SCREW, 2, 3)], docstatus=0, currency="USD")
    cancelled = order(api, "CANCELLED", [buy(HAMMER, 8, 20)], docstatus=2)
    cross = order(api, "CROSS", [buy(SCREW, 4, 2), buy(HAMMER, 9, 20, warehouse=OTHER)], supplier=ALT)
    settings = "Buying Settings"
    same_rate = api.get_doc(settings, settings)["maintain_same_rate"]
    if same_rate:
        api.update(settings, settings, {"maintain_same_rate": 0})
    try:
        first = receipt(api, "FIRST", lambda: purchase_receipt(
            mapped_item(api, a, 0, 1, 30), mapped_item(api, b, 0, 6, 3), mapped_item(api, a, 2, 3, 21),
        ), posting_date=EARLY)
        second = receipt(api, "SECOND", lambda: purchase_receipt(mapped_item(api, a, 1, 5, 4)))

        def returned():
            payload = api.call(
                "erpnext.stock.doctype.purchase_receipt.purchase_receipt.make_purchase_return",
                {"source_name": first["name"]},
            )
            original = next(row for row in first["items"] if row["purchase_order_item"] == a["items"][0]["name"])
            payload["items"] = [row for row in payload["items"] if row["purchase_receipt_item"] == original["name"]]
            return payload

        reversal = receipt(api, "RETURN", returned)
        cancelled_receipt = receipt(api, "CANCELLED", lambda: purchase_receipt(
            mapped_item(api, a, 1, 1, 15),
        ), cancelled=True)
    finally:
        if same_rate:
            api.update(settings, settings, {"maintain_same_rate": same_rate})
    return a, b, foreign, cancelled, cross, first, second, reversal, cancelled_receipt


def upload_image(api, item, suffix, image_format, size=(110, 40), **options):
    image = Image.new("RGB", size, "red")
    output = BytesIO()
    image.save(output, format=image_format, **options)
    filename = f"xcompat-p3-{suffix}." + image_format.lower()
    boundary = "XCOMPAT-Synthetic-Upload"
    fields = {"doctype": "Item", "docname": item, "is_private": "1", "fieldname": "image"}
    data = b"".join(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
        for key, value in fields.items()
    )
    data += (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
             f'Content-Type: image/{image_format.lower()}\r\n\r\n').encode()
    data += output.getvalue() + f"\r\n--{boundary}--\r\n".encode()
    with api.opener.open(Request(api.base_url + "/api/method/upload_file", data=data, headers={
        "Content-Type": f"multipart/form-data; boundary={boundary}", "X-Frappe-CSRF-Token": api.csrf_token,
    }), timeout=30) as response:
        return json.load(response)["message"]


def native_snapshot(api):
    result = fingerprint(api)
    for doctype, fields in (
        (ORDER, ["name", "modified", "docstatus", "per_received", "net_total"]),
        (RECEIPT, ["name", "modified", "docstatus", "is_return", "net_total"]),
        ("Purchase Invoice", ["name", "modified", "docstatus", "outstanding_amount"]),
        ("Bin", ["name", "modified", "actual_qty", "ordered_qty", "projected_qty"]),
    ):
        filters = [["warehouse", "in", [MAIN, OTHER]]] if doctype == "Bin" else [["company", "=", COMPANY]]
        rows = api.list_docs(doctype, fields, filters, limit=1000)
        require(len(rows) < 1000, "bounded business snapshot")
        result[doctype] = sorted(rows, key=lambda row: row["name"])
    return result


def measures(row):
    return tuple(Decimal(row[key]) if row[key] is not None else None for key in MEASURES)


def by_item(data, key=SCREW, currency="CNY"):
    return next((row for row, unit in zip(data["rows"], data["units"])
                 if (unit["item_code"], unit["currency"]) == (key, currency)), None)


def delete(api, doctype, name):
    api.request("DELETE", api.resource_path(doctype, name))


def acceptance(api, run):
    dataset = []

    def prepare():
        dataset.extend(fixtures(api))
        return {"orders": 5, "receipts": 4}

    run("native-synthetic-purchase-fixtures", prepare)
    a, b, foreign, cancelled, cross, first, second, reversal, cancelled_receipt = dataset
    order_day = a["transaction_date"]
    first_day = first["posting_date"]
    later_day = second["posting_date"]
    query = {"company": COMPANY, "supplier": SUPPLIER, "currency": "CNY",
             "from_date": order_day, "to_date": order_day}
    preview = {**query, "preview": "synthetic"}
    reader, reader_name = user(api, "purchase-read", ["Purchase User", "Stock User"])
    before = native_snapshot(api)

    def aggregation():
        data = report(api, preview)
        require(data["snapshot"]["item_count"] == 2 and data["snapshot"]["order_count"] == 2,
                "item groups and distinct orders")
        require(measures(by_item(data)) == (130, 100, 11, 38, 119, 62), "six screw measures")
        require(measures(by_item(data, HAMMER)) == (3, 60, 3, 63, 0, -3), "six hammer measures")
        require(measures(data["totals"]) == (133, 160, 14, 101, 119, 59), "six aggregate measures")
        require(Decimal(data["snapshot"]["order_amount"]) == 160, "order amount snapshot")
        original = api.get_doc(RECEIPT, first["name"])
        returned = api.get_doc(RECEIPT, reversal["name"])
        require(returned["return_against"] == original["name"] and
                returned["items"][0]["purchase_receipt_item"] == next(
                    row["name"] for row in original["items"] if row["purchase_order_item"] == a["items"][0]["name"]
                ),
                "native return links")
        docs = [api.get_doc(RECEIPT, item["name"]) for item in (first, second, reversal)]
        order_docs = [api.get_doc(ORDER, item["name"]) for item in (a, b)]
        order_lines = [row for doc in order_docs for row in doc["items"] if row["item_code"] == SCREW]
        receipt_lines = [row for doc in docs for row in doc["items"] if row["item_code"] == SCREW]
        require(measures(by_item(data))[:4] == tuple(
            sum(Decimal(str(row[field])) for row in rows)
            for rows in (order_lines, receipt_lines) for field in ("stock_qty", "net_amount")
        ), "native independent quantity and amount totals")
        index = data["rows"].index(by_item(data))
        sources = data["synthetic_evidence"][index]
        require({row["receipt_line_id"] for row in sources} == {row["name"] for row in receipt_lines}
                and cancelled_receipt["name"] not in {row["receipt_id"] for row in sources},
                "preview receipt trace and cancellation")
        formal = by_item(report(api, query))
        require(measures(formal) == (130, 100, 11, None, 119, None), "formal finance blanks")
        return {"checks": ["packaging aggregation", "split and combined receipts", "signed original-line return",
                           "cancelled receipt excluded", "six native quantities and amounts", "distinct orders",
                           "original-line evidence", "formal pending amounts"]}

    def filters():
        cutoff = report(api, {**preview, "receipt_cutoff": first_day, "item": SCREW})
        require(measures(by_item(cutoff)) == (130, 100, 56, 48, 74, 52), "independent receipt cutoff")
        require(not report(api, {**query, "from_date": later_day, "to_date": later_day})["rows"], "order date filter")
        mixed = report(api, {k: v for k, v in preview.items() if k != "currency"})
        require(mixed["snapshot"]["item_count"] == mixed["snapshot"]["order_count"] == 3
                and measures(by_item(mixed, currency="USD")) == (2, 6, 0, 0, 2, 6)
                and mixed["snapshot"]["order_amount"] is None and mixed["totals"]["received_amount"] is None,
                "separate currency groups without monetary grand total")
        part = report(api, {**query, "completion_status": "partial"})
        require(part["snapshot"]["order_count"] == 2, "completion filter on scoped orders")
        completed = report(api, {**query, "completion_status": "complete"})
        require(not completed["rows"], "no orders complete")
        closed = report(api, {**query, "order_status": "cancelled"})
        require(measures(by_item(closed, HAMMER)) == (8, 160, None, None, None, None), "cancelled PO explicit only")
        require(report(api, {**query, "order_id": foreign["name"]})["snapshot"]["order_count"] == 0,
                "currency and order filters applied together")
        report(api, {**query, "completion_status": "bad"}, status=400)
        return {"checks": ["order date", "receipt cutoff", "item", "supplier", "currency", "mixed totals",
                           "order ID", "order status", "completion status", "invalid filter"]}

    def images_and_workbooks():
        originals = {item: api.get_doc("Item", item).get("image") for item in (SCREW, HAMMER)}
        files = []
        try:
            image = upload_image(api, SCREW, "valid", "PNG")
            files.append(image)
            api.update("Item", SCREW, {"image": image["file_url"]})
            for params, expected in ((preview, (130, 100, 11, 38, 119, 62)),
                                     (query, (130, 100, 11, None, 119, None))):
                with_workbook(api, params, expected)
            for url in ("https://example.invalid/never-fetch.png", "/private/files/../never-read.png"):
                api.update("Item", HAMMER, {"image": url})
                with_workbook(api, preview, (130, 100, 11, 38, 119, 62))
            unsupported = upload_image(api, HAMMER, "unsupported", "GIF")
            files.append(unsupported)
            api.update("Item", HAMMER, {"image": unsupported["file_url"]})
            with_workbook(api, preview, (130, 100, 11, 38, 119, 62))
            oversized_dimensions = upload_image(api, HAMMER, "large", "PNG", (2100, 2000))
            files.append(oversized_dimensions)
            api.update("Item", HAMMER, {"image": oversized_dimensions["file_url"]})
            with_workbook(api, preview, (130, 100, 11, 38, 119, 62))
            oversized_bytes = upload_image(api, HAMMER, "large-file", "PNG", (480, 480), compress_level=0)
            files.append(oversized_bytes)
            require(oversized_bytes["file_size"] > 512 * 1024, "image byte-cap fixture")
            api.update("Item", HAMMER, {"image": oversized_bytes["file_url"]})
            with_workbook(api, preview, (130, 100, 11, 38, 119, 62))
        finally:
            for item, image in originals.items():
                api.update("Item", item, {"image": image or ""})
            for file in files:
                delete(api, "File", file["name"])
        return {"checks": ["single sheet", "13 effective columns and merges", "six numeric cells and totals",
                           "unknown monetary blanks", "authorized private PNG", "missing image",
                           "external and traversal URL", "unsupported image type", "image dimensions and byte caps"]}

    def restrict_field(doctype, field):
        name = f"{doctype}-{field}-permlevel"
        require(api.get_doc("Property Setter", name) is None, "clean field permission fixture")
        return api.insert("Property Setter", {
            "doctype_or_field": "DocField", "doc_type": doctype, "field_name": field,
            "property": "permlevel", "property_type": "Int", "value": "2",
        })["name"]

    def check_restricted_fields():
        old_image = api.get_doc("Item", SCREW).get("image")
        image = upload_image(api, SCREW, "permission", "PNG")
        fields = []
        try:
            api.update("Item", SCREW, {"image": image["file_url"]})
            with_workbook(reader, preview, (130, 100, 11, 38, 119, 62))
            fields.append(restrict_field("Item", "image"))
            fields.append(restrict_field("Purchase Receipt Item", "net_amount"))
            require(measures(by_item(report(reader, preview))) == (130, 100, 11, None, 119, None),
                    "receipt amount permission withheld while quantity remains")
            with load_download(reader, preview) as sheet:
                require(not sheet._images and sheet["K7"].value is None and sheet["M7"].value is None,
                        "revoked image and amount are absent from the download")
        finally:
            for name in reversed(fields):
                delete(api, "Property Setter", name)
            api.update("Item", SCREW, {"image": old_image or ""})
            delete(api, "File", image["name"])

    def permissions_and_native_export():
        report(ERPNextAPI(api.base_url), query, status=401)
        require(report(reader, query)["rows"], "authorized purchase reader")
        report(reader, query, download=True, status=403)
        report(reader, {**query, "company": "XCOMPAT inaccessible company"}, status=403)
        require(not api.list_docs("Custom DocPerm", ["name"], [["parent", "=", ORDER]]),
                "isolated permission fixture starts clean")
        try:
            api.call("frappe.core.page.permission_manager.permission_manager.update", {
                "doctype": ORDER, "role": "Purchase User", "permlevel": 0, "ptype": "export", "value": 1,
            })
            require(report(reader, preview, download=True).startswith(b"PK"), "native explicit export grant")
            assert_native_xlsx(reader, a["name"])
            check_restricted_fields()
            grant = api.insert("User Permission", {"user": reader_name, "allow": "Warehouse",
                                                   "for_value": MAIN, "apply_to_all_doctypes": 1})
            try:
                cross_query = {"company": COMPANY, "order_id": cross["name"]}
                report(reader, {**cross_query, "warehouse": OTHER}, status=403)
                report(reader, {**cross_query, "warehouse": OTHER}, download=True, status=403)
                rows = report(reader, cross_query)["rows"]
                require(not rows or (len(rows) == 1 and measures(rows[0])[:2] == (4, 8)),
                        "unfiltered request cannot include other warehouse")
            finally:
                delete(api, "User Permission", grant["name"])
        finally:
            # Restore the native permission table after the synthetic grant.
            api.call("frappe.core.page.permission_manager.permission_manager.reset", {"doctype": ORDER})
        report(reader, query, download=True, status=403)
        return {"checks": ["guest", "read without export", "grant", "native Excel", "warehouse list and download",
                           "cross-warehouse rows", "live image and amount field revocation", "live export revocation"]}

    def unchanged():
        after = native_snapshot(api)
        require(before == after, "purchase report and download left business state unchanged")
        return {"native_doctypes_compared": sorted(after), "differences": 0}

    run("purchase-native-six-measures-and-counts", aggregation)
    run("purchase-server-filters-and-currency", filters)
    run("purchase-v1-workbook-and-image-policy", images_and_workbooks)
    run("purchase-native-permissions-and-original-export", permissions_and_native_export)
    run("purchase-native-business-state-unchanged", unchanged)


@contextmanager
def load_download(api, query):
    book = load_workbook(BytesIO(report(api, query, download=True)))
    try:
        require(book.sheetnames == ["Sheet0"], "single v1 sheet")
        yield book["Sheet0"]
    finally:
        book.close()


def with_workbook(api, query, expected):
    with load_download(api, query) as sheet:
        require(sheet.calculate_dimension() == "A1:N10", "v1 dimension")
        require({"A1:N1", "A5:A6", "G5:G6", "H5:I5", "J5:K5", "L5:M5"} <=
                {str(cell) for cell in sheet.merged_cells.ranges}, "compatible v1 merges")
        require(sheet["B3"].value == sheet["F3"].value == 2 and sheet["I3"].value == 160, "snapshot")
        require(tuple(sheet.cell(7, col).value for col in range(8, 14)) == expected, "six numeric or blank columns")
        require(sheet["N7"].value is None and sheet["A9"].value is None and sheet["A10"].value == "合计",
                "empty boundary, gap and total row")
        require(sheet["K10"].value == (101 if query.get("preview") else None)
                and sheet["M10"].value == (59 if query.get("preview") else None),
                "preview and formal totals")
        require(sheet["A4"].comment and "net_amount" in sheet["A4"].comment.text, "amount provenance")
        require(len(sheet._images) == 1 and sheet._images[0].anchor._from.col == 1
                and sheet._images[0].anchor._from.row == 6 and sheet["B8"].value is None,
                "one authorized thumbnail in the relevant cell and missing image stays blank")


def assert_native_xlsx(api, name):
    path = "/api/method/frappe.core.doctype.data_import.data_import.download_template"
    query = urlencode({
        "doctype": ORDER, "export_fields": json.dumps({ORDER: ["name", "supplier"]}),
        "export_records": "by_filter", "export_filters": json.dumps({"name": name}), "file_type": "Excel",
    })
    with api.opener.open(api.base_url + path + "?" + query, timeout=30) as response:
        book = load_workbook(BytesIO(response.read()))
        try:
            require(any(name in cells for cells in book.active.values), "native PO Excel workbook")
        finally:
            book.close()
