"""Catalog publication, scoped mapping administration and exact sellable quantities."""

from datetime import timedelta
from decimal import Decimal, InvalidOperation
import json
import re

from .model import CommerceError, ID_PATTERN, utc_now


STOCK_TTL = timedelta(seconds=60)
STOCK_SOURCE = "ERPNext Bin"
MAPPING_FIELDS = ("item_id", "variant_id", "sales_uom", "stock_uom", "units_per_pack",
                  "minimum_quantity", "enabled")
RESERVATIONS = ("reserved_qty", "reserved_stock", "reserved_qty_for_production",
                "reserved_qty_for_sub_contract", "reserved_qty_for_production_plan")
QUANTITY = re.compile(r"[1-9][0-9]{0,8}")
DECIMAL_TEXT = re.compile(r"(?:0|[1-9][0-9]{0,8})(?:\.[0-9]{1,9})?")


def decimal(value):
    result = Decimal(str(value))
    if not result.is_finite():
        raise InvalidOperation
    return result


def exact(value):
    return format(value.normalize(), "f")


def quantity(value):
    if not isinstance(value, str) or not QUANTITY.fullmatch(value):
        raise CommerceError(422, "INVALID_CATALOG_QUANTITY", "数量须为正整数包装数。")
    return Decimal(value)


def validate_mapping(body):
    invalid = CommerceError(422, "INVALID_SKU_MAPPING", "SKU 映射的商品、单位、包装或起订量无效。")
    if set(body) != set(MAPPING_FIELDS) | {"create"} or any(
        type(body[field]) is not bool for field in ("enabled", "create")
    ):
        raise invalid
    for field in ("item_id", "variant_id", "sales_uom", "stock_uom"):
        value = body[field]
        if field == "variant_id" and value is None:
            continue
        if not isinstance(value, str) or not value.strip() or value != value.strip() or len(value) > 140:
            raise invalid
    factor = body["units_per_pack"]
    if not isinstance(factor, str) or not DECIMAL_TEXT.fullmatch(factor) or decimal(factor) <= 0:
        raise invalid
    quantity(body["minimum_quantity"])


def channel_scope(db, access, channel_id, *, catalog=False, editing=False):
    access.require_read()
    if catalog and access.role != "customer":
        raise CommerceError(403, "COMMERCE_FORBIDDEN", "目录报价仅向绑定的客户开放。")
    if not catalog:
        access.require_staff()
    channel = db.execute("SELECT * FROM channel WHERE id = ? AND company_id = ?",
                         (channel_id, access.company)).fetchone()
    missing = CommerceError(404, "CATALOG_NOT_FOUND", "渠道或商品不存在或超出授权范围。")
    if not channel or (catalog and channel["kind"] != "internal_b2b"):
        raise missing
    all_warehouses = {r[0] for r in db.execute(
        "SELECT warehouse_id FROM channel_warehouse WHERE channel_id = ? AND company_id = ?",
        (channel_id, access.company))}
    warehouses = all_warehouses.intersection(access.warehouses)
    if catalog:
        customer = access.customers[0]
        warehouses.intersection_update(r[0] for r in db.execute(
            """SELECT warehouse_id FROM catalog_customer_warehouse
               WHERE channel_id = ? AND company_id = ? AND customer_id = ?""",
            (channel_id, access.company, customer)))
    if not warehouses:
        raise missing
    if editing and (not access.can_review or not all_warehouses.issubset(warehouses)):
        raise CommerceError(403, "COMMERCE_FORBIDDEN", "修改目录需要管理权限及渠道全部仓库授权。")
    return dict(channel), tuple(sorted(warehouses))


def read_mappings(store, access, channel_id, after, limit):
    with store._transaction() as db:
        channel, _ = channel_scope(db, access, channel_id)
        rows, cursor = mapping_page(db, channel_id, after, limit, published=False)
        policy = db.execute("SELECT price_list, currency, buffer_stock_qty FROM catalog_policy "
                            "WHERE channel_id = ?", (channel_id,)).fetchone()
    return {"enabled": bool(channel["enabled"]), "mappings": rows,
            "policy": dict(policy) if policy else None, "next_after": cursor}


def mapping_page(db, channel_id, after, limit, *, published):
    rows = [dict(row) for row in db.execute(
        "SELECT * FROM sku_mapping WHERE channel_id = ? AND sku > ? AND (? = 0 OR enabled = 1) "
        "ORDER BY sku LIMIT ?", (channel_id, after, published, limit + 1))]
    return rows[:limit], rows[limit - 1]["sku"] if len(rows) > limit else None


