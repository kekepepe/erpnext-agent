#!/usr/bin/env python3
"""Exercise the statement converter on the disposable localhost site."""

import csv
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from io import BytesIO, StringIO
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

from openpyxl import load_workbook

from phase0_api import ERPNextAPI, validate_disposable_url
from test_statement_invoice import HEADERS, POS, VESSEL, initial_pdfs, pdf_bytes, statement_bytes, template_bytes, zip_bytes

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "/api/business/v1/statement-invoices"


def multipart(values, files):
    boundary = "fixture-" + uuid4().hex
    body = BytesIO()
    for key, value in values.items():
        body.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
    for key, filename, data in files:
        body.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"; filename="{filename}"\r\n'
                   'Content-Type: application/octet-stream\r\n\r\n'.encode())
        body.write(data)
        body.write(b"\r\n")
    body.write(f"--{boundary}--\r\n".encode())
    return body.getvalue(), f"multipart/form-data; boundary={boundary}"


def request(client, method, path, *, upload=None, key=None, csrf=True, status=200, raw=False, lang="en"):
    headers = {"Accept": "application/json", "X-UI-Lang": lang}
    if csrf and client.csrf_token:
        headers["X-Frappe-CSRF-Token"] = client.csrf_token
    if key:
        headers["Idempotency-Key"] = key
    data = None
    if upload:
        data, headers["Content-Type"] = upload
    req = urllib.request.Request(client.base_url + path, data=data, method=method, headers=headers)
    try:
        with client.opener.open(req, timeout=40) as response:
            code, contents = response.status, response.read()
    except urllib.error.HTTPError as exc:
        code, contents = exc.code, exc.read()
    assert code == status, f"{method} returned {code}, expected {status}"
    if raw:
        return contents
    parsed = json.loads(contents)
    return parsed["data"] if status < 400 else parsed["error"]


def wait_for_result(client, route):
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        detail = request(client, "GET", route)
        if detail["status"] not in {"queued", "running"}:
            assert detail["status"] in {"completed", "completed_with_warnings"}, detail["error"]
            return detail
        time.sleep(1.5)
    raise AssertionError("Queue did not finish within three minutes")


def count_postings(client):
    return [client.call("frappe.client.get_count", {"doctype": doctype})
            for doctype in ("Stock Ledger Entry", "GL Entry", "Sales Invoice", "Purchase Invoice",
                            "Purchase Receipt", "Delivery Note", "Purchase Order", "Sales Order")]


def verify_workbook(data):
    book = load_workbook(BytesIO(data))
    try:
        ws = book.active
        assert ws["B8"].value == "20990115"
        assert ws["F8"].value == "209901001"
        assert ws["B9"].value == VESSEL
        assert ws["F9"].value == POS[0].removesuffix("-1")
        assert [cell.value for cell in ws[11]] == HEADERS
        assert (ws["C12"].value, ws["C12"].data_type) == ("EA", "s")
        assert (ws["D12"].value, ws["D12"].data_type) == (1008, "n")
        assert [cell.coordinate for sheet in book for row in sheet for cell in row if cell.value == "合计："] == ["E14"]
        assert ws["F14"].value == 9072
        assert 14 < ws._images[0].anchor._from.row + 1
        assert (ws._images[0].anchor._from.row, ws._images[0].anchor.to.row) == (17, 19)
        assert all(c.data_type not in {"f", "e"} for sheet in book for row in sheet for c in row)
    finally:
        book.close()


