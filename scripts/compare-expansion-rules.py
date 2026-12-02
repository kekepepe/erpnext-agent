#!/usr/bin/env python3
"""Compare the current read paths and the offline channel rule engine on identical fixtures."""

import argparse
from contextlib import closing
from copy import deepcopy
from hashlib import sha256
from importlib import import_module
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import ModuleType
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/hardware_erp"))

from hardware_erp.commerce import rule_experiment as experiment
from hardware_erp.commerce.catalog import exact, decimal
from hardware_erp.commerce.intake import evaluate_lines


FIXTURES = ("phase0/expansion/commerce.fixtures.json", "phase0/synthetic-data.json",
            "phase0/expansion/rule-experiment.fixtures.json")
CURRENT = ("hardware_erp.pricing_advisory", "hardware_erp.commerce.catalog_native")


class Row(dict):
    __getattr__ = dict.__getitem__

    def check_permission(self, permission):
        if permission != "read":
            raise ValueError(f"Fixture only supports read permission, got {permission}")


def fixture_modules(items, policy, prices, applied_rule):
    """Supply read-only dependencies at the Frappe/ERPNext data access boundary."""
    def get_doc(doctype, name):
        if doctype == "Item":
            item = items[name]
            return Row(item, name=name, uoms=[Row(unit) for unit in item["uoms"]])
        if doctype in ("Customer", "Company"):
            return Row(name=name)
        raise ValueError(f"Unexpected fixture document {doctype}")

    def filter_rows(doctype, filters, fields, order_by, limit_page_length=None):
        if doctype in ("Sales Order", "Sales Invoice"):
            return []
        if doctype != "Item Price" or order_by not in ("modified desc", "modified desc, name asc"):
            raise ValueError(f"Unexpected fixture query {doctype} {order_by}")
        terms = ([(key, *value) if isinstance(value, list) else (key, "=", value)
                  for key, value in filters.items()] if isinstance(filters, dict)
                 else [(key, op, value) for key, op, value in filters])
        tests = {"=": lambda actual, expected: actual == expected,
                 "is": lambda actual, expected: expected == "not set" and actual in (None, ""),
                 "in": lambda actual, expected: actual in expected}
        rows = sorted(prices, key=lambda row: row["name"])
        rows.sort(key=lambda row: row["modified"], reverse=True)
        found = [Row({key: row[key] for key in fields}) for row in rows
                 if all(tests[op](row[key], value) for key, op, value in terms)]
        return found[:limit_page_length]

    def price_list_exists(doctype, filters):
        if doctype != "Price List":
            raise ValueError(f"Unexpected fixture existence check {doctype}")
        return filters == {"name": policy["price_list"], "selling": 1,
                           "enabled": 1, "currency": policy["currency"]}

    def applied_rule_details(ctx):
        if not applied_rule:
            return {}
        if ctx["price_list"] != policy["price_list"] or ctx["item_code"] not in items:
            raise ValueError("Unexpected upstream pricing request")
        return {"pricing_rules": json.dumps([applied_rule["name"]]),
                "price_list_rate": applied_rule["rate"]}

    frappe = ModuleType("frappe")
    frappe.db = Row(exists=price_list_exists, get_value=lambda *args: applied_rule["name"])
    frappe.get_doc = get_doc
    frappe.get_list = frappe.get_all = filter_rows
    frappe.has_permission = lambda doctype, action: action == "read"
    frappe.whitelist = frappe.read_only = lambda **kwargs: lambda fn: fn
    for attr in ("PermissionError", "DoesNotExistError", "ValidationError"):
        setattr(frappe, attr, type(attr, (Exception,), {}))
    utils = ModuleType("frappe.utils")
    utils.get_datetime = utils.get_system_timezone = utils.now_datetime = utils.nowdate = None
    modules = {"frappe": frappe, "frappe.utils": utils, **{
        name: ModuleType(name) for name in (
            "frappe.permissions", "pymysql", "redis.exceptions", "erpnext.stock.get_item_details"
        )
    }}
    modules["frappe.permissions"].get_user_permissions = dict
    modules["pymysql"].InterfaceError = type("InterfaceError", (Exception,), {})
    modules["pymysql"].OperationalError = type("OperationalError", (Exception,), {})
    modules["redis.exceptions"].RedisError = type("RedisError", (Exception,), {})
    modules["erpnext.stock.get_item_details"].get_item_details = applied_rule_details
    return modules


