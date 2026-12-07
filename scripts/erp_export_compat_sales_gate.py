"""Native HTTP acceptance for the dedicated synthetic Excel compatibility site."""

from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
import json
import os
import re
import secrets
import shlex
import subprocess
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request

from openpyxl import load_workbook
from phase0_api import ERPNextAPI

COMPANY = "Phase Zero Hardware Trading Demo"
MAIN = "P0 Main Warehouse - PZH"
OTHER = "P0 Secondary Warehouse - PZH"
CUSTOMER = "P0 Credit Trade Customer"
CASH = "Cash - PZH"
ROUTE = "/api/business/v1/reports/sales-order-management"
TODAY = date.today().isoformat()
PENDING = ("generation_status", "receivable_amount", "collection_status",
           "completed_amount", "difference_amount")


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def request(api, query, download=False, status=200, route=ROUTE):
    path = route + ("/xlsx" if download else "")
    try:
        with api.opener.open(Request(api.base_url + path + "?" + urlencode(query)), timeout=45) as response:
            require(response.status == status, f"expected HTTP {status}")
            require(response.getheader("Cache-Control") == "no-store", "private response cache")
            if download:
                require("attachment" in response.getheader("Content-Disposition"), "download disposition")
                require(response.headers.get_content_type() ==
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "XLSX type")
                return response.read()
            return json.load(response)["data"]
    except HTTPError as error:
        if error.code != status:
            raise RuntimeError(f"Report route HTTP {error.code}: {error.read().decode()}") from error
        return json.load(error)["error"]


def find(api, doctype, filters):
    return [api.get_doc(doctype, row["name"])
            for row in api.list_docs(doctype, ["name"], filters, limit=500)]


def submit(api, doctype, payload):
    payload.pop("name", None)
    return api.submit(api.insert(doctype, payload))


def line(item, qty, rate, warehouse=MAIN, **extra):
    return {"item_code": item, "qty": qty, "rate": rate, "warehouse": warehouse,
            "delivery_date": TODAY, **extra}


def order(api, marker, lines, draft=False, **extra):
    existing = find(api, "Sales Order", [["po_no", "=", f"XCOMPAT-{marker}"]])
    if existing:
        require(len(existing) == 1, "ambiguous synthetic order")
        return existing[0] if draft or existing[0]["docstatus"] == 1 else api.submit(existing[0])
    payload = {
        "company": COMPANY, "customer": CUSTOMER, "transaction_date": TODAY, "delivery_date": TODAY,
        "po_no": f"XCOMPAT-{marker}", "selling_price_list": "Standard Selling", "currency": "CNY",
        "conversion_rate": 1, "items": lines, **extra,
    }
    return api.insert("Sales Order", payload) if draft else submit(api, "Sales Order", payload)


def source_docs(api, doctype, source_field, order_ids):
    result = {}
    for doc in find(api, doctype, [["company", "=", COMPANY], ["docstatus", "=", 1]]):
        if any(row.get(source_field) in order_ids for row in doc["items"]):
            result[doc["name"]] = doc
    return result


def mapped(api, target, order_id, qty=None):
    method = f"erpnext.selling.doctype.sales_order.sales_order.make_{target}"
    # Include unclaimed advances in the mapped invoice to exercise native application.
    args = {"source_name": order_id}
    result = api.call(method, args)
    result.pop("name", None)
    result.update(posting_date=TODAY)
    if target == "sales_invoice":
        result["due_date"] = TODAY
    if qty is not None:
        result["items"][0]["qty"] = qty
        result["items"][0]["stock_qty"] = qty * result["items"][0]["conversion_factor"]
    return result


def receive(api, doc, amount):
    for payment in find(api, "Payment Entry", [["company", "=", COMPANY], ["docstatus", "=", 1]]):
        if any(ref["reference_name"] == doc["name"] and ref["allocated_amount"] == amount
               for ref in payment["references"]):
            return payment
    payload = api.call("erpnext.accounts.doctype.payment_entry.payment_entry.get_payment_entry", {
        "dt": doc["doctype"], "dn": doc["name"], "party_amount": amount,
        "bank_account": CASH, "reference_date": TODAY,
    })
    payload["posting_date"] = TODAY
    return submit(api, "Payment Entry", payload)


