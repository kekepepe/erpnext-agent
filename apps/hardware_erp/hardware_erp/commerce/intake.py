"""Validate and persist synthetic order requests through the commerce store."""

from datetime import datetime
from hashlib import sha256
import hmac
import json
import re
from uuid import uuid4

from .catalog import DECIMAL_TEXT, channel_scope, decimal, quantity
from .model import CommerceError, ID_PATTERN, utc_now
from .store import NOT_FOUND, placeholders


ORDER_FIELDS = {
    "version", "external_order_no", "source_revision", "source_reference", "source_updated_at",
    "currency", "total_amount", "shipping_address", "lines",
}
LINE_FIELDS = {"sku", "sales_uom", "units_per_pack", "quantity", "unit_price", "line_amount"}
ADDRESS_FIELDS = {"recipient": 100, "country_code": 2, "city": 100, "address_line": 200}
SIGNATURE_WINDOW_SECONDS = 300


def check_signature(secret, channel_id, key, timestamp, signature, raw_body, now):
    if not secret:
        raise CommerceError(503, "MOCK_SIGNATURE_UNAVAILABLE", "模拟渠道验签未配置。")
    if not re.fullmatch(r"[0-9]{10}", timestamp or "") or not re.fullmatch(r"[0-9a-f]{64}", signature or ""):
        raise CommerceError(401, "MOCK_SIGNATURE_INVALID", "模拟消息签名无效。")
    signed = b"\n".join((b"commerce-order-v1", channel_id.encode(), key.encode(), timestamp.encode(), raw_body))
    expected = hmac.digest(secret.encode(), signed, "sha256").hex()
    if not hmac.compare_digest(signature, expected):
        raise CommerceError(401, "MOCK_SIGNATURE_INVALID", "模拟消息签名无效。")
    if abs(now.timestamp() - int(timestamp)) > SIGNATURE_WINDOW_SECONDS:
        raise CommerceError(401, "MOCK_MESSAGE_EXPIRED", "模拟消息已超过允许的时间窗口。")


def write_key(key):
    if not isinstance(key, str) or not ID_PATTERN.fullmatch(key):
        raise CommerceError(400, "INVALID_IDEMPOTENCY_KEY", "需要有效的重试键。")
    return key


def valid_text(value, limit):
    return (isinstance(value, str) and 0 < len(value) <= limit and value == value.strip()
            and all(char.isprintable() for char in value))


def valid_identifier(value):
    return isinstance(value, str) and ID_PATTERN.fullmatch(value)


def validate_order(body):
    invalid = CommerceError(422, "INVALID_ORDER_REQUEST", "订单字段、来源修订、地址或行数据无效。")
    if not isinstance(body, dict) or set(body) != ORDER_FIELDS:
        raise invalid
    if type(body["version"]) is not int or body["version"] != 1:
        raise CommerceError(422, "UNSUPPORTED_ORDER_VERSION", "仅支持订单请求版本 1。")
    if (not valid_identifier(body["external_order_no"]) or not valid_identifier(body["source_reference"])
            or type(body["source_revision"]) is not int or not 1 <= body["source_revision"] <= 2**31 - 1
            or not isinstance(body["currency"], str) or not re.fullmatch(r"[A-Z]{3}", body["currency"])):
        raise invalid
    timestamp = body["source_updated_at"]
    if not isinstance(timestamp, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)", timestamp
    ):
        raise invalid
    try:
        datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError:
        raise invalid from None

    address = body["shipping_address"]
    if (not isinstance(address, dict) or set(address) != set(ADDRESS_FIELDS)
            or not all(valid_text(address[field], limit) for field, limit in ADDRESS_FIELDS.items())
            or not re.fullmatch(r"[A-Z]{2}", address["country_code"])):
        raise invalid
    lines = body["lines"]
    if not isinstance(lines, list) or not 1 <= len(lines) <= 25:
        raise invalid
    if not isinstance(body["total_amount"], str) or not DECIMAL_TEXT.fullmatch(body["total_amount"]):
        raise invalid

    seen = set()
    for line in lines:
        if (not isinstance(line, dict) or set(line) != LINE_FIELDS or not valid_identifier(line["sku"])
                or line["sku"] in seen or not valid_text(line["sales_uom"], 140)
                or not all(isinstance(line[field], str) and DECIMAL_TEXT.fullmatch(line[field])
                           for field in ("units_per_pack", "unit_price", "line_amount"))
                or decimal(line["units_per_pack"]) <= 0):
            raise invalid
        quantity(line["quantity"])
        seen.add(line["sku"])


