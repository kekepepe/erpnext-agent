"""Read only the native fields required by an already scoped synthetic catalog."""

from datetime import datetime, timezone
from decimal import InvalidOperation
from zoneinfo import ZoneInfo

import frappe
from frappe.permissions import get_user_permissions
from frappe.utils import get_datetime, get_system_timezone, now_datetime, nowdate
from pymysql import InterfaceError, OperationalError
from redis.exceptions import RedisError

from hardware_erp.pricing_advisory import select_price_candidate

from .catalog import (RESERVATIONS, STOCK_SOURCE, availability, decimal, exact, get_catalog_inputs,
                      quantity, read_mappings, write_publication)
from .model import CommerceError, ID_PATTERN


NATIVE_UNAVAILABLE = (InterfaceError, OperationalError, OSError)
NATIVE_READ_ERRORS = (frappe.PermissionError, frappe.DoesNotExistError, frappe.ValidationError,
                      *NATIVE_UNAVAILABLE)


def utc():
    return datetime.now(timezone.utc)


def can_read_granted(permissions, doctype, target, for_doctype):
    grants = permissions.get(doctype, ())
    relevant = [grant for grant in grants if grant.get("applicable_for") in (None, "", for_doctype, doctype)]
    return not relevant or any(grant.get("doc") == target for grant in relevant)


def native_item(mapping, *, operator_check=False):
    item_id = mapping["variant_id"] or mapping["item_id"]
    if not mapping["item_id"].startswith("P0-") or not item_id.startswith("P0-"):
        return None
    item = frappe.get_doc("Item", item_id)
    if operator_check:
        item.check_permission("read")
    if mapping["variant_id"] and item.variant_of != mapping["item_id"]:
        return None
    if item.has_variants or (
        item.disabled or not item.is_stock_item or not item.is_sales_item
        or item.has_batch_no or item.has_serial_no or item.stock_uom != mapping["stock_uom"]
    ):
        return None
    uom = mapping["sales_uom"]
    factor = next((row.conversion_factor for row in item.uoms if row.uom == uom),
                  1 if uom == item.stock_uom else None)
    if factor is None or decimal(factor) != decimal(mapping["units_per_pack"]):
        return None
    return item


def check_native_mapping(mapping):
    try:
        item = native_item(mapping, operator_check=True)
    except (*NATIVE_READ_ERRORS, InvalidOperation):
        item = None
    if item is None:
        raise CommerceError(422, "INVALID_NATIVE_SKU", "商品、变体或包装换算与授权原生商品不符。")


def catalog_quote(item_id, mapping, policy, customer, permissions, today):
    price_list = policy["price_list"]
    if not (can_read_granted(permissions, "Price List", price_list, "Item Price")
            and can_read_granted(permissions, "Customer", customer, "Item Price")):
        return None
    if not frappe.db.exists("Price List", {
        "name": price_list, "selling": 1, "enabled": 1, "currency": policy["currency"],
    }):
        return None
    sales_unit, stock_unit = mapping["sales_uom"], mapping["stock_uom"]
    candidates = {}
    for source, party_filter in (("party_price", ["=", customer]), ("tier_price", ["is", "not set"])):
        for unit in dict.fromkeys((sales_unit, stock_unit)):
            # Shared 1A priority vocabulary and sale price inputs, narrowed to publication prices.
            rows = frappe.get_all(
                "Item Price",
                filters={
                    "item_code": item_id, "selling": 1, "price_list": price_list, "currency": policy["currency"],
                    "uom": unit, "customer": party_filter, "supplier": ["is", "not set"],
                    "batch_no": ["is", "not set"], "packing_unit": ["in", [0, 1]],
                },
                fields=["price_list_rate", "valid_from", "valid_upto"],
                order_by="modified desc, name asc",
            )
            valid = [row for row in rows if
                     (not row.valid_from or str(row.valid_from) <= today)
                     and (not row.valid_upto or str(row.valid_upto) >= today)]
            if not valid:
                continue
            # Ambiguous active prices are held for review.
            if len(valid) != 1:
                return None
            row = valid[0]
            rate = decimal(row.price_list_rate)
            if rate <= 0:
                return None
            if unit != sales_unit:
                rate *= decimal(mapping["units_per_pack"])
            candidates[source] = {
                "source": source, "unit_price": exact(rate), "currency": policy["currency"],
                "uom": sales_unit, "valid_from": str(row.valid_from) if row.valid_from else None,
                "valid_upto": str(row.valid_upto) if row.valid_upto else None,
            }
            break
        if source in candidates:
            break
    selected, _ = select_price_candidate(candidates, ["party_price", "tier_price"])
    return selected if selected["source"] != "none" else None