def fixtures(api):
    # The upstream fixture can default Standard Selling to INR. This project
    # contains only synthetic data and all the acceptance orders use CNY.
    if api.get_doc("Price List", "Standard Selling")["currency"] != "CNY":
        api.update("Price List", "Standard Selling", {"currency": "CNY"})
    lines = [line("P0-HT-HAMMER", 6, 42)]
    draft = order(api, "DRAFT", lines, draft=True)
    unbilled = order(api, "UNBILLED", [line("P0-HT-WRENCH", 2, 51)])
    cross = order(api, "CROSS", [line("P0-HT-HAMMER", 2, 70),
                                 line("P0-HT-WRENCH", 9, 201, OTHER)])
    multi_unit = find(api, "Item", [["item_code", "=", "XCOMPAT-METRE"]])
    if not multi_unit:
        if not api.get_doc("UOM", "Meter"):
            api.insert("UOM", {"uom_name": "Meter"})
        api.insert("Item", {"item_code": "XCOMPAT-METRE", "item_name": "Synthetic length",
                            "item_group": "P0 Hand Tools", "stock_uom": "Meter", "is_stock_item": 0})
    mixed = order(api, "MIXED", [line("XCOMPAT-METRE", 4, 10), line("P0-HT-TAPE", 2, 20)])
    foreign = order(api, "FOREIGN", lines, draft=True, currency="USD", conversion_rate=7,
                    plc_conversion_rate=1)

    tax_account = "XCOMPAT Sales Tax - PZH"
    if not api.get_doc("Account", tax_account):
        api.insert("Account", {
            "account_name": "XCOMPAT Sales Tax", "company": COMPANY,
            "parent_account": "Duties and Taxes - PZH", "account_type": "Tax",
        })
    split = order(api, "SPLIT", lines, taxes=[{
        "charge_type": "On Net Total", "account_head": tax_account, "rate": 5,
        "description": "Synthetic tax",
    }])
    other = order(api, "COMBINED", [line("P0-HT-SCREWDRIVER", 3, 37)],
                  taxes=[{"charge_type": "On Net Total", "account_head": tax_account,
                          "rate": 5, "description": "Synthetic tax"}])
    delivery = source_docs(api, "Delivery Note", "against_sales_order", {split["name"]})
    if not delivery:
        submit(api, "Delivery Note", mapped(api, "delivery_note", split["name"], 2))

    invoices = source_docs(api, "Sales Invoice", "sales_order", {split["name"], other["name"]})
    if not invoices:
        receive(api, split, 30)
        first_payload = mapped(api, "sales_invoice", split["name"], 2)
        if not first_payload.get("advances"):
            first_payload["allocate_advances_automatically"] = 1
        first = submit(api, "Sales Invoice", first_payload)
    else:
        first = next(doc for doc in invoices.values()
                     if len(doc["items"]) == 1 and not doc["is_return"])
    if not any(len(doc["items"]) == 2 for doc in invoices.values()):
        combined = mapped(api, "sales_invoice", split["name"], 2)
        combined["items"].extend(mapped(api, "sales_invoice", other["name"])["items"])
        combined["advances"] = []
        combined["allocate_advances_automatically"] = 0
        submit(api, "Sales Invoice", combined)
    receive(api, first, 10)

    full = order(api, "FULL", [line("P0-HT-PLIERS", 1, 42)])
    if not source_docs(api, "Delivery Note", "against_sales_order", {full["name"]}):
        submit(api, "Delivery Note", mapped(api, "delivery_note", full["name"]))
    returned = order(api, "RETURN-PAID", [line("P0-CO-SCREW", 1, 45, uom="Box", conversion_factor=50)])
    return_deliveries = source_docs(api, "Delivery Note", "against_sales_order", {returned["name"]})
    original_delivery = next(iter(return_deliveries.values()), None)
    if not original_delivery:
        original_delivery = submit(api, "Delivery Note", mapped(api, "delivery_note", returned["name"]))
    return_invoices = source_docs(api, "Sales Invoice", "sales_order", {returned["name"]})
    original_invoice = next((doc for doc in return_invoices.values() if not doc["is_return"]), None)
    if not original_invoice:
        original_invoice = submit(api, "Sales Invoice", mapped(api, "sales_invoice", returned["name"]))
    receive(api, original_invoice, original_invoice["grand_total"])
    if not any(doc["is_return"] for doc in return_deliveries.values()):
        payload = api.call("erpnext.stock.doctype.delivery_note.delivery_note.make_sales_return",
                           {"source_name": original_delivery["name"]})
        payload["posting_date"] = TODAY
        submit(api, "Delivery Note", payload)
    credit = next((doc for doc in return_invoices.values() if doc["is_return"]), None)
    if not credit:
        payload = api.call("erpnext.accounts.doctype.sales_invoice.sales_invoice.make_sales_return",
                           {"source_name": original_invoice["name"]})
        payload["posting_date"] = TODAY
        credit = submit(api, "Sales Invoice", payload)
    refund = receive(api, credit, credit["grand_total"])
    require(refund["payment_type"] == "Pay", "native customer refund direction")

    orders = {"draft": draft, "unbilled": unbilled, "cross": cross, "mixed": mixed,
              "split": split, "combined": other, "full": full, "return": returned,
              "foreign": foreign}
    return {key: api.get_doc("Sales Order", doc["name"]) for key, doc in orders.items()}