def get_catalog_inputs(store, access, channel_id, *, sku=None, after="", limit=25):
    with store._transaction() as db:
        channel, warehouses = channel_scope(db, access, channel_id, catalog=True)
        policy = db.execute("SELECT * FROM catalog_policy WHERE channel_id = ?", (channel_id,)).fetchone()
        if sku is None:
            rows, cursor = mapping_page(db, channel_id, after, limit, published=True) if channel["enabled"] else ([], None)
        else:
            mapping = db.execute("SELECT * FROM sku_mapping WHERE channel_id = ? AND sku = ?",
                                 (channel_id, sku)).fetchone()
            if not mapping:
                raise CommerceError(404, "CATALOG_NOT_FOUND", "渠道或商品不存在或超出授权范围。")
            rows, cursor = [dict(mapping)], None
    return channel, warehouses, dict(policy) if policy else None, rows, cursor


def write_publication(store, access, channel_id, sku, body, key, check_item):
    if not isinstance(key, str) or not ID_PATTERN.fullmatch(key):
        raise CommerceError(400, "INVALID_IDEMPOTENCY_KEY", "需要有效的重试键。")
    request = json.dumps({"sku": sku, "body": body}, sort_keys=True, ensure_ascii=False)
    with store._transaction(write=True) as db:
        channel_scope(db, access, channel_id, editing=True)
        row = db.execute("SELECT request_body, response FROM catalog_operation "
                         "WHERE actor = ? AND channel_id = ? AND request_key = ?",
                         (access.actor, channel_id, key)).fetchone()
        if row:
            if row["request_body"] != request:
                raise CommerceError(409, "IDEMPOTENCY_CONFLICT", "重试键已用于其他请求。")
            return json.loads(row["response"])

        at = utc_now()
        if sku is None:
            if set(body) != {"enabled"} or type(body["enabled"]) is not bool:
                raise CommerceError(422, "INVALID_CHANNEL_PUBLICATION", "渠道启停值必须为布尔值。")
            db.execute("UPDATE channel SET enabled = ?, updated_at = ?, updated_by = ? WHERE id = ?",
                       (body["enabled"], at, access.actor, channel_id))
        else:
            existing = db.execute("SELECT * FROM sku_mapping WHERE channel_id = ? AND sku = ?",
                                (channel_id, sku)).fetchone()
            validate_mapping(body)
            if body["create"] and existing:
                raise CommerceError(409, "SKU_ALREADY_EXISTS", "此渠道已存在该 SKU。")
            if not body["create"] and not existing:
                raise CommerceError(404, "CATALOG_NOT_FOUND", "此渠道缺少该 SKU。")
            if body["create"] or body["enabled"] or any(
                existing[field] != body[field] for field in MAPPING_FIELDS if field != "enabled"
            ):
                check_item(body)
            db.execute("""INSERT INTO sku_mapping (channel_id, sku, item_id, variant_id, sales_uom, stock_uom,
                              units_per_pack, minimum_quantity, enabled, updated_at, updated_by)
                          VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                          ON CONFLICT (channel_id, sku) DO UPDATE SET
                              item_id = excluded.item_id, variant_id = excluded.variant_id,
                              sales_uom = excluded.sales_uom, stock_uom = excluded.stock_uom,
                              units_per_pack = excluded.units_per_pack, minimum_quantity = excluded.minimum_quantity,
                              enabled = excluded.enabled, updated_at = excluded.updated_at,
                              updated_by = excluded.updated_by""",
                       (channel_id, sku, *(body[field] for field in MAPPING_FIELDS), at, access.actor))
        result = {"channel_id": channel_id, "sku": sku, "enabled": body["enabled"], "updated_at": at}
        db.execute("INSERT INTO catalog_operation VALUES (?, ?, ?, ?, ?, ?)",
                   (access.actor, channel_id, key, request, json.dumps(result), at))
        return result


def availability(mapping, buffer, requested, observations, now):
    """Use a single warehouse per order line and round down independently by warehouse."""
    known = [obs for obs in observations if obs is not None]
    observed = min((obs["observed_at"] for obs in known), default=None)
    expiry = observed + STOCK_TTL if observed else None
    status, maximum = "unknown", None
    if expiry and expiry <= now:
        status = "stale"
    elif known and len(known) == len(observations) and all(obs["row"] is not None for obs in known):
        try:
            pack = decimal(mapping["units_per_pack"])
            if pack <= 0 or buffer < 0:
                raise InvalidOperation
            counts = []
            for obs in known:
                row = obs["row"]
                committed = sum(max(Decimal(0), decimal(row[field])) for field in RESERVATIONS)
                available = max(Decimal(0), decimal(row["actual_qty"]) - committed - buffer)
                counts.append(available // pack)
            maximum = max(counts)
            status = "available" if maximum >= requested else "out_of_stock"
        except (InvalidOperation, KeyError):
            pass
    return {"status": status, "max_quantity": exact(maximum) if maximum is not None else None,
            "source": STOCK_SOURCE, "observed_at": observed.isoformat() if observed else None,
            "expires_at": expiry.isoformat() if expiry else None,
            "source_updated_at": max((obs.get("source_updated_at") or "" for obs in known), default="") or None}
