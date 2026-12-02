#!/usr/bin/env python3
"""Verify Batch 12 mapping, permissions, concurrency and recovery over HTTP."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
from importlib import import_module
import hmac
import json
import os
from pathlib import Path
import re
import subprocess
from threading import Barrier
import time
from urllib.parse import urlparse
from uuid import uuid4

from phase0_api import ERPNextAPI, validate_disposable_url


intake = import_module("validate-expansion-intake")
commerce = intake.commerce
FIXTURE, expect, get = commerce.FIXTURE, commerce.expect, commerce.get
MANAGER = "p0.approver@example.invalid"
DOCTYPE = "Sales Order"
ITEM = "P0-CO-SCREW"
MAIN, SECONDARY = FIXTURE["warehouse_ids"]
STOCK_FIELDS = ["warehouse", "actual_qty", "projected_qty", "reserved_qty", "reserved_stock"]


def native_stock(admin):
    return sorted(admin.list_docs("Bin", STOCK_FIELDS, [
        ["item_code", "=", ITEM], ["warehouse", "in", [MAIN, SECONDARY]],
    ]), key=lambda row: row["warehouse"])


def source_rows(admin, external):
    return admin.list_docs(DOCTYPE, ["name"], [
        ["company", "=", FIXTURE["company_id"]], ["po_no", "=", external],
    ])


def verify_draft(api, name, external, owner, quantity):
    doc = api.get_doc(DOCTYPE, name)
    assert doc and doc["name"] == name and doc["docstatus"] == 0 and doc["status"] == "Draft"
    assert (doc["company"], doc["customer"], doc["po_no"], doc["currency"], doc["owner"]) == (
        FIXTURE["company_id"], FIXTURE["mock_receivers"][intake.MOCK], external, "CNY", owner,
    )
    assert doc["transaction_date"] == doc["delivery_date"]
    assert Decimal(str(doc["grand_total"])) == Decimal("32.5") * quantity
    line, = doc["items"]
    assert (line["item_code"], line["warehouse"], line["uom"], line["conversion_factor"], line["qty"]) == (
        ITEM, MAIN, "Box", 50, quantity,
    )
    assert Decimal(str(line["rate"])) == Decimal("32.5")
    for ledger in ("Stock Ledger Entry", "GL Entry", "Stock Reservation Entry"):
        assert not api.list_docs(ledger, ["name"], [["voucher_no", "=", name]]), ledger
    return doc


def verify():
    base = validate_disposable_url(os.environ["PHASE0_BASE_URL"])
    assert urlparse(base).port != 8080
    backend = os.environ["ERP_EXPANSION_BATCH7_CONTAINER"]
    assert re.fullmatch(r"erp_expansion_b1_[0-9a-f]{12}-backend-1", backend)
    admin, manager, sales, guest = (ERPNextAPI(base) for _ in range(4))
    admin.login("Administrator", os.environ.get("PHASE0_PASSWORD", "admin"))
    for api, username in ((manager, MANAGER), (sales, "p0.sales@example.invalid")):
        api.login(username, os.environ.get("PHASE0_ROLE_PASSWORD", "p0-local-only"))
    secret = os.environ["ERP_EXPANSION_MOCK_ORDER_SECRET"].encode()
    marker = uuid4().hex
    before, stock_before = commerce.native_counts(admin), native_stock(admin)
    assert stock_before and any(row["warehouse"] == MAIN for row in stock_before)
    cases = []

    def receive(label, *, revision=1, quantity=2):
        body = deepcopy(intake.ORDERS[intake.MOCK])
        external = f"B12-{label}-{marker}"
        body.update(external_order_no=external, source_reference=f"B12-{label}", source_revision=revision)
        total = str(quantity * Decimal("32.5"))
        body["total_amount"] = total
        body["lines"][0].update(quantity=str(quantity), line_amount=total)
        body = json.dumps(body, ensure_ascii=False).encode()
        key, stamp = f"b12-{label}-{marker}-{revision}", str(int(time.time()))
        signed = b"\n".join([b"commerce-order-v1", intake.MOCK.encode(), key.encode(), stamp.encode(), body])
        headers = {"X-Commerce-Signature": hmac.new(secret, signed, sha256).hexdigest(),
                   "X-Commerce-Timestamp": stamp}
        receipt = expect(admin, "POST", f"/channels/{intake.MOCK}/orders", 200, key=key, payload=body,
                         extra_headers=headers)["data"]
        assert receipt["issues"] == [] and receipt["initial_state"] == "pending_review"
        return external, receipt["order_id"]

    def review(api, order_id, decision, status=200, code=None):
        return expect(api, "POST", f"/orders/{order_id}/review", status, code, key=f"review-{decision}",
                      payload={"state": decision, "expected_version": 1})

    def bridge(api, order_id, *, version=2, status=200, code=None, key="bridge", payload=None, **kwargs):
        actual, result = commerce.request(api, "POST", f"/orders/{order_id}/sales-draft", key=key,
                                          payload={"expected_version": version} if payload is None else payload,
                                          **kwargs)
        assert actual == status, (actual, status, result.get("error"), result.get("exc_type"),
                                  result.get("exception"))
        if code:
            assert result.get("error", {}).get("code") == code, result
        return result.get("data")

    external, first = receive("REVISED")
    bridge(admin, first, version=1, status=409, code="ORDER_NOT_CONFIRMED")
    bridge(guest, first, version=1, status=401, code="UNAUTHORIZED")
    review(sales, first, "confirmed", 403, "COMMERCE_FORBIDDEN")
    bridge(sales, first, version=1, status=403, code="COMMERCE_FORBIDDEN")
    assert not source_rows(admin, external)
    _, revised = receive("REVISED", revision=2, quantity=3)
    review(manager, first, "confirmed", 409, "SOURCE_REVISION_SUPERSEDED")
    approved = review(manager, revised, "confirmed")["data"]
    assert approved["version"] == 2 and approved["next_state"] == "confirmed"
    assert not source_rows(admin, external)
    bridge(admin, revised, version=1, status=409, code="COMMERCE_VERSION_CONFLICT")
    bridge(admin, revised, status=422, code="INVALID_SALES_DRAFT_REQUEST",
           payload={"expected_version": 2, "quantity": 999})
    bridge(admin, revised, status=403, code="COMMERCE_ORIGIN_FORBIDDEN", origin="http://other.synthetic.invalid")
    csrf_status, _ = commerce.request(admin, "POST", f"/orders/{revised}/sales-draft",
                                      key="bridge", payload={"expected_version": 2}, csrf=False)
    assert csrf_status in {400, 403}
    cases.append("separate manager confirmation, stale and superseded revisions, immutable inputs, auth and CSRF")

    rejected_external, rejected = receive("REJECTED")
    review(manager, rejected, "rejected")
    bridge(manager, rejected, status=409, code="ORDER_NOT_CONFIRMED")
    assert not source_rows(admin, rejected_external)
    cases.append("a rejected receipt has no native Sales Order")

    def with_denial(doctype, value, order_id):
        grant = admin.insert("User Permission", {
            "user": MANAGER, "allow": doctype, "for_value": value,
            "apply_to_all_doctypes": 1, "hide_descendants": 1,
        })
        try:
            bridge(manager, order_id, status=404, code="COMMERCE_ORDER_NOT_FOUND")
        finally:
            admin.request("DELETE", ERPNextAPI.resource_path("User Permission", grant["name"]))

    other_customer = next(customer for customer in FIXTURE["customer_accounts"].values()
                          if customer != FIXTURE["mock_receivers"][intake.MOCK])
    with_denial("Warehouse", SECONDARY, revised)
    with_denial("Customer", other_customer, revised)
    assert not source_rows(admin, external)
    cases.append("warehouse and customer user permissions prevent creation")

    start = Barrier(2)

    def submit(api, key):
        start.wait(timeout=10)
        return bridge(api, revised, key=key)

    with ThreadPoolExecutor(max_workers=2) as executor:
        racing = [executor.submit(submit, api, key) for api, key in ((manager, "manager"), (admin, "admin"))]
        replies = [future.result() for future in racing]
    assert replies[0] == replies[1] == bridge(manager, revised, key="manager")
    linked = replies[0]
    name = linked["sales_order_id"]
    assert linked == {"order_id": revised, "source_revision": 2, "version": 2,
                      "sales_order_id": name, "docstatus": 0}
    assert source_rows(admin, external) == [{"name": name}]
    owner = manager.get_doc(DOCTYPE, name)["owner"]
    assert owner in {MANAGER, "Administrator"}
    verify_draft(admin, name, external, owner, 3)
    with_denial("Warehouse", SECONDARY, revised)
    cases.append("concurrent managers converge to the same native draft, with authorization on replay")

    lost_external, lost = receive("LOSS")
    review(manager, lost, "confirmed")
    probe = Path(__file__).with_name("expansion-sales-draft-native-probe.py").read_text(encoding="utf-8")
    command = ["docker", "exec", "-i", backend, "./env/bin/python", "-", lost, "2"]
    result = subprocess.run(command, input=probe, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    dropped = json.loads(result.stdout.splitlines()[-1])
    assert dropped["extension_link_written"] is False
    orphan = dropped["native_name"]
    assert source_rows(admin, lost_external) == [{"name": orphan}]
    verify_draft(admin, orphan, lost_external, MANAGER, 2)
    recovered = bridge(admin, lost)
    assert recovered["sales_order_id"] == orphan and bridge(manager, lost, key="other") == recovered
    assert source_rows(admin, lost_external) == [{"name": orphan}]
    cases.append("native commit survived the lost response before the link and recovered by another operator")

    admin.update(DOCTYPE, orphan, {"po_no": f"{lost_external}-EDIT"})
    bridge(manager, lost, status=409, code="NATIVE_DRAFT_MISMATCH")
    assert not source_rows(admin, lost_external)
    admin.update(DOCTYPE, orphan, {"po_no": lost_external})
    assert bridge(manager, lost) == recovered
    cases.append("native source drift is refused without replacement and retries recover after correction")

    after, stock_after = commerce.native_counts(admin), native_stock(admin)
    deltas = {doctype: after[doctype] - count for doctype, count in before.items()}
    assert deltas == {**dict.fromkeys(before, 0), DOCTYPE: 2}, deltas
    assert stock_after == stock_before, (stock_before, stock_after)
    cases.append("two native drafts with unchanged Bin quantities and zero stock, reservation or ledger postings")
    return {"case_count": len(cases), "cases": cases, "native_count_deltas": deltas, "differences": [],
            "observed": {"native_drafts": [name, orphan], "docstatus": 0, "bin_rows_compared": len(stock_before),
                         "bin_fields": STOCK_FIELDS, "lost_response": dropped, "recovered": recovered,
                         "probe_command": command, "probe_exit_code": result.returncode}}


if __name__ == "__main__":
    print(json.dumps(verify(), ensure_ascii=False))