def main():
    base = validate_disposable_url(os.environ.get("PHASE0_BASE_URL", "http://localhost:8080"))
    access = json.loads((ROOT / "phase0/release-access.json").read_text())
    guest = ERPNextAPI(base)
    request(guest, "GET", PREFIX + "/options", status=401)
    request(guest, "GET", "/statement-invoice", status=401, raw=True)

    def login(role):
        session = ERPNextAPI(base)
        session.login(access["users"][role]["email"], os.environ.get("PHASE0_ROLE_PASSWORD", "p0-local-only"))
        return session

    for role in ("stock", "stock_manager"):
        stock = login(role)
        request(stock, "GET", PREFIX + "/options", status=403)
        request(stock, "GET", "/statement-invoice", status=403, raw=True)
        context = stock.call("erpnext_zh.workbench.get_context", {})
        assert all(item.get("route") != "/statement-invoice" for group in context["groups"] for item in group["items"])
    finance = login("finance")
    reviewer = login("finance_reviewer")
    options = request(finance, "GET", PREFIX + "/options")
    context = finance.call("erpnext_zh.workbench.get_context", {})
    assert any(item.get("route") == "/statement-invoice" for group in context["groups"] for item in group["items"])
    assert b'name="csrf-token"' in request(finance, "GET", "/statement-invoice", raw=True)
    assert not options["canManageProfiles"]
    request(finance, "GET", PREFIX + "/profiles", status=403)
    assert request(finance, "POST", PREFIX + "/batches", csrf=False, status=403)["code"] == "CSRF_REQUIRED"
    print("PASS guest, denied and allowed roles, workbench entry, profile permissions and CSRF")

    admin = ERPNextAPI(base)
    admin.login(os.environ.get("PHASE0_USERNAME", "Administrator"), os.environ.get("PHASE0_PASSWORD", "admin"))
    assert request(admin, "GET", PREFIX + "/profiles")[0]["config"]
    baseline = count_postings(admin)
    payload = multipart({"profileId": "standard-po-v1", "invoicePrefix": "209901", "invoiceDate": "20990115",
                         "batchTag": "01", "enableDualVerify": str(options["pdftotextAvailable"]).lower()}, [
        ("statement", "synthetic-statement.xlsx", statement_bytes()),
        ("template", "synthetic-template.xlsx", template_bytes()),
        ("pdfs", "synthetic-orders.zip", zip_bytes(initial_pdfs())),
    ])
    route = None
    try:
        key = uuid4().hex
        created = request(finance, "POST", PREFIX + "/batches", upload=payload, key=key, status=202)
        route = PREFIX + "/batches/" + created["batchId"]
        assert request(finance, "POST", PREFIX + "/batches", upload=payload, key=key, status=202) == created
        detail = wait_for_result(finance, route)
        expected = {"OK": 3, "CHECK_REQUIRED": 1, "SKIPPED": 1, "MISSING_PDF": 1, "SKIPPED_NOT_IN_STATEMENT": 1}
        assert {key: detail["summary"][key] for key in expected} == expected
        assert detail["summary"]["blankSequences"] == [6]
        assert detail["items"][4]["invoice_no"] == "209901004"
        if options["pdftotextAvailable"]:
            assert [item["dual_verify_status"] for item in detail["items"] if item["output_filename"]] == ["PASSED"] * 4
            assert detail["summary"]["dualDifferences"] == 0
        assert len(request(reviewer, "GET", route + "?status=MISSING_PDF")["items"]) == 1
        assert any(batch["batchId"] == created["batchId"] for batch in request(finance, "GET", PREFIX + "/batches")["batches"])
        request(reviewer, "DELETE", route, status=404)
        request(finance, "DELETE", route, csrf=False, status=403)
        print("PASS idempotent creation, queue, five result statuses, batch history and ownership")

        file_route = route + "/download/file/01--1.xlsx"
        source = request(finance, "GET", file_route, raw=True)
        verify_workbook(source)
        request(finance, "GET", route + "/download/file/missing.xlsx", status=404)
        request(finance, "GET", "/private/files/statement_invoice/" + created["batchId"] + "/template.xlsx",
                raw=True, status=404)
        with ZipFile(BytesIO(request(finance, "GET", route + "/download/zip", raw=True))) as archive:
            assert archive.read("01--1.xlsx") == source
            assert len(archive.namelist()) == (9 if options["pdftotextAvailable"] else 7)
            for filename in ("results.csv", "missing_pdfs.csv", "outside_statement.csv"):
                assert list(csv.DictReader(StringIO(archive.read(filename).decode("utf-8-sig"))))
        report = request(finance, "GET", route + "/download/report", raw=True)
        assert len(list(csv.DictReader(StringIO(report.decode("utf-8-sig"))))) == 7
        print("PASS private downloads, reports, output contents, image anchors and no formulas")

        rerun = multipart({"skipExisting": "true"}, [("pdfs", f"fixture_{POS[5]}.pdf", pdf_bytes(POS[5]))])
        request(finance, "POST", route + "/rerun", upload=rerun, key=uuid4().hex, status=202)
        detail = wait_for_result(finance, route)
        assert detail["summary"]["OK"] == 4 and detail["summary"]["MISSING_PDF"] == 0
        assert detail["summary"]["reused"] == 3
        assert request(finance, "GET", file_route, raw=True) == source
        assert count_postings(admin) == baseline
        print("PASS incremental rerun, byte-for-byte reuse and zero ERP postings")
    finally:
        if route:
            wait_for_cleanup(finance, route)
            request(finance, "DELETE", route)
            request(finance, "GET", route, status=404)
            print("PASS synthetic batch cleanup")


def wait_for_cleanup(client, route):
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        if request(client, "GET", route)["status"] not in {"queued", "running"}:
            return
        time.sleep(1.5)
    raise AssertionError("Batch remains active and could not be deleted")


if __name__ == "__main__":
    main()
