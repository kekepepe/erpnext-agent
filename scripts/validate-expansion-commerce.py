#!/usr/bin/env python3
"""Exercise Batch 9 through the existing isolated site's versioned HTTP API."""

import json
import os
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request
from uuid import uuid4

from phase0_api import ERPNextAPI, validate_disposable_url


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((ROOT / "phase0/expansion/commerce.fixtures.json").read_text())
PREFIX = "/api/business/v1/commerce"
ORDER = "syn-order-b2b-a-r2"
REVIEW = f"/orders/{ORDER}/review"
BODY = {"state": "confirmed", "expected_version": 1}
KEY = "batch-9-synthetic-review-v1"


def request(api, method, path, *, payload=None, csrf=True, origin=None, key=None, extra_headers=None):
    headers = {"Accept": "application/json", **(extra_headers or {})}
    if csrf and api.csrf_token:
        headers["X-Frappe-CSRF-Token"] = api.csrf_token
    if key:
        headers["Idempotency-Key"] = key
    if origin:
        headers["Origin"] = origin
    data = None
    if payload is not None:
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{api.base_url}{PREFIX}{path}", data=data, headers=headers, method=method)
    try:
        with api.opener.open(req, timeout=30) as res:
            return res.status, json.load(res)
    except urllib.error.HTTPError as err:
        return err.code, json.load(err)


def get(api, path):
    status, response = request(api, "GET", path)
    assert status == 200, f"{path}: HTTP {status}, expected 200"
    return response["data"]


def expect(api, method, path, status, code=None, **kwargs):
    result, response = request(api, method, path, **kwargs)
    assert result == status, f"{method} {path}: HTTP {result}, expected {status}"
    if code:
        assert response.get("error", {}).get("code") == code, f"{method} {path}: expected {code}"
    return response


def get_order_rows(api, limit=50):
    rows, after = [], ""
    while True:
        page = get(api, f"/orders?after={after}&limit={limit}")
        rows.extend(page["orders"])
        if page["next_after"] is None:
            return rows
        assert page["next_after"] > after
        after = page["next_after"]


def get_order_ids(api):
    return {row["id"] for row in get_order_rows(api)}


def login_website(base, username, password):
    api = ERPNextAPI(base)
    data = urllib.parse.urlencode({"usr": username, "pwd": password}).encode()
    with api.opener.open(f"{base}/api/method/login", data=data, timeout=30) as response:
        assert json.load(response)["message"] == "No App"
    return api


def native_counts(admin):
    return {doctype: admin.call("frappe.client.get_count", {
        "doctype": doctype, "filters": {"company": FIXTURE["company_id"]},
    }) for doctype in ("Sales Order", "Delivery Note", "Payment Entry", "Stock Ledger Entry", "GL Entry")}