def existing(request, channel, mapping, items, policy, prices, applied_rule):
    # The current SKU table stores one mapping per channel/SKU; challenger rules exist only offline.
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE sku_mapping (channel_id, sku, item_id, variant_id,
                    sales_uom, stock_uom, units_per_pack, minimum_quantity, enabled,
                    PRIMARY KEY(channel_id, sku))""")
        fields = ("channel_id", "sku", "item_id", "variant_id", "sales_uom",
                  "stock_uom", "units_per_pack", "minimum_quantity", "enabled")
        if mapping:
            db.execute("INSERT INTO sku_mapping VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       tuple(mapping[key] for key in fields))
        db.execute("PRAGMA query_only = ON")
        db.set_authorizer(lambda action, *_: sqlite3.SQLITE_OK
                          if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ)
                          else sqlite3.SQLITE_DENY)
        with patch.dict(sys.modules, fixture_modules(items, policy, prices, applied_rule)):
            advisory, catalog = (import_module(name) for name in CURRENT)

            def snapshot(channel, row, policy, warehouse, requested):
                item = catalog.native_item(row) if channel["enabled"] and row["enabled"] else None
                price = (catalog.catalog_quote(item.name, row, policy, request["customer"], {},
                                               request["on_date"]) if item else None)
                # Intake needs a stock flag to produce its SKU/package issues. Stock is outside this comparison.
                return {"label": item.name if item else row["sku"], "price": price,
                        "availability": {"status": "available" if item else "not_for_sale"}}

            line = {key: request[key] for key in ("sku", "quantity", "sales_uom", "units_per_pack")}
            body = {"lines": [{**line, "unit_price": "0", "line_amount": "0"}], "total_amount": "0"}
            lines, raw_issues = evaluate_lines(db, channel, policy, None, body, snapshot)
            matched, published, _, _ = lines[0]
            issues = [issue["code"] for issue in raw_issues if issue["code"] != "price_mismatch"]
            item_id = matched["variant_id"] or matched["item_id"]
            matched = None if {"unknown_sku", "packaging_mismatch", "not_for_sale"}.intersection(issues) else {
                "item_id": item_id, "sales_uom": matched["sales_uom"], "stock_uom": matched["stock_uom"],
                "units_per_pack": exact(decimal(matched["units_per_pack"])),
                "stock_quantity": exact(decimal(request["quantity"]) * decimal(matched["units_per_pack"])),
            }
            if matched:
                advice = advisory.resolve_price_advisory(
                    kind="sales", company_id=channel["company_id"], partner_id=request["customer"],
                    product_id=item_id, posting_date=request["on_date"], quantity=request["quantity"],
                    uom=request["sales_uom"], price_list=policy["price_list"],
                )
            else:
                advice = None
    return {"mapping": matched, "published_quote": published, "advisory": advice, "intake_issues": issues}


def price_row(name, rate, mapping, policy, **updates):
    return dict(name=name, item_code=mapping["item_id"], price_list=policy["price_list"],
                currency=policy["currency"], uom=mapping["sales_uom"], selling=1,
                customer=None, supplier=None, batch_no=None, packing_unit=0,
                valid_from=None, valid_upto=None, modified="2026-12-01",
                price_list_rate=rate) | updates


def scenarios(commerce, master, fixture):
    channel_id, sku = fixture["channel_id"], fixture["sku"]
    channels = {row["id"]: row for row in commerce["channel"]}
    policies = {row["channel_id"]: row for row in commerce["catalog_policy"]}
    mappings = {(row["channel_id"], row["sku"]): dict(row, rule_id="published:" + row["channel_id"],
                                                       priority=100)
                for row in commerce["sku_mapping"]}
    mapping, policy = mappings[channel_id, sku], policies[channel_id]
    master_item = next(row for row in master["items"] if row["item_code"] == mapping["item_id"])
    items = {mapping["item_id"]: dict(uoms=master_item["uoms"], stock_uom="Piece",
                                     variant_of=None, has_variants=0, disabled=0, is_stock_item=1,
                                     is_sales_item=1, has_batch_no=0, has_serial_no=0)}
    customer_a, customer_b = commerce["customer_accounts"].values()
    rate_a, rate_b = fixture["party_rates"]
    date = fixture["on_date"]
    party_a = price_row("b10-customer-a", rate_a, mapping, policy, customer=customer_a)
    party_b = price_row("b10-customer-b", rate_b, mapping, policy, customer=customer_b)
    tier = price_row("p0-standard-stock", str(master_item["selling_price"]), mapping, policy,
                     uom=mapping["stock_uom"])
    exact_tier = price_row("experiment-exact-tier", "31", mapping, policy)
    alt = fixture["alternate_tier"]
    alt_tier = price_row("experiment-alternate-tier", alt["stock_unit_rate"], mapping, policy,
                         price_list=alt["price_list"], uom=mapping["stock_uom"])
    prices = [party_a, party_b, tier, alt_tier]
    base = dict(channel_id=channel_id, sku=sku, sales_uom=mapping["sales_uom"],
                units_per_pack=mapping["units_per_pack"], quantity=mapping["minimum_quantity"],
                customer=customer_a, on_date=date)

    def case(name, winner, advisory, *, rows=None, request=None, price_list=None, extra=(), rule=None, channel_enabled=True,
             mapping_reason=None, price_reason=None, rank=(), differences=None):
        request = base | (request or {})
        channel = dict(channels[request["channel_id"]], enabled=channel_enabled)
        channel_policy = policies[channel["id"]]
        if price_list:
            channel_policy = dict(channel_policy, price_list=price_list)
        canonical = mappings.get((channel["id"], request["sku"]))
        challengers = ([canonical] if canonical else []) + list(extra)
        return dict(name=name, request=request, prices=prices if rows is None else rows,
                    channel=channel, policy=channel_policy, canonical=canonical,
                    mappings=challengers, items=items, applied_rule=rule,
                    expected=dict(winner=winner, advisory=advisory, ranked_prices=list(rank),
                                  mapping_reason=mapping_reason, quote_reason=price_reason),
                    allowed_differences=differences or {})

    party_gap = "The 1A advisory requires the requested UOM or an unset UOM on Item Price. Channel quotes convert the configured stock UOM into one sales pack."
    return [
        case("customer_a_before_tier", ["party_price", rate_a], ["party_price", rate_a],
             rank=("b10-customer-a", "p0-standard-stock")),
        case("customer_b_before_tier", ["party_price", rate_b], ["party_price", rate_b],
             request={"customer": customer_b}, rank=("b10-customer-b", "p0-standard-stock")),
        case("alternate_selected_tier", ["tier_price", "28.75"], None, price_list=alt["price_list"],
             rank=("experiment-alternate-tier",), differences={"advisory_quote": party_gap}),
        case("expiry_falls_back_to_stock_tier", ["tier_price", fixture["accepted_standard_fallback"]], None,
             rows=[party_a | {"valid_upto": "2026-12-01"}, party_b, tier],
             rank=("p0-standard-stock",), differences={"advisory_quote": party_gap}),
        case("inclusive_validity_and_future_price", ["party_price", rate_a], ["party_price", rate_a],
             rows=[party_a | {"valid_from": date, "valid_upto": date}, tier,
                   party_a | {"name": "future", "valid_from": "2026-12-03"}],
             rank=("b10-customer-a", "p0-standard-stock")),
        case("prefer_exact_sales_uom_inside_tier", ["tier_price", "31"], ["tier_price", "31"],
             rows=[tier, exact_tier], rank=("experiment-exact-tier", "p0-standard-stock")),
        case("party_stock_uom_precedes_exact_tier", ["party_price", "30"], ["tier_price", "31"],
             rows=[party_a | {"uom": mapping["stock_uom"], "price_list_rate": "0.6"}, exact_tier],
             rank=("b10-customer-a", "experiment-exact-tier"), differences={"advisory_quote": party_gap}),
        case("no_price_rule", None, None, rows=[party_b, alt_tier], price_reason="no_eligible_price_rule"),
        case("same_priority_prices_hold", None, ["party_price", "22"], rows=[
             party_a, tier, party_a | {"name": "duplicate", "price_list_rate": "22", "modified": date}],
             price_reason="same_priority_ambiguity", rank=("b10-customer-a", "duplicate", "p0-standard-stock"),
             differences={"advisory_quote": "1A takes the most recently modified matching row. Both channel publication and the experiment hold the quote when active prices tie at the best priority."}),
        case("advisory_rule_excluded_from_channel_quote", ["party_price", rate_a], ["pricing_rule", "19"],
             rule={"name": "synthetic-native-rule", "rate": "19"}, rank=("b10-customer-a", "p0-standard-stock"),
             differences={"advisory_quote": "1A prefers an applied ERPNext Pricing Rule. Channel candidates are limited to Item Price rows on the configured publication price list."}),
        case("disabled_channel", None, None, channel_enabled=False, mapping_reason="channel_unavailable"),
        case("missing_sku", None, None, request={"sku": "SYN-MISSING"}, mapping_reason="no_matching_sku_rule"),
        case("incorrect_pack_factor", None, None, request={"units_per_pack": "49"}, mapping_reason="no_matching_sku_rule",
             differences={"published_quote": "The catalog still quotes its configured Box. The experiment suppresses the quote for a request whose packaging fails the SKU match."}),
        case("below_minimum", None, ["party_price", rate_a], request={"quantity": "1"},
             price_reason="below_minimum_quantity",
             differences={
                 "published_quote": "The current catalog still displays the price below the minimum and marks the quantity ineligible. The experiment withholds the quote at that quantity.",
                 "advisory_quote": "1A is a transaction price suggestion and has no channel minimum-order guard.",
             }),
        case("same_priority_sku_rules_hold", None, ["party_price", rate_a],
             extra=(dict(mapping, rule_id="challenger-equal"),), mapping_reason="same_priority_ambiguity",
             differences={
                 "mapping": "The current channel/SKU key admits one canonical mapping. The experiment holds both eligible same-priority rules for review.",
                 "published_quote": "The current catalog can price the canonical mapping. The experiment has no unique mapping to price.",
                 "advisory_quote": "1A suggests a price for the canonical item; the experiment has no unique SKU mapping to price.",
             }),
        case("higher_priority_mapping_wins_over_lower_and_expired", ["party_price", rate_a], ["party_price", rate_a],
             extra=(dict(mapping, rule_id="challenger-lower", priority=10),
                    dict(mapping, rule_id="challenger-expired", priority=1000, valid_upto="2026-12-01")),
             rank=("b10-customer-a", "p0-standard-stock")),
        case("same_sku_in_other_channel", ["party_price", rate_a], ["party_price", rate_a],
             request={"channel_id": "synthetic-external"}, rank=("b10-customer-a", "p0-standard-stock")),
    ]


def quote_key(quote, rate_field):
    if not quote or quote["source"] == "none":
        return None
    return [quote["source"], exact(decimal(quote[rate_field]))]


def run_comparison(commerce, master, fixture):
    checked_cases = []
    for case in scenarios(commerce, master, fixture):
        request, mapping, prices, items, policy = (case[key] for key in
                                                    ("request", "canonical", "prices", "items", "policy"))
        input_copy = deepcopy(case)
        current = existing(request, case["channel"], mapping, items, policy, prices, case["applied_rule"])
        result = experiment.evaluate(request, case["channel"], case["mappings"], items, policy, prices)
        reordered = experiment.evaluate(request, case["channel"], reversed(case["mappings"]),
                                        items, policy, reversed(prices))
        expected = case["expected"]
        allowed = case["allowed_differences"]
        selected_quote = result["quote"]["selected"]
        published_quote = current["published_quote"]
        rate = quote_key(selected_quote, "unit_price")
        published = quote_key(published_quote, "unit_price")
        advisory = quote_key(current["advisory"]["selected"], "rate") if current["advisory"] else None
        selected_mapping = result["mapping"]["selected"]
        comparable_mapping = {key: selected_mapping[key] for key in
                              ("item_id", "sales_uom", "stock_uom", "units_per_pack", "stock_quantity")
                              } if selected_mapping else None
        actual = {"mapping": current["mapping"], "published_quote": published, "advisory_quote": advisory}
        proposed = {"mapping": comparable_mapping, "published_quote": rate, "advisory_quote": rate}
        differences = [
            {"field": field, "current": value, "experiment": proposed[field],
             "classification": "expected" if field in allowed else "regression",
             "reason": allowed.get(field, "Output changed without a fixture expectation")}
            for field, value in actual.items() if value != proposed[field]
        ]
        assertions = {
            "fixture_values_unchanged": input_copy == case,
            "order_independent": result == reordered,
            "selected_mapping": (selected_mapping["rule_id"] if selected_mapping else None) ==
            (None if expected["mapping_reason"] else mapping["rule_id"]),
            "selected_quote": rate == expected["winner"],
            "current_publication": published == (
                ["party_price", fixture["party_rates"][0]] if "published_quote" in allowed else expected["winner"]
            ),
            "current_advisory": advisory == expected["advisory"],
            "publication_metadata": not (selected_quote and published_quote) or all(
                selected_quote[key] == published_quote[key]
                for key in ("currency", "uom", "valid_from", "valid_upto")
            ),
            "ranked_prices": [c["rule_id"] for c in result["quote"]["candidates"]] == expected["ranked_prices"],
            "mapping_reason": not expected["mapping_reason"] or result["mapping"]["reason"] == expected["mapping_reason"],
            "quote_reason": not expected["quote_reason"] or result["quote"]["reason"] == expected["quote_reason"],
            "candidate_reasons": all(candidate["reason"] for key in ("mapping", "quote")
                                     for candidate in result[key]["candidates"]),
            "expected_difference_set": {d["field"] for d in differences} == set(allowed),
        }
        if case["name"] == "incorrect_pack_factor":
            assertions["packaging_rejection"] = result["mapping"]["rejected"] == [
                {"rule_id": mapping["rule_id"], "reason": "packaging_mismatch"}]
        if case["name"] == "same_priority_sku_rules_hold":
            assertions["mapping_candidates"] = [c["rule_id"] for c in result["mapping"]["candidates"]] == [
                "challenger-equal", mapping["rule_id"]]
        if case["name"] == "higher_priority_mapping_wins_over_lower_and_expired":
            assertions["mapping_candidates"] = [c["rule_id"] for c in result["mapping"]["candidates"]] == [
                mapping["rule_id"], "challenger-lower"]
        checked_cases.append({"case": case["name"], "request": request, "price_list": policy["price_list"],
                              "currency": policy["currency"], "current": current,
                              "experiment": result, "expected": expected,
                              "differences": differences, "assertions": assertions})

    return {
        "rule_version": experiment.RULE_VERSION,
        "current_paths": ["commerce.intake.evaluate_lines", "commerce.catalog_native.native_item",
                          "commerce.catalog_native.catalog_quote", "pricing_advisory.resolve_price_advisory"],
        "comparison_boundary": {
            "erp_connections": 0, "erp_writes": 0, "persistent_database_connections": 0,
            "fixture_io": "Read-only Frappe and ERPNext dependencies; SELECT-only in-memory SKU fixture during evaluation",
            "enforcement": "Audit guard denies sockets, subprocesses and persistent database connections during comparison",
        },
        "cases": checked_cases,
        "summary": {
            "cases": len(checked_cases),
            "expected_differences": sum(d["classification"] == "expected" for c in checked_cases for d in c["differences"]),
            "unexpected_differences": sum(d["classification"] == "regression" for c in checked_cases for d in c["differences"]),
            "failed_cases": [c["case"] for c in checked_cases if not all(c["assertions"].values())],
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Atomically write JSON here instead of printing it")
    args = parser.parse_args()
    sources = {name: (ROOT / name).read_bytes() for name in FIXTURES}
    commerce, master, fixture = (json.loads(sources[name]) for name in FIXTURES)
    accepted_path = fixture["accepted_catalog_evidence"]
    sources[accepted_path] = (ROOT / accepted_path).read_bytes()
    accepted = json.loads(sources[accepted_path])
    if accepted["batch"] != 10 or accepted["gate"]["exit_code"] != 0:
        raise ValueError("A passing Batch 10 catalog fixture is required")
    accepted_rates = [
        (c.get("results") or {}).get("price_comparison") for c in accepted["checks"]
        if isinstance(c.get("results"), dict)
    ]
    comparison = next((row for row in accepted_rates if row), None)
    if not comparison:
        raise ValueError("Batch 10 price comparison evidence is missing")
    if [comparison[key]["unit_price"] for key in ("customer_a", "customer_b")] != fixture["party_rates"]:
        raise ValueError("Batch 16 customer rates differ from accepted Batch 10 evidence")
    fallback = comparison.get("expired_customer_a_fallback")
    if not fallback or fallback["unit_price"] != fixture["accepted_standard_fallback"]:
        raise ValueError("Batch 16 fallback differs from accepted Batch 10 evidence")

    def guard(event, values):
        if not comparing:
            return
        if (event.startswith(("socket.", "subprocess.", "os.exec", "os.posix_spawn", "os.system"))
                or event == "sqlite3.connect" and values[0] not in (":memory:", b":memory:")
                or event == "open" and values[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)):
            raise PermissionError(f"Offline rule comparison blocked {event}")

    comparing = True
    sys.dont_write_bytecode = True
    sys.addaudithook(guard)
    try:
        report = run_comparison(commerce, master, fixture)
    finally:
        comparing = False
    report["inputs"] = {name: sha256(contents).hexdigest() for name, contents in sources.items()}
    content = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=args.output.parent, delete=False) as handle:
            handle.write(content)
        os.chmod(handle.name, 0o644)
        os.replace(handle.name, args.output)
    else:
        print(content, end="")
    if report["summary"]["unexpected_differences"] or report["summary"]["failed_cases"]:
        print(json.dumps(report["summary"]), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