def fingerprint(api):
    result = {}
    fields = {
        "Sales Order": ["name", "modified", "docstatus", "advance_paid", "per_delivered"],
        "Delivery Note": ["name", "modified", "docstatus"],
        "Sales Invoice": ["name", "modified", "docstatus", "outstanding_amount"],
        "Payment Entry": ["name", "modified", "docstatus", "total_allocated_amount"],
        "GL Entry": ["name", "modified", "debit", "credit", "is_cancelled"],
        "Payment Ledger Entry": ["name", "modified", "amount", "delinked"],
        "Stock Ledger Entry": ["name", "modified", "actual_qty", "stock_value_difference", "is_cancelled"],
    }
    for doctype, columns in fields.items():
        rows = api.list_docs(doctype, columns, [["company", "=", COMPANY]], limit=1000)
        require(len(rows) < 1000, "snapshot bounded by synthetic data")
        result[doctype] = sorted(rows, key=lambda row: row["name"])
    return result


def login(base_url, name, password):
    api = ERPNextAPI(base_url)
    api.login(name, password)
    return api


def user(api, key, roles):
    name = f"xcompat-{key}@example.invalid"
    password = f"Xc!9-{secrets.token_urlsafe(24)}"
    if not api.get_doc("User", name):
        api.insert("User", {
            "email": name, "first_name": f"Export fixture {key}", "enabled": 1,
            "send_welcome_email": 0, "new_password": password, "user_type": "System User",
            "roles": [{"role": role} for role in roles],
        })
    else:
        api.update("User", name, {"new_password": password})
    return login(api.base_url, name, password), name


