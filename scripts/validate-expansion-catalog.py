#!/usr/bin/env python3
"""Verify checkout eligibility and publication controls on the isolated ERPNext site."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from importlib import import_module
import json
import os
from urllib.parse import urlparse
from uuid import uuid4

from phase0_api import ERPNextAPI, validate_disposable_url

commerce = import_module("validate-expansion-commerce")
FIXTURE, expect, get = commerce.FIXTURE, commerce.expect, commerce.get
CATALOG = "/channels/synthetic-b2b/catalog"
SKU = "SYN-SCREW-BOX"
DETAIL = f"{CATALOG}/{SKU}"
MAPPINGS = "/channels/synthetic-b2b/mappings"
MAPPING = f"{MAPPINGS}/{SKU}"
PUBLICATION = "/channels/synthetic-b2b/publication"
MAIN, SECONDARY = FIXTURE["warehouse_ids"]
RESERVED = ["reserved_qty", "reserved_stock", "reserved_qty_for_production",
            "reserved_qty_for_sub_contract", "reserved_qty_for_production_plan"]
MAPPING_FIELDS = ("item_id", "variant_id", "sales_uom", "stock_uom", "units_per_pack",
                  "minimum_quantity", "enabled")


def verify():
    base = validate_disposable_url(os.environ["PHASE0_BASE_URL"])
    assert urlparse(base).port != 8080
    admin, sales = ERPNextAPI(base), ERPNextAPI(base)
    admin.login("Administrator", os.environ.get("PHASE0_PASSWORD", "admin"))
    sales.login("p0.sales@example.invalid", os.environ.get("PHASE0_ROLE_PASSWORD", "p0-local-only"))
    before = commerce.native_counts(admin)
    temporary = []
    mappings = get(admin, MAPPINGS)
    assert mappings["policy"] == {"price_list": "Standard Selling", "currency": "CNY", "buffer_stock_qty": "1"}
    original = next(row for row in mappings["mappings"] if row["sku"] == SKU)
    original_mapping = {field: original[field] for field in MAPPING_FIELDS}
    original_mapping["enabled"] = bool(original_mapping["enabled"])
    original_mapping["create"] = False
    run_key = f"b10-{uuid4().hex}"
    restored_mapping = restored_channel = False
    cases = []
    snapshots = {}

    def write(path, body, key, status=200, code=None, api=admin):
        return expect(api, "POST", path, status, code, payload=body, key=f"{run_key}-{key}")

    try:
        expect(ERPNextAPI(base), "GET", CATALOG, 401, "UNAUTHORIZED")
        expect(sales, "GET", CATALOG, 403, "COMMERCE_FORBIDDEN")
        write(PUBLICATION, {"enabled": False}, "sales-denied", 403, "COMMERCE_FORBIDDEN", sales)
        write(MAPPING, {**original_mapping, "create": True}, "duplicate", 409, "SKU_ALREADY_EXISTS")
        write(MAPPING, {**original_mapping, "units_per_pack": "49.999"}, "wrong-pack",
              422, "INVALID_NATIVE_SKU")
        # Fixed key and disabled audit SKU give the same create result on every rerun.
        external = "/channels/synthetic-external/mappings"
        test_sku = f"{external}/SYN-B10-VALIDATION"
        create = {**original_mapping, "create": True, "enabled": False}
        first = expect(admin, "POST", test_sku, 200, payload=create, key="batch-10-fixture-create-v1")
        again = expect(admin, "POST", test_sku, 200, payload=create, key="batch-10-fixture-create-v1")
        assert first == again
        assert SKU in {row["sku"] for row in get(admin, external)["mappings"]}
        assert "SYN-B10-VALIDATION" not in {row["sku"] for row in get(admin, MAPPINGS)["mappings"]}
        cases.append("staff mapping list, permission, native pack validation, channel-scoped uniqueness and create replay")

        buyers, prices = [], []
        for number, (username, customer) in enumerate(FIXTURE["customer_accounts"].items()):
            password = uuid4().hex + "b10!"
            user = admin.insert("User", {"email": username, "first_name": "Batch 10 Synthetic Buyer",
                                        "user_type": "Website User", "send_welcome_email": 0,
                                        "new_password": password, "enabled": 1})
            temporary.append(("User", user["name"]))
            buyers.append(commerce.login_website(base, username, password))
            rate = ("21.125", "29.375")[number]
            price = admin.insert("Item Price", {
                "price_list": "Standard Selling", "item_code": original["item_id"], "uom": "Box",
                "customer": customer, "price_list_rate": rate,
            })
            temporary.append(("Item Price", price["name"]))
            prices.append(price["name"])

        a, b = buyers
        for buyer in buyers:
            expect(buyer, "GET", "/channels/synthetic-external/catalog", 404, "CATALOG_NOT_FOUND")
            expect(buyer, "GET", MAPPINGS, 403, "COMMERCE_FORBIDDEN")
            for scope in ("customer_id", "warehouse_id", "price_list"):
                expect(buyer, "GET", f"{DETAIL}?{scope}=forged", 400, "INVALID_COMMERCE_QUERY")
        expect(a, "GET", f"{DETAIL}?quantity=1.5", 422, "INVALID_CATALOG_QUANTITY")
        expect(a, "GET", f"{DETAIL}?quantity=2&quantity=3", 400, "INVALID_COMMERCE_QUERY")
        assert [row["sku"] for row in get(a, f"{CATALOG}?limit=1")["items"]] == [SKU]

        a_result = get(a, DETAIL)
        b_result = get(b, DETAIL)
        assert a_result["price"]["unit_price"] == "21.125" and b_result["price"]["unit_price"] == "29.375", (
            a_result["price"], b_result["price"])
        for result in (a_result, b_result):
            assert result["price"]["currency"] == "CNY" and result["price"]["source"] == "party_price"
            assert not any(field in json.dumps(result) for field in (
                "valuation_rate", "stock_value", "last_purchase_rate", "minimumSale",
                "customer_id", "warehouse_id", "item_id", "referenceDoc", "candidates"))
        cases.append("buyer-specific published price, disabled scope overrides, and cost/native-field isolation")
        admin.update("Item Price", prices[0], {
            "valid_from": (date.today() - timedelta(days=10)).isoformat(),
            "valid_upto": (date.today() - timedelta(days=2)).isoformat(),
        })
        fallback = get(a, DETAIL)["price"]
        assert (fallback["source"], fallback["unit_price"], fallback["uom"]) == ("tier_price", "32.5", "Box")
        assert get(b, DETAIL)["price"] == b_result["price"]
        cases.append("expired customer price falls back to the channel tier at the exact stock-to-pack conversion")

        bins = admin.list_docs("Bin", ["actual_qty", "warehouse", *RESERVED], [
            ["company", "=", FIXTURE["company_id"]], ["item_code", "=", original["item_id"]],
        ])
        main_bin = next(row for row in bins if row["warehouse"] == MAIN)
        expected = max(Decimal(0), Decimal(str(main_bin["actual_qty"])) - Decimal(1) -
                       sum(max(Decimal(0), Decimal(str(main_bin[field]))) for field in RESERVED)) // Decimal(50)
        snapshot = a_result["availability"]
        assert Decimal(snapshot["max_quantity"]) == expected and a_result["orderable"]
        assert snapshot["source"] == "ERPNext Bin" and snapshot["source_updated_at"]
        assert datetime.fromisoformat(snapshot["expires_at"]) - datetime.fromisoformat(
            snapshot["observed_at"]) == timedelta(seconds=60)
        if not any(row["warehouse"] == SECONDARY for row in bins):
            assert b_result["availability"]["status"] == "unknown" and not b_result["orderable"]
        else:
            assert b_result["availability"]["observed_at"]
        oversize = get(a, f"{DETAIL}?quantity={expected + 1}")
        assert not oversize["orderable"] and oversize["availability"]["status"] == "out_of_stock"
        under_minimum = get(a, f"{DETAIL}?quantity=1")
        assert not under_minimum["orderable"] and under_minimum["reason"] == "below_minimum"
        repeated = get(a, DETAIL)
        assert repeated["availability"]["max_quantity"] == snapshot["max_quantity"]
        snapshots.update(buyer_a=snapshot, buyer_b=b_result["availability"],
                         insufficient=oversize["availability"], expected_main_max=str(expected))
        cases.append("authorized Bin read, exact pack floor and buffer, timestamps, cross-warehouse isolation and MOQ")

        grant = admin.insert("User Permission", {
            "user": next(iter(FIXTURE["customer_accounts"])), "allow": "Warehouse", "for_value": SECONDARY,
            "apply_to_all_doctypes": 1, "hide_descendants": 1,
        })
        try:
            expect(a, "GET", DETAIL, 404, "CATALOG_NOT_FOUND")
        finally:
            admin.request("DELETE", ERPNextAPI.resource_path("User Permission", grant["name"]))
        assert get(a, DETAIL)["orderable"]
        cases.append("same session loses access after warehouse permission changes")

        restored_mapping = True
        off = {**original_mapping, "enabled": False}
        receipt = write(MAPPING, off, "withdraw")
        assert write(MAPPING, off, "withdraw") == receipt
        write(MAPPING, original_mapping, "withdraw", 409, "IDEMPOTENCY_CONFLICT")
        assert not get(a, CATALOG)["items"]
        withdrawn = get(a, DETAIL)
        assert not withdrawn["orderable"] and withdrawn["availability"]["status"] == "not_for_sale"
        assert withdrawn["price"] is None
        snapshots["withdrawn"] = withdrawn["availability"]
        write(MAPPING, original_mapping, "restore-mapping")
        restored_mapping = False
        restored_channel = True
        write(PUBLICATION, {"enabled": False}, "disable-channel")
        assert get(a, CATALOG) == {"enabled": False, "items": [], "next_after": None}
        assert get(a, DETAIL)["availability"]["status"] == "not_for_sale"
        write(PUBLICATION, {"enabled": mappings["enabled"]}, "restore-channel")
        restored_channel = False
        assert get(a, DETAIL)["orderable"]
        cases.append("SKU withdrawal, channel disable/enable, stale replay conflict and immediate restoration")
    finally:
        if restored_mapping:
            write(MAPPING, original_mapping, "restore-mapping")
        if restored_channel:
            write(PUBLICATION, {"enabled": mappings["enabled"]}, "restore-channel")
        for doctype, name in reversed(temporary):
            admin.request("DELETE", ERPNextAPI.resource_path(doctype, name))

    after = commerce.native_counts(admin)
    deltas = {doctype: after[doctype] - count for doctype, count in before.items()}
    assert not any(deltas.values()), deltas
    cases.append("native sales, delivery, payment, stock and accounting record counts unchanged")
    return {"case_count": len(cases), "cases": cases, "snapshots": snapshots,
            "price_comparison": {"customer_a": a_result["price"], "customer_b": b_result["price"],
                                 "expired_customer_a_fallback": fallback},
            "native_count_deltas": deltas, "differences": []}


if __name__ == "__main__":
    print(json.dumps(verify(), ensure_ascii=False))
