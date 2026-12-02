"""Offline evaluation of synthetic channel SKU mappings and publication prices."""

from datetime import date
from decimal import Decimal

from .catalog import decimal, exact, quantity


RULE_VERSION = "channel-sku-quote/1.0.0"
PRICE_PRIORITY = {"party_price": 200, "tier_price": 100}


def active(rule, on_date):
    start, end = rule.get("valid_from"), rule.get("valid_upto")
    return (not start or date.fromisoformat(start) <= on_date) and (
        not end or on_date <= date.fromisoformat(end)
    )


def sku_candidates(request, mappings, items, on_date):
    candidates, rejected = [], []
    for rule in mappings:
        if (rule["channel_id"], rule["sku"]) != (request["channel_id"], request["sku"]):
            continue
        if not rule["enabled"] or not active(rule, on_date):
            rejected.append({"rule_id": rule["rule_id"], "reason": "inactive_sku_rule"})
            continue
        item_id = rule["variant_id"] or rule["item_id"]
        item = items.get(item_id)
        units = {entry["uom"]: entry["conversion_factor"] for entry in item["uoms"]} if item else {}
        factor = decimal(rule["units_per_pack"])
        if (not item or (rule["variant_id"] and item.get("variant_of") != rule["item_id"])
                or item["has_variants"] or item["disabled"] or not item["is_stock_item"]
                or not item["is_sales_item"] or item["has_batch_no"] or item["has_serial_no"]):
            rejected.append({"rule_id": rule["rule_id"], "reason": "ineligible_item_or_variant"})
            continue
        if (item["stock_uom"] != rule["stock_uom"] or factor <= 0
                or rule["sales_uom"] != request["sales_uom"]
                or decimal(units.get(rule["sales_uom"], 0)) != factor
                or decimal(request["units_per_pack"]) != factor):
            rejected.append({"rule_id": rule["rule_id"], "reason": "packaging_mismatch"})
            continue
        candidates.append({
            "rule_id": rule["rule_id"], "priority": rule["priority"],
            "item_id": item_id, "sales_uom": rule["sales_uom"], "stock_uom": rule["stock_uom"],
            "units_per_pack": exact(factor), "minimum_quantity": rule["minimum_quantity"],
            "stock_quantity": exact(quantity(request["quantity"]) * factor),
            "reason": "Exact channel SKU, variant and stock conversion for the requested packaging",
        })
    return candidates, sorted(rejected, key=lambda row: row["rule_id"])


def price_candidates(request, match, policy, prices, on_date):
    sales_uom, stock_uom = match["sales_uom"], match["stock_uom"]
    candidates = []
    for row in prices:
        if (row["item_code"] != match["item_id"] or row["price_list"] != policy["price_list"]
                or row["currency"] != policy["currency"] or not row["selling"]
                or row["customer"] not in (None, request["customer"])
                or row["supplier"] or row["batch_no"] or row["packing_unit"] not in (0, 1)
                or row["uom"] not in (sales_uom, stock_uom) or not active(row, on_date)):
            continue
        source = "party_price" if row["customer"] else "tier_price"
        exact_uom = row["uom"] == sales_uom
        rate = decimal(row["price_list_rate"])
        candidates.append({
            "rule_id": row["name"], "priority": PRICE_PRIORITY[source] + int(exact_uom),
            "source": source, "price_list": policy["price_list"], "currency": policy["currency"],
            "input_uom": row["uom"], "uom": sales_uom,
            "unit_price": exact(rate if exact_uom else rate * decimal(match["units_per_pack"])),
            "valid_from": row["valid_from"], "valid_upto": row["valid_upto"],
            "reason": ("Customer price" if row["customer"] else "Channel price list tier")
                      + (" in the sales UOM" if exact_uom else " converted from the stock UOM"),
        })
    return candidates


def resolve(candidates, missing_reason, *, price=False):
    ordered = sorted(candidates, key=lambda row: (-row["priority"], row["rule_id"]))
    if not ordered:
        return {"selected": None, "reason": missing_reason, "candidates": ordered}
    if len(ordered) > 1 and ordered[0]["priority"] == ordered[1]["priority"]:
        return {"selected": None, "reason": "same_priority_ambiguity", "candidates": ordered}
    if price and Decimal(ordered[0]["unit_price"]) <= 0:
        return {"selected": None, "reason": "nonpositive_top_price", "candidates": ordered}
    return {"selected": ordered[0], "reason": ordered[0]["reason"], "candidates": ordered}


def evaluate(request, channel, mappings, items, policy, prices):
    """Evaluate fixture values only. Return ranked explanations and withhold ambiguous winners."""
    on_date = date.fromisoformat(request["on_date"])
    if channel["id"] != request["channel_id"] or not channel["enabled"]:
        mapping = resolve([], "channel_unavailable")
        return {"rule_version": RULE_VERSION, "mapping": {**mapping, "rejected": []},
                "quote": resolve([], "sku_not_resolved")}
    candidates, rejected = sku_candidates(request, mappings, items, on_date)
    mapping = {**resolve(candidates, "no_matching_sku_rule"), "rejected": rejected}
    selected = mapping["selected"]
    if selected is None:
        quote = resolve([], "sku_not_resolved")
    elif quantity(request["quantity"]) < quantity(selected["minimum_quantity"]):
        quote = resolve([], "below_minimum_quantity")
    else:
        quote = resolve(price_candidates(request, selected, policy, prices, on_date),
                        "no_eligible_price_rule", price=True)
    return {"rule_version": RULE_VERSION, "mapping": mapping, "quote": quote}