def serialize(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def evaluate_lines(db, channel, policy, warehouse, body, snapshot):
    issues, lines, matched_items = [], [], set()
    mapped = 0
    for index, request in enumerate(body["lines"], 1):
        sku = request["sku"]
        row = db.execute("SELECT * FROM sku_mapping WHERE channel_id = ? AND sku = ?",
                         (channel["id"], sku)).fetchone()
        price = stock = None
        line = {**request, "line_number": index, "label": sku, "item_id": None,
                "variant_id": None, "stock_uom": None, "units_per_pack": None}
        if row is None:
            issues.append({"code": "unknown_sku", "line_number": index})
        else:
            mapping = dict(row)
            catalog = snapshot(channel, mapping, policy, warehouse, quantity(request["quantity"]))
            price, stock = catalog["price"], catalog["availability"]
            item = mapping["variant_id"] or mapping["item_id"]
            if item in matched_items:
                issues.append({"code": "shared_stock_item", "line_number": index})
            matched_items.add(item)
            mapped += 1
            line.update(label=catalog.get("label", sku), item_id=mapping["item_id"],
                        variant_id=mapping["variant_id"], stock_uom=mapping["stock_uom"],
                        units_per_pack=mapping["units_per_pack"])
            if (request["sales_uom"] != mapping["sales_uom"]
                    or decimal(request["units_per_pack"]) != decimal(mapping["units_per_pack"])):
                issues.append({"code": "packaging_mismatch", "line_number": index})
            if quantity(request["quantity"]) < quantity(mapping["minimum_quantity"]):
                issues.append({"code": "below_minimum", "line_number": index})
            if not price:
                issues.append({"code": "price_unavailable", "line_number": index})
            elif decimal(request["unit_price"]) != decimal(price["unit_price"]):
                issues.append({"code": "price_mismatch", "line_number": index})
            if stock["status"] != "available":
                issues.append({"code": stock["status"], "line_number": index})
        if decimal(request["unit_price"]) * quantity(request["quantity"]) != decimal(request["line_amount"]):
            issues.append({"code": "line_amount_mismatch", "line_number": index})
        lines.append((line, price, stock, request["units_per_pack"]))
    if 0 < mapped < len(lines):
        issues.append({"code": "partial_match"})
    if sum(decimal(line["line_amount"]) for line, *_ in lines) != decimal(body["total_amount"]):
        issues.append({"code": "total_amount_mismatch"})
    return lines, issues


def receipt_dto(order_id, body, issues):
    return {"order_id": order_id, "source_revision": body["source_revision"],
            "initial_state": "pending_review", "issues": issues}


def insert_receipt(db, access, channel_id, warehouse, customer, body, digest, lines, issues):
    order_id, now = uuid4().hex, utc_now()
    db.execute(
        """INSERT INTO channel_order (id, channel_id, company_id, warehouse_id, customer_id,
             external_order_no, source_revision, version, currency, total_amount, order_state,
             payment_state, fulfillment_state, aftersales_state, source_updated_at, created_at, updated_at, updated_by)
           VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, 'pending_review', 'unpaid', 'unfulfilled', 'none', ?, ?, ?, ?)""",
        (order_id, channel_id, access.company, warehouse, customer, body["external_order_no"],
         body["source_revision"], body["currency"], body["total_amount"], body["source_updated_at"],
         now, now, access.actor),
    )
    db.execute("INSERT INTO order_receipt VALUES (?, ?, ?, ?, ?)",
               (order_id, digest, body["source_reference"], serialize(body["shipping_address"]), serialize(issues)))
    fields = ("line_number", "sku", "item_id", "variant_id", "label", "quantity", "sales_uom", "stock_uom",
              "units_per_pack", "unit_price", "line_amount")
    for line, price, stock, submitted_pack in lines:
        db.execute(f"INSERT INTO order_line (order_id, {', '.join(fields)}) VALUES (?, {placeholders(fields)})",
                   (order_id, *(line[field] for field in fields)))
        db.execute("INSERT INTO order_receipt_line VALUES (?, ?, ?, ?, ?)",
                   (order_id, line["line_number"], serialize(price), serialize(stock), submitted_pack))
    event_id = uuid4().hex
    db.execute("""INSERT INTO order_transition
                     (event_id, order_id, version, actor, request_key, axis, previous_state,
                      next_state, expected_version, occurred_at)
                  VALUES (?, ?, 1, ?, ?, 'order', '', 'pending_review', 0, ?)""",
               (event_id, order_id, access.actor, f"receipt:{order_id}", now))
    db.execute("INSERT INTO outbox (event_id) VALUES (?)", (event_id,))
    return order_id


def record_conflict(db, order_id, access, body, digest, code):
    db.execute("INSERT INTO order_intake_conflict VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
               (order_id, access.actor, digest, body["source_revision"], code, utc_now()))
    return CommerceError(409, code, "来源或重试键发生冲突，已进入待复核。")


def check_scope(row, customer, warehouses):
    if row["customer_id"] != customer or row["warehouse_id"] not in warehouses:
        raise CommerceError(404, "COMMERCE_ORDER_NOT_FOUND", NOT_FOUND)


def receive_order(store, access, channel_id, body, key, mock_customer, snapshot):
    access.require_read()
    validate_order(body)
    write_key(key)
    digest = sha256(serialize(body).encode()).hexdigest()
    customer_channel = access.role == "customer"
    customer = access.customers[0] if customer_channel else mock_customer
    conflict = None
    with store._transaction(write=True) as db:
        channel, warehouses = channel_scope(db, access, channel_id, catalog=customer_channel)
        if not customer_channel:
            access.require_review()
            if (channel["kind"] != "mock_external" or not customer
                    or (access.customers is not None and customer not in access.customers)):
                raise CommerceError(403, "COMMERCE_FORBIDDEN", "当前身份没有模拟渠道接单权限。")
        # Scope is checked before idempotent lookup. Orders use one authorized warehouse.
        prior = db.execute(
            """SELECT o.*, a.request_digest, r.issues FROM order_intake_attempt AS a
               JOIN channel_order AS o ON o.id = a.order_id JOIN order_receipt AS r ON r.order_id = o.id
               WHERE a.actor = ? AND a.channel_id = ? AND a.request_key = ?""", (access.actor, channel_id, key)
        ).fetchone()
        if prior:
            check_scope(prior, customer, warehouses)
            if digest == prior["request_digest"]:
                return receipt_dto(prior["id"], body, json.loads(prior["issues"]))
            conflict = record_conflict(db, prior["id"], access, body, digest, "IDEMPOTENCY_CONFLICT")
        else:
            latest = db.execute(
                """SELECT o.*, r.request_digest, r.issues FROM channel_order AS o
                   LEFT JOIN order_receipt AS r ON r.order_id = o.id
                   WHERE o.channel_id = ? AND o.external_order_no = ?
                   ORDER BY o.source_revision DESC LIMIT 1""", (channel_id, body["external_order_no"])
            ).fetchone()
            existing = db.execute(
                """SELECT o.*, r.request_digest, r.issues FROM channel_order AS o
                   LEFT JOIN order_receipt AS r ON r.order_id = o.id
                   WHERE o.channel_id = ? AND o.external_order_no = ? AND o.source_revision = ?""",
                (channel_id, body["external_order_no"], body["source_revision"])
            ).fetchone()
            if latest:
                check_scope(latest, customer, warehouses)
            if existing:
                check_scope(existing, customer, warehouses)
                if existing["request_digest"] != digest:
                    conflict = record_conflict(db, existing["id"], access, body, digest, "SOURCE_REVISION_CONFLICT")
                else:
                    order_id, issues = existing["id"], json.loads(existing["issues"])
            elif latest and (body["source_revision"] < latest["source_revision"]
                             or latest["order_state"] != "pending_review"):
                conflict = record_conflict(db, latest["id"], access, body, digest, "SOURCE_REVISION_BLOCKED")
            else:
                if not channel["enabled"]:
                    raise CommerceError(409, "CHANNEL_NOT_ACCEPTING_ORDERS", "渠道已暂停接单。")
                policy = db.execute("SELECT * FROM catalog_policy WHERE channel_id = ?", (channel_id,)).fetchone()
                if not policy:
                    raise CommerceError(503, "ORDER_POLICY_UNAVAILABLE", "渠道订单报价策略不可用。")
                if body["currency"] != policy["currency"]:
                    raise CommerceError(422, "ORDER_CURRENCY_MISMATCH", "订单币种须与渠道报价一致。")
                warehouse = latest["warehouse_id"] if latest else warehouses[0]
                lines, issues = evaluate_lines(db, channel, dict(policy), warehouse, body, snapshot)
                order_id = insert_receipt(db, access, channel_id, warehouse, customer, body, digest, lines, issues)
            if not conflict:
                db.execute("INSERT INTO order_intake_attempt VALUES (?, ?, ?, ?, ?)",
                           (access.actor, channel_id, key, digest, order_id))
                return receipt_dto(order_id, body, issues)
    raise conflict