def native_stock(item, company, warehouses, permissions):
    # Every warehouse must pass current authorization. Missing permissions never reuse observations.
    if not can_read_granted(permissions, "Item", item.name, "Bin") or any(
        not can_read_granted(permissions, "Company", company, "Bin")
        or not can_read_granted(permissions, "Warehouse", warehouse, "Bin")
        for warehouse in warehouses
    ):
        return [None]
    key = f"commerce:b10:last-bin-read:{company}:{item.name}:{warehouses!r}"
    observed = utc()
    try:
        authorized = frappe.get_all("Warehouse", filters={
            "name": ["in", warehouses], "company": company, "disabled": 0, "is_group": 0,
        }, pluck="name")
    except NATIVE_READ_ERRORS:
        return [None]
    if set(authorized) != set(warehouses):
        return [None]

    scope = {"company": company, "item_code": item.name, "warehouse": ["in", warehouses]}
    try:
        rows = frappe.get_all(
            "Bin", filters=scope,
            fields=["warehouse", "stock_uom", "actual_qty", "modified", *RESERVATIONS],
            limit_page_length=len(warehouses) + 1,
        )
        if frappe.db.exists("Stock Ledger Entry", {
            **scope, "is_cancelled": 0, "posting_datetime": [">", now_datetime()],
        }):
            # Bin can already contain future postings. Hold the SKU for review.
            return [None]
    except NATIVE_READ_ERRORS:
        rows = []
    by_warehouse = {row.warehouse: row for row in rows if row.stock_uom == item.stock_uom}
    if len(rows) != len(warehouses) or set(by_warehouse) != set(warehouses):
        try:
            last = frappe.cache.get_value(key)
        except (RedisError, OSError):
            last = None
        return [{"observed_at": last, "row": None}] if last else [None]
    try:
        frappe.cache.set_value(key, observed, expires_in_sec=86400)
    except (RedisError, OSError):
        pass
    site_timezone = ZoneInfo(get_system_timezone())
    return [{
        "observed_at": observed,
        "row": by_warehouse[warehouse],
        "source_updated_at": get_datetime(by_warehouse[warehouse].modified).replace(
            tzinfo=site_timezone).astimezone(timezone.utc).isoformat(),
    } for warehouse in warehouses]


def catalog_row(channel, mapping, policy, warehouses, access, permissions, requested=None):
    sku = mapping["sku"]
    unavailable = {
        "sku": sku, "orderable": False, "reason": "not_for_sale", "price": None,
        "availability": {"status": "not_for_sale", "source": STOCK_SOURCE, "max_quantity": None,
                         "observed_at": None, "source_updated_at": None, "expires_at": None},
    }
    if not channel["enabled"] or not mapping["enabled"] or not policy:
        return unavailable
    try:
        minimum = quantity(mapping["minimum_quantity"])
        buffer = decimal(policy["buffer_stock_qty"])
        if buffer < 0 or decimal(mapping["units_per_pack"]) <= 0 or not can_read_granted(
            permissions, "Item", mapping["variant_id"] or mapping["item_id"], "Item Price"
        ):
            return unavailable
        item = native_item(mapping)
        if item is None:
            return unavailable
        customer = access.customers[0]
        if not frappe.db.exists("Customer", {"name": customer, "disabled": 0}):
            return unavailable
    except NATIVE_UNAVAILABLE:
        unavailable["reason"] = "unknown"
        unavailable["availability"]["status"] = "unknown"
        return unavailable
    except (frappe.PermissionError, frappe.DoesNotExistError, frappe.ValidationError,
            InvalidOperation, CommerceError):
        return unavailable

    try:
        price = catalog_quote(item.name, mapping, policy, customer, permissions, nowdate())
    except (*NATIVE_READ_ERRORS, InvalidOperation):
        price = None

    requested = requested if requested is not None else minimum
    try:
        observations = native_stock(item, access.company, warehouses, permissions)
    except NATIVE_READ_ERRORS:
        observations = [None]
    snapshot = availability(mapping, buffer, max(minimum, requested),
                            observations, utc())
    orderable = snapshot["status"] == "available" and requested >= minimum and price is not None
    return {
        "sku": sku, "label": item.item_name,
        "sales_uom": mapping["sales_uom"], "stock_uom": mapping["stock_uom"],
        "units_per_pack": mapping["units_per_pack"], "minimum_quantity": exact(minimum),
        "requested_quantity": exact(requested), "orderable": orderable,
        "reason": ("below_minimum" if requested < minimum else
                   snapshot["status"] if snapshot["status"] != "available" else
                   "price_unavailable" if price is None else None),
        "price": price, "availability": snapshot,
    }


def dispatch_catalog(store, access, method, parts, args, read_body):
    invalid = CommerceError(400, "INVALID_COMMERCE_QUERY", "目录查询参数无效。")
    _, channel_id, operation, *tail = parts
    sku = tail[0] if tail else None
    if len(tail) > 1 or not ID_PATTERN.fullmatch(channel_id) or (tail and not ID_PATTERN.fullmatch(sku)):
        raise CommerceError(404, "NOT_FOUND", "找不到此功能。")
    if method == "POST" and ((operation == "publication" and sku is None) or
                             (operation == "mappings" and sku is not None)):
        if args:
            raise invalid
        return write_publication(store, access, channel_id, sku, read_body(),
                                 frappe.get_request_header("Idempotency-Key"), check_native_mapping)

    if method == "GET":
        if sku is None and operation in {"catalog", "mappings"}:
            after, limit = args.get("after", ""), args.get("limit", "25")
            if (set(args) - {"after", "limit"} or (after and not ID_PATTERN.fullmatch(after))
                    or limit not in {str(value) for value in range(1, 26)}
                    or any(len(args.getlist(key)) != 1 for key in args)):
                raise invalid
            if operation == "mappings":
                return read_mappings(store, access, channel_id, after, int(limit))
            scope = get_catalog_inputs(store, access, channel_id, after=after, limit=int(limit))
        elif sku is not None and operation == "catalog":
            if set(args) - {"quantity"} or len(args.getlist("quantity")) > 1:
                raise invalid
            scope = get_catalog_inputs(store, access, channel_id, sku=sku)
            requested = quantity(args["quantity"]) if "quantity" in args else None
        else:
            raise CommerceError(404, "NOT_FOUND", "找不到此功能。")
        channel, warehouses, policy, rows, cursor = scope
        permissions = get_user_permissions(access.actor) or {}
        if sku is not None:
            return catalog_row(channel, rows[0], policy, warehouses, access, permissions, requested)
        return {"enabled": bool(channel["enabled"]), "items": [
            catalog_row(channel, row, policy, warehouses, access, permissions) for row in rows
        ], "next_after": cursor}
    raise CommerceError(404, "NOT_FOUND", "找不到此功能。")
