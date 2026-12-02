#!/usr/bin/env python3
"""Verify native synthetic fulfillment and mocked reconciliation over HTTP."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from importlib import import_module
import hmac
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import urlparse
from uuid import uuid4

from phase0_api import ERPNextAPI, validate_disposable_url


bridge = import_module("validate-expansion-sales-draft")
commerce, intake = bridge.commerce, bridge.intake
ROOT, FIXTURE = commerce.ROOT, commerce.FIXTURE
MOCK_DATA = (ROOT / "phase0/expansion/commerce.fulfillment.fixtures.json").read_text(encoding="utf-8")


def receive(admin, external):
    body = deepcopy(intake.ORDERS[intake.MOCK])
    body.update(external_order_no=external, source_reference=external, total_amount="97.50")
    body["lines"][0].update(quantity="3", line_amount="97.50")
    raw = json.dumps(body).encode()
    key, stamp = external, str(int(time.time()))
    signed = b"\n".join((b"commerce-order-v1", intake.MOCK.encode(), key.encode(), stamp.encode(), raw))
    digest = hmac.new(os.environ["ERP_EXPANSION_MOCK_ORDER_SECRET"].encode(), signed, sha256).hexdigest()
    return commerce.expect(admin, "POST", f"/channels/{intake.MOCK}/orders", 200, key=key, payload=raw,
                           extra_headers={"X-Commerce-Signature": digest, "X-Commerce-Timestamp": stamp})["data"]


def native_note(api, source, qty, *, is_return=False):
    method = ("erpnext.stock.doctype.delivery_note.delivery_note.make_sales_return" if is_return else
              "erpnext.selling.doctype.sales_order.sales_order.make_delivery_note")
    mapped = api.call(method, {"source_name": source["name"]})
    mapped.pop("name", None)
    line, = mapped["items"]
    line.update(qty=qty, stock_qty=qty * line["conversion_factor"])
    return api.insert("Delivery Note", mapped)


def boundary(api):
    counts = commerce.native_counts(api)
    counts.update({name: api.call("frappe.client.get_count", {"doctype": name})
                   for name in ("Shipment", "Email Queue", "Payment Ledger Entry", "Sales Invoice")})
    return {"counts": counts, "bin": bridge.native_stock(api)}


def verify():
    base = validate_disposable_url(os.environ["PHASE0_BASE_URL"])
    container = os.environ["ERP_EXPANSION_BATCH7_CONTAINER"]
    assert urlparse(base).port != 8080 and re.fullmatch(r"erp_expansion_b1_[0-9a-f]{12}-backend-1", container)
    admin, manager, sales, stock, guest = [ERPNextAPI(base) for _ in range(5)]
    admin.login("Administrator", os.environ.get("PHASE0_PASSWORD", "admin"))
    for api, actor in ((manager, bridge.MANAGER), (sales, "p0.sales@example.invalid"),
                       (stock, "p0.stock@example.invalid")):
        api.login(actor, os.environ.get("PHASE0_ROLE_PASSWORD", "p0-local-only"))

    key = "B13-" + uuid4().hex
    receipt = receive(admin, key)
    assert receipt["issues"] == []
    order_id = receipt["order_id"]
    order = f"/orders/{order_id}"
    fulfillment = f"{order}/fulfillment"
    aftersales = f"{order}/aftersales"
    cases, differences = [], []
    native_docs = []
    baseline = boundary(admin)
    states = []

    def get():
        return commerce.get(admin, fulfillment)

    def post(expected, token, *, path=fulfillment, api=admin, status=200, code=None, **fields):
        result, response = commerce.request(api, "POST", path, key=token,
                                            payload={"expected_version": expected, **fields})
        assert result == status, (path, result, status, response.get("error"), response.get("exception"))
        if code:
            assert response.get("error", {}).get("code") == code, response
        return response.get("data")

    def refresh(expected, token, **fields):
        result = post(expected, token, **fields)
        snapshot = get()["snapshot"]
        assert snapshot["version"] == result["version"]
        states.append({"version": snapshot["version"], "native_docstatus": snapshot["native_docstatus"],
                       "fulfillment": snapshot["fulfillment_state"], "payment": snapshot["payment_state"],
                       "reconciliation": snapshot["reconciliation_state"]})
        return result, snapshot

    def submit(doc):
        submitted = admin.submit(doc)
        assert submitted["docstatus"] == 1
        return submitted

    def capture_mock(kind, doc_names, offset=0):
        content = MOCK_DATA
        for placeholder, doc in doc_names.items():
            content = content.replace(f"@{placeholder}", doc["name"])
        mock = json.loads(content)[kind]
        mock.update(channel_id=intake.MOCK, external_order_no=key, source_revision=1,
                    observed_at=(datetime.now(timezone.utc) + timedelta(seconds=offset)).isoformat())
        return mock

    try:
        assert get()["snapshot"] is None
        commerce.expect(guest, "GET", fulfillment, 401, "UNAUTHORIZED")
        commerce.expect(stock, "GET", fulfillment, 403, "COMMERCE_FORBIDDEN")
        commerce.expect(stock, "GET", "/reconciliation", 403, "COMMERCE_FORBIDDEN")
        commerce.expect(admin, "GET", "/reconciliation?limit=51", 400, "INVALID_COMMERCE_QUERY")
        post(1, "wrong-role", api=sales, status=403, code="COMMERCE_FORBIDDEN")
        post(1, "unconfirmed", status=409, code="ORDER_NOT_CONFIRMED")
        commerce.expect(admin, "GET", fulfillment, 403, "COMMERCE_ORIGIN_FORBIDDEN",
                        origin="http://foreign.synthetic.invalid")
        csrf_status, _ = commerce.request(admin, "POST", fulfillment, key="no-csrf",
                                         payload={"expected_version": 1}, csrf=False)
        assert csrf_status in {400, 403}
        cases.append("anonymous, cross-origin, CSRF, role and version boundaries")

        rev = commerce.expect(admin, "POST", f"{order}/review", 200, key="confirm",
                              payload={"expected_version": 1, "state": "confirmed"})["data"]["version"]
        assert rev == 2
        missing, snapshot = refresh(rev, "unlinked")
        assert snapshot["differences"] == [{"code": "SALES_ORDER_LINK_MISSING"}]
        sales_draft = commerce.expect(admin, "POST", f"{order}/sales-draft", 200, key="link",
                                      payload={"expected_version": missing["version"]})["data"]
        draft = bridge.verify_draft(admin, sales_draft["sales_order_id"], key, "Administrator", 3)
        native_docs.append(draft)
        rev = missing["version"]
        # A linked draft is read, while shipment remains unfulfilled.
        linked, snapshot = refresh(rev, "read-draft")
        assert snapshot["native_docstatus"] == 0 and snapshot["association"] == "linked"
        assert snapshot["lines"][0]["shipped"] == "0" and snapshot["fulfillment_state"] == "unfulfilled"
        assert not snapshot["differences"]
        assert boundary(admin)["counts"]["Sales Order"] == baseline["counts"]["Sales Order"] + 1
        assert commerce.get(manager, fulfillment)["snapshot"]["sales_order_id"] == draft["name"]
        cases.append("missing Batch 12 link is reported, then verified native Sales Order draft is read")

        source = submit(draft)
        dn1_draft = native_note(admin, source, 2)
        native_docs.append(dn1_draft)
        pre_read = boundary(admin)
        _, snapshot = refresh(linked["version"], "draft-note")
        assert snapshot["documents"] == [] and snapshot["fulfillment_state"] == "unfulfilled"
        assert boundary(admin) == pre_read
        first = submit(dn1_draft)
        pre_read = boundary(admin)
        partial, snapshot = refresh(snapshot["version"], "partial")
        assert snapshot["documents"][0]["id"] == first["name"]
        assert snapshot["lines"][0] == {"line_number": 1, "stock_uom": "Piece", "ordered": "150",
                                        "shipped": "100", "returned": "0", "remaining": "50"}
        assert snapshot["fulfillment_state"] == "partially_shipped" and snapshot["payment_state"] == "unpaid"
        assert commerce.get(stock, order)["fulfillment_state"] == "partially_shipped"
        assert boundary(admin) == pre_read
        cases.append("draft ignored, first submitted delivery contributes only gross stock units, payment is unchanged")

        second_draft = native_note(admin, source, 1)
        native_docs.append(second_draft)
        second = submit(second_draft)
        return_draft = native_note(admin, first, -1, is_return=True)
        native_docs.append(return_draft)
        returned = submit(return_draft)
        names = {"first": first, "second": second, "return": returned}
        invalid = capture_mock("differences", names)
        pre_read = boundary(admin)
        post(partial["version"], "wrong-revision", status=409, code="MOCK_SOURCE_MISMATCH",
             mock={**invalid, "source_revision": 2})
        raced = lambda _: post(partial["version"], "diffs", mock=invalid)
        with ThreadPoolExecutor(max_workers=2) as pool:
            left, right = list(pool.map(raced, range(2)))
        assert left == right
        post(partial["version"], "diffs", status=409, code="IDEMPOTENCY_CONFLICT")
        post(partial["version"], "stale", status=409, code="COMMERCE_VERSION_CONFLICT")
        snapshot = get()["snapshot"]
        assert (snapshot["fulfillment_state"], snapshot["payment_state"]) == ("shipped", "unpaid")
        assert snapshot["lines"][0]["returned"] == "50"
        states.append({"version": snapshot["version"], "native_docstatus": snapshot["native_docstatus"],
                       "fulfillment": snapshot["fulfillment_state"], "payment": snapshot["payment_state"],
                       "reconciliation": snapshot["reconciliation_state"]})
        returned_row, = [row for row in snapshot["documents"] if row["is_return"]]
        assert returned_row["return_against"] == first["name"] and returned_row["return_amount"] == "32.5"
        assert returned_row["lines"][0]["original_line_id"] == first["items"][0]["name"]
        expected_codes = {"LOGISTICS_LINK_MISSING", "LOGISTICS_QUANTITY_MISMATCH", "SETTLEMENT_CURRENCY_MISMATCH",
                          "REFUND_CURRENCY_MISMATCH", "REFUND_LINK_MISSING", "PAYMENT_AMOUNT_MISMATCH",
                          "REFUND_AMOUNT_MISMATCH"}
        assert {row["code"] for row in snapshot["differences"]} == expected_codes, snapshot["differences"]
        report = commerce.get(admin, "/reconciliation")
        row, = [row for row in report["orders"] if row["order_id"] == order_id]
        assert row["differences"] == snapshot["differences"]
        differences.extend({k: v for k, v in item.items() if k != "document_id"} for item in row["differences"])
        assert boundary(admin) == pre_read
        cases.append("native multi-shipment and partial return retain original-line links; report reconciles exact quantities, amounts and currencies")

        grant = admin.insert("User Permission", {"user": bridge.MANAGER, "allow": "Warehouse",
                                                "for_value": bridge.SECONDARY, "apply_to_all_doctypes": 1,
                                                "hide_descendants": 1})
        try:
            commerce.expect(manager, "GET", fulfillment, 404, "COMMERCE_ORDER_NOT_FOUND")
            post(left["version"], "scope", api=manager, status=404, code="COMMERCE_ORDER_NOT_FOUND")
            assert all(row["order_id"] != order_id for row in commerce.get(manager, "/reconciliation")["orders"])
        finally:
            admin.request("DELETE", ERPNextAPI.resource_path("User Permission", grant["name"]))
        cases.append("scope loss applies to refresh, detail, and discrepancy report")

        clean = capture_mock("settled", names, 5)
        settled, snapshot = refresh(left["version"], "clean", mock=clean)
        assert snapshot["reconciliation_state"] == "settled" and snapshot["differences"] == []
        assert snapshot["payment_state"] == "partially_refunded"
        assert snapshot["settlement"]["matched_currency_refunds"] == "32.5"
        post(settled["version"], "obsolete", mock=invalid, status=409, code="MOCK_OBSERVATION_STALE")

        probe = ROOT / "scripts/expansion-fulfillment-native-probe.py"
        command = ["docker", "exec", "-i", container, "./env/bin/python", "-", order_id,
                   str(settled["version"]), "retry-native"]
        injected = subprocess.run(command, input=probe.read_bytes(), stdout=subprocess.PIPE, check=True, timeout=30)
        assert json.loads(injected.stdout.splitlines()[-1])["status"] == 503
        detail = get()
        assert detail["version"] == settled["version"] and detail["snapshot"] == snapshot
        assert detail["read_failures"][0]["request_key"] == "retry-native"
        recovered, snapshot = refresh(settled["version"], "retry-native")
        assert snapshot["reconciliation_state"] == "settled"
        assert post(settled["version"], "retry-native") == recovered
        cases.append("native failure keeps snapshot and version, retains failed-read audit and supports same-key recovery")

        args = {"path": aftersales, "reason_code": "PARTIAL_RETURN_CHECK"}
        post(recovered["version"], "approval-before-request", state="approved", status=409,
             code="INVALID_STATE_TRANSITION", **args)
        result = post(recovered["version"], "request", state="requested", **args)
        requested = result["version"]
        assert post(recovered["version"], "request", state="requested", **args) == result
        approved = post(requested, "approve", state="approved", **args)["version"]
        closed = post(approved, "close", state="closed", **args)["version"]
        detail = get()
        assert detail["aftersales_state"] == "closed" and detail["version"] == closed
        assert [event["next_state"] for event in detail["audit"][:3]] == ["closed", "approved", "requested"]
        assert detail["audit"][0]["reason_code"] == "PARTIAL_RETURN_CHECK"
        assert detail["snapshot"]["payment_state"] == "partially_refunded"
        assert boundary(admin) == pre_read
        cases.append("manual review transitions and idempotent audit create no native or external activity")

        admin.cancel(second)
        pre_read = boundary(admin)
        regressed, snapshot = refresh(closed, "native-cancel-delivery")
        assert snapshot["fulfillment_state"] == "partially_shipped"
        assert snapshot["lines"][0]["shipped"] == "100"
        assert any(row["id"] == second["name"] and row["docstatus"] == 2 for row in snapshot["documents"])
        assert boundary(admin) == pre_read
        for doc in (returned, first, source):
            admin.cancel(doc)
        pre_read = boundary(admin)
        _, snapshot = refresh(regressed["version"], "native-cancel-order")
        assert snapshot["native_docstatus"] == 2 and snapshot["order_state"] == "cancelled"
        assert snapshot["fulfillment_state"] == "cancelled" and snapshot["lines"][0]["returned"] == "0"
        post_read = boundary(admin)
        assert post_read == pre_read
        assert pre_read["bin"] == baseline["bin"]
        assert all(pre_read["counts"][name] == baseline["counts"][name]
                   for name in ("Payment Entry", "Payment Ledger Entry", "Sales Invoice", "Shipment", "Email Queue"))
        cases.append("native cancellation reverses counted quantities and cancels the projection; extension leaves ledgers and outbound records unchanged")
    finally:
        for doc in reversed(native_docs):
            current = admin.get_doc(doc["doctype"], doc["name"])
            if current and current["docstatus"] == 1:
                admin.cancel(current)
            if current and current["docstatus"] == 0:
                admin.request("DELETE", ERPNextAPI.resource_path(doc["doctype"], doc["name"]))

    return {"cases": cases, "states": states, "differences": differences,
            "extension_side_effect_check": {
                "last_refresh_native_record_delta": {
                    name: count - pre_read["counts"][name] for name, count in post_read["counts"].items()
                },
                "bin_changed_during_refresh": pre_read["bin"] != post_read["bin"],
                "bin_restored_after_native_fixture_cancellation": baseline["bin"] == post_read["bin"],
            },
            "probe": {"command": [*command[:-3], "<synthetic-order-id>", command[-2], command[-1]],
                      "exit_code": injected.returncode, "simulated_status": 503}}


if __name__ == "__main__":
    print(json.dumps(verify(), ensure_ascii=False))
