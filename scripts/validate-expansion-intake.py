#!/usr/bin/env python3
"""Run signed mock and B2B acceptance through the isolated site's HTTP ingress."""

from copy import deepcopy
from hashlib import sha256
import hmac
from importlib import import_module
import json
import os
import time
from urllib.parse import urlparse
from uuid import uuid4

from phase0_api import ERPNextAPI, validate_disposable_url

commerce = import_module("validate-expansion-commerce")
FIXTURE, expect, get = commerce.FIXTURE, commerce.expect, commerce.get
ORDERS = json.loads((commerce.ROOT / "phase0/expansion/commerce.intake.fixtures.json").read_text())
B2B, MOCK = "synthetic-b2b", "synthetic-external"
SKU = "SYN-SCREW-BOX"
CATALOG = f"/channels/{B2B}/catalog/{SKU}"


def website_token(api):
    token = get(api, f"/channels/{B2B}/order-session")["csrf_token"]
    assert isinstance(token, str) and token
    api.csrf_token = token


def verify():
    base = validate_disposable_url(os.environ["PHASE0_BASE_URL"])
    assert urlparse(base).port != 8080
    admin, sales, guest = (ERPNextAPI(base) for _ in range(3))
    admin.login("Administrator", os.environ.get("PHASE0_PASSWORD", "admin"))
    sales.login("p0.sales@example.invalid", os.environ.get("PHASE0_ROLE_PASSWORD", "p0-local-only"))
    before = commerce.native_counts(admin)
    run_key = f"b11-{uuid4().hex}"
    secret = os.environ["ERP_EXPANSION_MOCK_ORDER_SECRET"].encode()
    temporary, cases, observed = [], [], {}

    def payload(channel):
        result = deepcopy(ORDERS[channel])
        result["external_order_no"] += f"-{run_key}"
        return result

    def submit(api, channel, body, key, status=200, code=None, *, age=0, sign=True, tamper=False, csrf=True):
        key = f"{run_key}-{key}"
        headers = {}
        if channel == MOCK and sign:
            assert isinstance(body, dict)
            body = json.dumps(body, ensure_ascii=False).encode()
            timestamp = str(int(time.time()) - age)
            signed = b"\n".join((b"commerce-order-v1", channel.encode(), key.encode(), timestamp.encode(), body))
            headers = {"X-Commerce-Signature": hmac.new(secret, signed, sha256).hexdigest(),
                       "X-Commerce-Timestamp": timestamp}
            if tamper:
                body += b" "
        response = expect(api, "POST", f"/channels/{channel}/orders", status, code, payload=body,
                          key=key, extra_headers=headers, csrf=csrf)
        return response.get("data")

    try:
        buyers = []
        for username in FIXTURE["customer_accounts"]:
            password = uuid4().hex + "b11!"
            user = admin.insert("User", {"email": username, "first_name": "Batch 11 Synthetic Buyer",
                                        "user_type": "Website User", "send_welcome_email": 0,
                                        "new_password": password, "enabled": 1})
            temporary.append(("User", user["name"]))
            buyer = commerce.login_website(base, username, password)
            website_token(buyer)
            buyers.append(buyer)
        buyer, other = buyers

        mock = payload(MOCK)
        expect(guest, "GET", f"/channels/{B2B}/order-session", 401, "UNAUTHORIZED")
        expect(buyer, "GET", f"/channels/{B2B}/order-session", 403, "COMMERCE_ORIGIN_FORBIDDEN",
               origin="http://other.synthetic.invalid")
        submit(guest, MOCK, mock, "guest-mock", 401, "UNAUTHORIZED")
        submit(guest, B2B, payload(B2B), "guest-b2b", 401, "UNAUTHORIZED")
        submit(sales, MOCK, mock, "sales-mock", 403, "COMMERCE_FORBIDDEN")
        submit(buyer, MOCK, mock, "buyer-mock", 404, "CATALOG_NOT_FOUND")
        submit(admin, MOCK, mock, "unsigned", 401, "MOCK_SIGNATURE_INVALID", sign=False)
        submit(admin, MOCK, mock, "tampered", 401, "MOCK_SIGNATURE_INVALID", tamper=True)
        submit(admin, MOCK, mock, "expired", 401, "MOCK_MESSAGE_EXPIRED", age=301)
        submit(admin, MOCK, mock, "future", 401, "MOCK_MESSAGE_EXPIRED", age=-301)
        mock_result = submit(admin, MOCK, mock, "mock")
        assert mock_result["issues"] == []
        assert submit(admin, MOCK, mock, "mock") == mock_result
        assert submit(admin, MOCK, mock, "mock-redelivery") == mock_result
        submit(admin, MOCK, mock, "mock", 401, "MOCK_MESSAGE_EXPIRED", age=301)
        mock_order = get(admin, f"/orders/{mock_result['order_id']}")
        assert mock_order["customer_id"] == FIXTURE["mock_receivers"][MOCK]
        expect(buyer, "GET", f"/orders/{mock_result['order_id']}", 404, "COMMERCE_ORDER_NOT_FOUND")
        cases.extend(("signed mock receipt and retry with the same or a new key",
                      "anonymous, wrong role, unsigned, tampered, expired and future mock requests rejected"))

        b2b = payload(B2B)
        result_csrf, _ = commerce.request(buyer, "POST", f"/channels/{B2B}/orders",
                                          payload=b2b, key=f"{run_key}-csrf", csrf=False)
        assert result_csrf in {400, 403}
        submit(buyer, B2B, {**b2b, "version": 2}, "version", 422, "UNSUPPORTED_ORDER_VERSION")
        submit(buyer, B2B, {**b2b, "customer_id": "forged"}, "field", 422, "INVALID_ORDER_REQUEST")
        submit(buyer, B2B, {**b2b, "currency": "USD"}, "currency", 422, "ORDER_CURRENCY_MISMATCH")
        duplicate_json = json.dumps(b2b).encode().replace(b'"version": 1', b'"version": 1, "version": 1')
        submit(buyer, B2B, duplicate_json, "duplicate-field", 400, "INVALID_REQUEST")
        assert get(buyer, CATALOG)["price"]["unit_price"] == b2b["lines"][0]["unit_price"]
        first = submit(buyer, B2B, b2b, "b2b")
        assert first["initial_state"] == "pending_review" and first["issues"] == []
        assert submit(buyer, B2B, b2b, "b2b") == first
        assert submit(buyer, B2B, b2b, "other-key") == first
        submit(other, B2B, b2b, "other-buyer", 404, "COMMERCE_ORDER_NOT_FOUND")
        expect(other, "GET", f"/orders/{first['order_id']}", 404, "COMMERCE_ORDER_NOT_FOUND")
        own = get(buyer, f"/orders/{first['order_id']}")
        assert not ({"customer_id", "warehouse_id", "shipping_address", "source_reference"} & own.keys())
        assert "item_id" not in own["lines"][0]
        cases.extend(("B2B CSRF, schema, duplicate fields, currency, exact price and both customer scopes",
                      "B2B duplicate deliveries return the same receipt"))

        grant = admin.insert("User Permission", {
            "user": next(iter(FIXTURE["customer_accounts"])), "allow": "Warehouse",
            "for_value": FIXTURE["warehouse_ids"][1], "apply_to_all_doctypes": 1, "hide_descendants": 1,
        })
        try:
            submit(buyer, B2B, b2b, "b2b", 404, "CATALOG_NOT_FOUND")
        finally:
            admin.request("DELETE", ERPNextAPI.resource_path("User Permission", grant["name"]))
        assert submit(buyer, B2B, b2b, "b2b") == first
        changed = {**b2b, "total_amount": "65.01"}
        submit(buyer, B2B, changed, "b2b", 409, "IDEMPOTENCY_CONFLICT")
        submit(buyer, B2B, changed, "b2b-conflict", 409, "SOURCE_REVISION_CONFLICT")
        submit(buyer, B2B, changed, "b2b-conflict", 409, "SOURCE_REVISION_CONFLICT")
        original = get(admin, f"/orders/{first['order_id']}")
        assert original["shipping_address"] == b2b["shipping_address"]
        assert original["source_reference"] == b2b["source_reference"]
        assert len(original["intake_conflicts"]) == 2
        cases.append("same-session warehouse revocation before replay and deduplicated conflict audit")

        price = admin.insert("Item Price", {"price_list": "Standard Selling", "item_code": "P0-CO-SCREW",
            "uom": "Box", "customer": original["customer_id"], "price_list_rate": "35.125"})
        temporary.append(("Item Price", price["name"]))
        revised = deepcopy(b2b)
        revised.update(source_revision=2, total_amount="70.250")
        revised["lines"][0].update(unit_price="35.125", line_amount="70.250")
        second = submit(buyer, B2B, revised, "revision")
        assert second["issues"] == [] and second["order_id"] != first["order_id"]
        assert submit(buyer, B2B, b2b, "retry-after-reprice") == first
        old_line = get(admin, f"/orders/{first['order_id']}")["lines"][0]
        new_line = get(admin, f"/orders/{second['order_id']}")["lines"][0]
        assert old_line["quote"]["unit_price"] == "32.5" and new_line["quote"]["unit_price"] == "35.125"
        assert new_line["units_per_pack"] == "50" and new_line["quantity"] == "2"
        assert new_line["availability"]["expires_at"]
        expect(admin, "POST", f"/orders/{first['order_id']}/review", 409, "SOURCE_REVISION_SUPERSEDED",
               payload=commerce.BODY, key=f"{run_key}-old-review")
        cases.append("native repricing yields a new revision while preserving original receipt and quote")

        partial = deepcopy(revised)
        partial.update(external_order_no=f"{revised['external_order_no']}-PARTIAL", source_revision=1,
                       total_amount="99.99")
        partial["lines"][0].update(units_per_pack="49", unit_price="35", line_amount="69")
        partial["lines"].append({**partial["lines"][0], "sku": "B11-NO-SUCH-SKU", "line_amount": "70"})
        pending = submit(buyer, B2B, partial, "partial")
        observed["partial_issue_codes"] = sorted({issue["code"] for issue in pending["issues"]})
        assert set(observed["partial_issue_codes"]) == {
            "unknown_sku", "partial_match", "packaging_mismatch", "price_mismatch",
            "line_amount_mismatch", "total_amount_mismatch",
        }
        pending_path = f"/orders/{pending['order_id']}"
        order = get(admin, pending_path)
        assert order["order_state"] == "pending_review" and order["lines"][1]["item_id"] is None
        expect(admin, "POST", f"{pending_path}/review", 409, "ORDER_INTAKE_ISSUES",
               payload=commerce.BODY, key=f"{run_key}-issue-review")
        assert submit(buyer, B2B, partial, "partial") == pending
        cases.append("partial and amount discrepancies persist for manual review")
        observed["revision_quote_delta"] = {"earlier": old_line["quote"]["unit_price"],
                                             "revised": new_line["quote"]["unit_price"], "currency": "CNY"}
    finally:
        for doctype, name in reversed(temporary):
            admin.request("DELETE", ERPNextAPI.resource_path(doctype, name))

    after = commerce.native_counts(admin)
    deltas = {doctype: after[doctype] - count for doctype, count in before.items()}
    assert not any(deltas.values()), deltas
    cases.append("no native sales, delivery, payment, stock ledger or general ledger records created")
    return {"case_count": len(cases), "cases": cases, "observed": observed,
            "native_count_deltas": deltas, "differences": []}


if __name__ == "__main__":
    print(json.dumps(verify(), ensure_ascii=False))