def acceptance(api, run):
    def prepare():
        orders.update(fixtures(api))
        return {"fixture_orders": len(orders)}

    orders = {}
    run("native-synthetic-fixtures", prepare)
    permission_reader, _ = user(api, "read", ["Sales User"])
    permission_exporter, exporter_name = user(api, "export", ["Sales User", "Sales Manager", "Accounts User"])
    initial = fingerprint(api)

    def row(order_key, session=api, **filters):
        query = {"company": COMPANY, "order_id": orders[order_key]["name"], **filters}
        result = request(session, query)
        require(len(result["rows"]) == 1, f"one row for {order_key} ({len(result['rows'])})")
        return result["rows"][0], result

    def check_semantics():
        draft, _ = row("draft")
        require(draft["order_status"] == "草稿" and Decimal(draft["completed_qty"]) == 0, "draft")
        unbilled, counts = row("unbilled", preview="synthetic")
        require(unbilled["receivable_amount"] is None and
                counts["synthetic_evidence"][unbilled["order_id"]]["invoices"] == 0, "before invoicing")
        split, data = row("split", preview="synthetic")
        require(split["completion_status"] == "部分完成" and
                [Decimal(split[k]) for k in ("ordered_qty", "completed_qty", "difference_qty")] ==
                [Decimal(6), Decimal(2), Decimal(4)], "source line partial delivery")
        require(Decimal(split["ordered_amount"]) == Decimal(str(orders["split"]["grand_total"])) and
                orders["split"]["grand_total"] > orders["split"]["net_total"], "tax-inclusive order amount")
        require(all(split[key] is None for key in PENDING), "pending status and finance blanks")
        combined, combined_data = row("combined", preview="synthetic")
        counts = data["synthetic_evidence"][split["order_id"]]
        require(counts["invoices"] == 2 and
                combined_data["synthetic_evidence"][combined["order_id"]]["invoices"] == 1,
                "split and combined invoice attribution")
        require(counts["linked_invoice_allocation_entries"] >= 1, "partial invoice collection")
        native_invoices = source_docs(api, "Sales Invoice", "sales_order", {split["order_id"]})
        first = next(doc for doc in native_invoices.values() if len(doc["items"]) == 1)
        require(0 < first["outstanding_amount"] < first["grand_total"], "native partial receivable")
        advance_uses = [ref for ref in first["advances"] if ref["allocated_amount"] > 0]
        require(advance_uses and Decimal(split["advance_amount"]) ==
                Decimal(str(orders["split"]["advance_paid"])), "native allocated advance is independent")
        require(split["receivable_amount"] is None, "invoice allocation is never added to advance")
        mixed, mixed_data = row("mixed")
        require(mixed["ordered_qty"] is None and mixed_data["units"][0]["quantity_unit"] is None,
                "incompatible stock units cannot be summed")
        _, foreign_data = row("foreign")
        require(foreign_data["units"][0]["currency"] == "USD", "native non-base transaction currency")
        mixed_totals = request(api, {"company": COMPANY, "party": CUSTOMER})["totals"]
        require(mixed_totals.get("ordered_amount") is None and mixed_totals.get("ordered_qty") is None,
                "mixed currency and quantity bases suppress totals")

        full, _ = row("full")
        require(full["completion_status"] == "已完成", "fully completed native order")
        returned, returned_data = row("return", preview="synthetic")
        source_id = returned["order_id"]
        require(Decimal(returned["ordered_qty"]) == 50 and Decimal(returned["completed_qty"]) == 0
                and Decimal(returned["difference_qty"]) == 50, "native linked return and Box conversion")
        require(returned_data["synthetic_evidence"][source_id]["credit_notes"] == 1 and
                returned_data["synthetic_evidence"][source_id]["linked_invoice_allocation_entries"] == 2,
                "native credit note, original payment and refund")
        return {"scenarios": ["draft", "unbilled", "partial and full delivery", "returned Box",
                              "credit note", "split and combined invoice", "partial receipt",
                              "advance application", "tax-inclusive order", "mixed units and currencies"]}

    def check_filters_and_workbook():
        full, _ = row("cross")
        scoped, _ = row("cross", warehouse=MAIN)
        require(Decimal(full["ordered_qty"]) == 11 and Decimal(scoped["ordered_qty"]) == 2
                and scoped["warehouse"] == MAIN and scoped["ordered_amount"] is None
                and scoped["advance_amount"] is None, "subset warehouse cannot expose whole-order amounts")
        empty = request(api, {"company": COMPANY, "order_id": full["order_id"],
                              "warehouse": MAIN, "item": "P0-HT-WRENCH"})
        require(empty["rows"] == [], "out-of-filter warehouse item cannot select an order")
        business_date = orders["cross"]["transaction_date"]
        require(request(api, {"company": COMPANY, "order_id": full["order_id"],
                              "created_by": "Administrator", "party": CUSTOMER,
                              "from_date": business_date, "to_date": business_date})["rows"],
                "business date and user filters")
        request(api, {"company": COMPANY, "handler": "unused"}, status=400)

        query = {"company": COMPANY, "order_id": orders["split"]["name"],
                 "time_type": "creation", "preview": "synthetic",
                 "completion_status": "部分完成"}
        raw = request(api, query, download=True)
        book = load_workbook(BytesIO(raw))
        try:
            require(book.sheetnames == ["sheet1"], "v1 worksheet name")
            sheet = book["sheet1"]
            require(sheet.max_column == 16 and sheet.max_row == 9 and "A1:P1" in sheet.merged_cells,
                    "v1 physical layout")
            require(book.custom_doc_props["ERP Export Layout"].value == "sales_order_management:v1",
                    "layout version")
            require(sheet["A6"].comment and "合成预览" in sheet["A6"].comment.text, "pending notes and preview")
            require(sheet["C8"].value == orders["split"]["name"] and sheet["E8"].value,
                    "order data at row eight")
            require(sheet["D8"].value.replace(microsecond=0) ==
                    datetime.fromisoformat(orders["split"]["creation"]).replace(microsecond=0),
                    "native creation datetime without fabricated hours")
            require(sheet["L8"].comment.text == "CNY" and sheet["K8"].comment.text == "Piece",
                    "cell currency and unit")
            require(all(sheet[f"{column}8"].value is None for column in "FHINP"), "blank financial and status cells")
            require(sheet["L8"].value == sheet["L9"].value == orders["split"]["grand_total"],
                    "numeric total tied to native data")
            require(sheet["B5"].value == "部分完成", "filter snapshot")
        finally:
            book.close()
        return {"scenarios": ["server-side warehouse and item scope", "party and document creator",
                              "business date and recording time", "v1 XLSX readback and numeric total"]}

    def check_permissions():
        query = {"company": COMPANY, "order_id": orders["cross"]["name"]}
        request(ERPNextAPI(api.base_url), query, status=401)
        require(request(permission_reader, query)["rows"], "native Sales User read")
        request(permission_reader, query, download=True, status=403)
        require(request(permission_exporter, query, download=True).startswith(b"PK"),
                "native Sales Manager export")
        grant = api.insert("User Permission", {"user": exporter_name, "allow": "Warehouse",
                                               "for_value": MAIN, "apply_to_all_doctypes": 1})
        try:
            request(permission_exporter, {**query, "warehouse": OTHER}, status=403)
            filtered = request(permission_exporter, query)["rows"]
            require(not filtered or (Decimal(filtered[0]["ordered_qty"]) == 2 and filtered[0]["ordered_amount"] is None),
                    "native permission cannot leak cross-warehouse qty or amount")
        finally:
            api.request("DELETE", api.resource_path("User Permission", grant["name"]))
        request(permission_exporter, {**query, "company": "XCOMPAT inaccessible company"}, status=403)
        return {"scenarios": ["guest", "read without export", "granted export",
                              "live warehouse revocation", "company boundary"]}

    def check_fields_and_native_workbook():
        native = "/api/method/frappe.core.doctype.data_import.data_import.download_template"
        query = urlencode({
            "doctype": "Sales Order", "export_fields": json.dumps({"Sales Order": ["name", "customer"]}),
            "export_records": "by_filter", "export_filters": json.dumps({"name": orders["split"]["name"]}),
            "file_type": "Excel",
        })
        with permission_exporter.opener.open(api.base_url + native + "?" + query, timeout=30) as response:
            book = load_workbook(BytesIO(response.read()))
            try:
                require(any(orders["split"]["name"] in cells for cells in book.active.values),
                        "existing native Sales Order Excel still downloads")
            finally:
                book.close()
        property_name = "Sales Order-grand_total-permlevel"
        require(api.get_doc("Property Setter", property_name) is None, "fresh field restriction fixture")
        setting = api.insert("Property Setter", {
            "doctype_or_field": "DocField", "doc_type": "Sales Order", "field_name": "grand_total",
            "property": "permlevel", "property_type": "Int", "value": "2",
        })
        try:
            native_order = permission_exporter.get_doc("Sales Order", orders["split"]["name"])
            # Native REST may serialize a removed Currency field as a typed zero.
            require(native_order.get("grand_total") in (None, 0), "native REST denies amount field")
            actual, _ = row("split", permission_exporter)
            require(actual["ordered_amount"] is None, "native permlevel masks amount in report")
            book = load_workbook(BytesIO(request(permission_exporter, {
                "company": COMPANY, "order_id": orders["split"]["name"],
            }, download=True)))
            try:
                require(book.active["L8"].value is None and book.active["L9"].value is None,
                        "denied amount and its total remain blank in Excel")
            finally:
                book.close()
        finally:
            api.request("DELETE", api.resource_path("Property Setter", setting["name"]))
        restored, _ = row("split", permission_exporter)
        require(restored["ordered_amount"] is not None, "native field permission restored")
        return {"scenarios": ["existing native XLSX", "native field permlevel",
                              "hidden total blank", "permission restored"]}

    run("native-order-delivery-and-settlement", check_semantics)
    run("filters-and-live-workbook", check_filters_and_workbook)
    run("native-read-and-export-permissions", check_permissions)
    run("native-field-permission-and-original-export", check_fields_and_native_workbook)
    run("native-business-state-unchanged", verify_unchanged, api, initial)