def verify():
    base = validate_disposable_url(os.environ["PHASE0_BASE_URL"])
    assert urllib.parse.urlparse(base).port != 8080
    role_password = os.environ.get("PHASE0_ROLE_PASSWORD", "p0-local-only")
    admin, sales, stock, purchase = (ERPNextAPI(base) for _ in range(4))
    admin.login("Administrator", os.environ.get("PHASE0_PASSWORD", "admin"))
    for api, user in ((sales, "sales"), (stock, "stock"), (purchase, "purchase")):
        api.login(f"p0.{user}@example.invalid", role_password)

    cases = []
    expect(ERPNextAPI(base), "GET", "/orders", 401, "UNAUTHORIZED")
    expect(admin, "GET", "/orders", 403, "COMMERCE_ORIGIN_FORBIDDEN", origin="http://other.synthetic.invalid")
    csrf_status, csrf_response = request(admin, "POST", REVIEW, payload=BODY, key=KEY, csrf=False)
    assert (csrf_status, csrf_response.get("exc_type")) == (400, "CSRFTokenError") or (
        csrf_status == 403 and csrf_response.get("error", {}).get("code") == "CSRF_REQUIRED"
    ), f"Unexpected missing-CSRF response: HTTP {csrf_status}"
    expect(purchase, "GET", "/orders", 403, "COMMERCE_FORBIDDEN")
    expect(sales, "POST", REVIEW, 403, "COMMERCE_FORBIDDEN", payload=BODY, key=KEY)
    cases.extend(("guest, cross-origin and missing CSRF rejected", "purchase has no read scope; sales cannot review"))

    channels = get(sales, "/channels")["channels"]
    assert {row["kind"] for row in channels} == {"internal_b2b", "mock_external"}
    order_rows = get_order_rows(sales)
    all_orders = {row["id"] for row in order_rows}
    assert {row["id"] for row in FIXTURE["channel_order"]} <= all_orders
    assert order_rows == get_order_rows(sales, limit=2)
    assert len(all_orders) == len(order_rows)
    cases.append("versioned routes, two channels and stable scoped pagination")

    stock_order = get(stock, f"/orders/{ORDER}")
    assert stock_order["fulfillment_state"] == "unfulfilled"
    assert not ({"payment_state", "total_amount", "currency", "customer_id"} & set(stock_order))
    assert "unit_price" not in stock_order["lines"][0]
    expect(stock, "GET", "/channels", 403, "COMMERCE_FORBIDDEN")
    cases.append("warehouse DTO removes commercial fields and channel administration")

    temporary = []
    company_grant = None
    try:
        main = FIXTURE["warehouse_ids"][0]
        found = admin.list_docs("User Permission", ["name"], [
            ["user", "=", "p0.stock@example.invalid"], ["allow", "=", "Warehouse"],
        ])
        assert not found, "Unexpected preexisting Batch 9 warehouse permissions"
        grant = admin.insert("User Permission", {
            "user": "p0.stock@example.invalid", "allow": "Warehouse", "for_value": main,
            "apply_to_all_doctypes": 1, "hide_descendants": 1,
        })
        temporary.append(("User Permission", grant["name"]))
        company_grants = admin.list_docs("User Permission", ["name", "for_value"], [
            ["user", "=", "p0.sales@example.invalid"], ["allow", "=", "Company"],
        ])
        assert len(company_grants) == 1 and company_grants[0]["for_value"] == FIXTURE["company_id"]
        company_grant = company_grants[0]
        admin.update("User Permission", company_grant["name"], {"for_value": "R1合成发布验证公司"})
        assert get_order_ids(stock) == {row["id"] for row in order_rows if row["warehouse_id"] == main}
        expect(stock, "GET", "/orders/syn-order-b2b-b", 404, "COMMERCE_ORDER_NOT_FOUND")
        expect(sales, "GET", "/orders", 403, "COMMERCE_FORBIDDEN")
        cases.append("native company/warehouse grant changes rechecked against existing sessions")

        expected_by_customer = ({"syn-order-b2b-a", ORDER}, {"syn-order-b2b-b"})
        accounts = list(FIXTURE["customer_accounts"]) + ["b9.unmapped@synthetic.invalid"]
        for username, expected in zip(accounts, (*expected_by_customer, None)):
            password = uuid4().hex + "a9!"
            assert admin.get_doc("User", username) is None, "Unexpected preexisting Batch 9 website identity"
            user = admin.insert("User", {
                "email": username, "first_name": "Batch 9 Synthetic Buyer", "user_type": "Website User",
                "send_welcome_email": 0, "new_password": password, "enabled": 1,
            })
            temporary.append(("User", user["name"]))
            buyer = login_website(base, username, password)
            if expected is None:
                expect(buyer, "GET", "/orders", 403, "COMMERCE_FORBIDDEN")
                continue
            owned = {row["id"] for row in order_rows
                     if row["channel_id"] == "synthetic-b2b"
                     and row["customer_id"] == FIXTURE["customer_accounts"][username]}
            assert expected <= owned and get_order_ids(buyer) == owned
            order = get(buyer, f"/orders/{sorted(expected)[0]}")
            assert order["currency"] == "CNY" and order["total_amount"] == "21.00"
            assert not ({"warehouse_id", "company_id", "customer_id"} & set(order))
            assert "item_id" not in order["lines"][0]
            for hidden in all_orders - owned:
                expect(buyer, "GET", f"/orders/{hidden}", 404, "COMMERCE_ORDER_NOT_FOUND")
            expect(buyer, "GET", "/channels", 403, "COMMERCE_FORBIDDEN")
            expect(buyer, "GET", "/orders?customer_id=forged", 400, "INVALID_COMMERCE_QUERY")
        cases.append("two native website sessions isolated by customer and channel; unmapped session denied")
    finally:
        if company_grant:
            admin.update("User Permission", company_grant["name"], {"for_value": company_grant["for_value"]})
        for doctype, name in reversed(temporary):
            admin.request("DELETE", ERPNextAPI.resource_path(doctype, name))

    before = native_counts(admin)
    expect(admin, "POST", "/orders/syn-order-b2b-a/review", 409, "SOURCE_REVISION_SUPERSEDED",
           payload=BODY, key=KEY)
    event = expect(admin, "POST", REVIEW, 200, payload=BODY, key=KEY)["data"]
    replay = expect(admin, "POST", REVIEW, 200, payload=BODY, key=KEY)["data"]
    assert replay == event and event["version"] == 2
    expect(admin, "POST", REVIEW, 409, "IDEMPOTENCY_CONFLICT", payload={**BODY, "state": "rejected"}, key=KEY)
    expect(admin, "POST", REVIEW, 409, "COMMERCE_VERSION_CONFLICT", payload=BODY, key=f"{KEY}-different")
    expect(admin, "POST", REVIEW, 422, "INVALID_COMMERCE_REVIEW",
           payload={**BODY, "state": "paid"}, key=f"{KEY}-different")
    order = get(admin, f"/orders/{ORDER}")
    assert [order[f"{axis}_state"] for axis in ("order", "payment", "fulfillment", "aftersales")] == [
        "confirmed", "unpaid", "unfulfilled", "none",
    ]
    after = native_counts(admin)
    counts = {doctype: after[doctype] - count for doctype, count in before.items()}
    assert set(counts.values()) == {0}, counts
    cases.extend(("existing fixture revision protected, review replay stable, stale version and payload rejected",
                  "review advances only order state; native transaction and ledger counts unchanged"))
    return {"cases": cases, "native_count_deltas": counts, "differences": []}


if __name__ == "__main__":
    print(json.dumps(verify(), ensure_ascii=False))