def verify_unchanged(api, before):
    after = fingerprint(api)
    require(before == after, "native documents or ledgers changed after report and download")
    return {"native_doctypes_compared": sorted(after), "differences": 0}


def run_native_gate(run, evidence, accept=acceptance):
    project = os.environ.get("ERP_EXPORT_COMPOSE_PROJECT", "")
    require(re.fullmatch(r"erp_export_compat_[a-z0-9]{8,32}", project), "dedicated Compose project required")
    script = "scripts/erp-export-compat-compose.sh"
    environment = evidence["environment"]
    environment["compose_project"] = project
    environment["site"] = "frontend"
    environment["image"] = f'erpnext-phase0-zh:{project.replace("_", "-")}'
    evidence["coverage_limits"] = [
        "Dedicated loopback Compose site and synthetic records only.",
        "Unapproved financial amounts and status definitions remain blank.",
        "Native business-state snapshots are bounded to the synthetic company.",
    ]

    def command(name, *argv):
        def execute():
            process = subprocess.run(argv, check=False, text=True, capture_output=True, timeout=30)
            require(process.returncode == 0, f"{name} exited {process.returncode}")
            return {"command": shlex.join(argv), "command_exit_code": process.returncode,
                    "output": process.stdout.strip()}
        return run(name, execute)

    binding = command("dedicated-loopback-binding", script, "port", "frontend", "8080")["output"]
    port = re.fullmatch(r"127\.0\.0\.1:([0-9]+)", binding)
    require(port and port[1] != "8080", "dedicated loopback binding required")
    volume_check = command("dedicated-volumes", "docker", "volume", "ls", "--filter",
                           f"label=com.docker.compose.project={project}", "--format", "{{.Name}}")
    require(set(volume_check["output"].splitlines()) ==
            {f"{project}_{suffix}" for suffix in ("sites", "db-data", "logs", "redis-queue-data")},
            "dedicated Compose volume ownership")
    environment["base_url"] = f"http://{binding}"
    api = login(environment["base_url"], "Administrator", "admin")
    accept(api, run)
