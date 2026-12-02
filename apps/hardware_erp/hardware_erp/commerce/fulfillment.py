"""Synthetic settlement and fulfillment projection for commerce orders."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import json
import re
from uuid import uuid4

from .catalog import DECIMAL_TEXT, decimal, exact
from .intake import valid_identifier, write_key
from .model import CommerceError, utc_now, validate_transition
from .store import placeholders


CURRENCY = re.compile(r"[A-Z]{3}")
ACTIONS = {"requested", "approved", "rejected", "closed"}
SOURCE_FIELDS = ("channel_id", "external_order_no", "source_revision")
ZERO = Decimal(0)


def packed(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def positive_number(value):
    return isinstance(value, str) and DECIMAL_TEXT.fullmatch(value) and decimal(value) > 0


def valid_timestamp(value):
    if not isinstance(value, str) or "T" not in value or len(value) > 35:
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.utcoffset() == timedelta(0) and parsed <= datetime.now(timezone.utc) + timedelta(minutes=5)


def validate_mock(mock):
    invalid = CommerceError(422, "INVALID_MOCK_OBSERVATION", "模拟对账快照的来源、时间或明细无效。")
    if (not isinstance(mock, dict)
            or set(mock) != {*SOURCE_FIELDS, "observed_at", "payments", "shipments"}
            or any(not valid_identifier(mock[field]) for field in SOURCE_FIELDS[:2])
            or type(mock["source_revision"]) is not int or mock["source_revision"] < 1
            or not valid_timestamp(mock["observed_at"])):
        raise invalid
    for stream in ("payments", "shipments"):
        rows = mock[stream]
        if not isinstance(rows, list) or len(rows) > 50:
            raise invalid
        seen = set()
        for row in rows:
            if not isinstance(row, dict) or not valid_identifier(row.get("id")) or row["id"] in seen:
                raise invalid
            seen.add(row["id"])
            if stream == "payments":
                fields = {"id", "kind", "currency", "amount"}
                if row.get("kind") == "refund":
                    fields |= {"payment_id", "return_id"}
                if (set(row) != fields or row["kind"] not in ("capture", "refund")
                        or not isinstance(row["currency"], str) or not CURRENCY.fullmatch(row["currency"])
                        or not positive_number(row["amount"])
                        or any(not valid_identifier(row[field]) for field in fields & {"payment_id", "return_id"})):
                    raise invalid
            else:
                if (set(row) != {"id", "delivery_id", "lines"} or not valid_identifier(row["delivery_id"])
                        or not isinstance(row["lines"], list) or not 1 <= len(row["lines"]) <= 25):
                    raise invalid
                numbers = set()
                for line in row["lines"]:
                    if (not isinstance(line, dict) or set(line) != {"line_number", "stock_uom", "quantity"}
                            or type(line["line_number"]) is not int or not 1 <= line["line_number"] <= 25
                            or line["line_number"] in numbers
                            or not isinstance(line["stock_uom"], str) or not 1 <= len(line["stock_uom"]) <= 140
                            or not line["stock_uom"].isprintable()
                            or not positive_number(line["quantity"])):
                        raise invalid
                    numbers.add(line["line_number"])


def issue(code, **details):
    return {"code": code, **details}


def fulfillment_lines(lines, documents, differences):
    shipped, returned = defaultdict(Decimal), defaultdict(Decimal)
    original, returned_against = {}, defaultdict(Decimal)
    for doc in documents:
        if not doc["is_return"] and doc["docstatus"] == 1:
            for line in doc["lines"]:
                qty = decimal(line["quantity"])
                shipped[line["line_number"]] += qty
                original[(doc["id"], line["native_line_id"])] = qty
    for doc in documents:
        if doc["is_return"] and doc["docstatus"] == 1:
            for line in doc["lines"]:
                qty = decimal(line["quantity"])
                returned[line["line_number"]] += qty
                source = (doc["return_against"], line["original_line_id"])
                returned_against[source] += qty
                if source in original and returned_against[source] > original[source]:
                    differences.append(issue("EXCESS_RETURN_AGAINST_DELIVERY", document_id=doc["id"],
                                             line_number=line["line_number"],
                                             expected=exact(original[source]), actual=exact(returned_against[source]),
                                             unit=line["stock_uom"]))
    result = []
    for line in lines:
        number = line["line_number"]
        if not line["units_per_pack"]:
            continue
        ordered = decimal(line["quantity"]) * decimal(line["units_per_pack"])
        for code, expected, actual in (
            ("OVER_SHIPPED", ordered, shipped[number]), ("OVER_RETURNED", shipped[number], returned[number]),
        ):
            if actual > expected:
                differences.append(issue(code, line_number=number, unit=line["stock_uom"],
                                         expected=exact(expected), actual=exact(actual)))
        result.append({"line_number": number, "stock_uom": line["stock_uom"], "ordered": exact(ordered),
                       "shipped": exact(shipped[number]), "returned": exact(returned[number]),
                       "remaining": exact(max(ZERO, ordered - shipped[number]))})
    return result


def logistics_differences(documents, shipments, differences):
    expected = {doc["id"]: {row["line_number"]: (row["stock_uom"], ZERO) for row in doc["lines"]}
                for doc in documents if not doc["is_return"] and doc["docstatus"] == 1 and doc["lines"]}
    for doc in documents:
        if doc["id"] in expected:
            for row in doc["lines"]:
                unit, qty = expected[doc["id"]][row["line_number"]]
                expected[doc["id"]][row["line_number"]] = (unit, qty + decimal(row["quantity"]))
    observed = defaultdict(Decimal)
    for shipment in shipments:
        target = shipment["delivery_id"]
        if target not in expected:
            differences.append(issue("LOGISTICS_LINK_MISSING", reference=shipment["id"]))
            continue
        for line in shipment["lines"]:
            number = line["line_number"]
            planned = expected[target].get(number)
            if not planned or planned[0] != line["stock_uom"]:
                differences.append(issue("LOGISTICS_LINE_MISMATCH", reference=shipment["id"], line_number=number))
                continue
            observed[(target, number)] += decimal(line["quantity"])
    for target, lines in expected.items():
        for number, (unit, qty) in lines.items():
            actual = observed[(target, number)]
            if qty != actual:
                differences.append(issue("LOGISTICS_LINK_MISSING" if not actual else "LOGISTICS_QUANTITY_MISMATCH",
                                         document_id=target, line_number=number, unit=unit,
                                         expected=exact(qty), actual=exact(actual)))


def settlement(order, documents, payments, differences):
    currency, total = order["currency"], decimal(order["total_amount"])
    captures = {entry["id"]: entry for entry in payments if entry["kind"] == "capture"}
    returns = {doc["id"]: doc for doc in documents if doc["is_return"] and doc["docstatus"] == 1
               and doc["return_amount"] is not None}
    refunds, capture_totals, refund_totals = defaultdict(Decimal), defaultdict(Decimal), defaultdict(Decimal)
    invalid = False
    for entry in captures.values():
        capture_totals[entry["currency"]] += decimal(entry["amount"])
        if entry["currency"] != currency:
            invalid = True
            differences.append(issue("SETTLEMENT_CURRENCY_MISMATCH", reference=entry["id"],
                                     expected=currency, actual=entry["currency"]))
    for entry in (row for row in payments if row["kind"] == "refund"):
        capture, doc = captures.get(entry["payment_id"]), returns.get(entry["return_id"])
        if not capture or not doc:
            invalid = True
            differences.append(issue("REFUND_LINK_MISSING", reference=entry["id"]))
            continue
        if capture["currency"] != currency or doc["currency"] != currency or entry["currency"] != currency:
            invalid = True
            differences.append(issue("REFUND_CURRENCY_MISMATCH", reference=entry["id"], expected=currency,
                                     actual=entry["currency"], payment_currency=capture["currency"],
                                     return_currency=doc["currency"]))
            continue
        qty = decimal(entry["amount"])
        refunds[entry["return_id"]] += qty
        refund_totals[entry["payment_id"]] += qty
    for reference, amount in refund_totals.items():
        limit = decimal(captures[reference]["amount"])
        if amount > limit:
            invalid = True
            differences.append(issue("REFUND_EXCEEDS_CAPTURE", reference=reference, currency=currency,
                                     expected=exact(limit), actual=exact(amount)))
    paid = capture_totals[currency]
    if paid != total and captures:
        invalid = True
        differences.append(issue("PAYMENT_AMOUNT_MISMATCH", currency=currency, expected=exact(total),
                                 actual=exact(paid)))
    for ref, doc in returns.items():
        amount = decimal(doc["return_amount"])
        if doc["currency"] != currency:
            differences.append(issue("RETURN_CURRENCY_MISMATCH", document_id=ref, expected=currency,
                                     actual=doc["currency"]))
            invalid = True
        elif refunds[ref] != amount:
            differences.append(issue("REFUND_AMOUNT_MISMATCH", document_id=ref, currency=currency,
                                     expected=exact(amount), actual=exact(refunds[ref])))
            invalid = True
    refunded = sum(refunds.values(), ZERO)
    amounts = {"currency": currency, "expected_capture": exact(total),
               "captured_by_currency": {key: exact(value) for key, value in sorted(capture_totals.items()) if value},
               "matched_currency_refunds": exact(refunded)}
    if invalid:
        return "difference", None, amounts
    if not captures:
        if order["payment_state"] in {"paid", "partially_refunded", "refunded"}:
            differences.append(issue("PAYMENT_OBSERVATION_MISSING", currency=currency, expected=exact(total)))
            return "difference", None, amounts
        return "pending", None, amounts
    if not refunded:
        return "settled", "paid", amounts
    return "settled", "refunded" if refunded == paid else "partially_refunded", amounts


def project(order, lines, native, mock, observed_at):
    documents = native["documents"]
    differences = list(native["differences"])
    quantities = fulfillment_lines(lines, documents, differences)
    order_state, fulfillment = order["order_state"], order["fulfillment_state"]
    if native["association"] == "linked":
        if native["docstatus"] == 2:
            order_state, fulfillment = "cancelled", "cancelled"
        elif not native["quantities_complete"]:
            pass  # Preserve last confirmed progress when source rows are incomplete.
        elif quantities and all(decimal(line["remaining"]) == 0 for line in quantities):
            fulfillment = "shipped"
        elif any(decimal(line["shipped"]) for line in quantities):
            fulfillment = "partially_shipped"
        else:
            fulfillment = "unfulfilled"
        if native["status"] == "Closed" and fulfillment != "shipped" and native["quantities_complete"]:
            fulfillment = "cancelled"
    reconciliation, payment, amounts = "not_observed", None, None
    if mock is not None:
        logistics_differences(documents, mock["shipments"], differences)
        reconciliation, payment, amounts = settlement(order, documents, mock["payments"], differences)
    if differences:
        reconciliation = "difference"
    return {
        "order_id": order["id"], "source": {field: order[field] for field in SOURCE_FIELDS},
        "order_state": order_state, "fulfillment_state": fulfillment, "payment_state": payment or order["payment_state"],
        "observed_at": observed_at, "native_updated_at": native["updated_at"],
        "association": native["association"], "sales_order_id": native["id"],
        "native_docstatus": native["docstatus"], "native_status": native["status"],
        "quantities_complete": native["quantities_complete"], "lines": quantities,
        "documents": documents, "mock": mock, "reconciliation_state": reconciliation,
        "settlement": amounts, "differences": differences,
    }


def latest_snapshot(db, order_id):
    row = db.execute("SELECT snapshot FROM fulfillment_snapshot WHERE order_id = ? ORDER BY version DESC LIMIT 1",
                     (order_id,)).fetchone()
    return json.loads(row["snapshot"]) if row else None


def sales_link(db, order_id):
    return db.execute(
        """SELECT l.native_name, r.request_digest = l.receipt_digest AND e.order_id = l.order_id
                  AND e.axis = 'order' AND e.next_state = 'confirmed' AS verified
           FROM sales_draft_link l JOIN order_receipt r ON l.order_id = r.order_id
           JOIN order_transition e ON e.event_id = l.confirmation_id WHERE l.order_id = ?""", (order_id,),
    ).fetchone()


def fulfill_command(store, access, order_id, operation, body, key, native_read, authorize):
    access.require_review()
    key = write_key(key)
    base_fields = {"expected_version"}
    allowed = base_fields | ({"mock"} if operation == "refresh" else {"state", "reason_code"})
    required = base_fields if operation == "refresh" else allowed
    if (not isinstance(body, dict) or not required <= set(body) <= allowed
            or type(body["expected_version"]) is not int or body["expected_version"] < 1):
        raise CommerceError(422, "INVALID_FULFILLMENT_COMMAND", "请提供有效的操作字段与订单版本。")
    if operation == "aftersales" and (body["state"] not in tuple(ACTIONS) or not valid_identifier(body["reason_code"])):
        raise CommerceError(422, "INVALID_AFTERSALES_REVIEW", "售后状态或原因代码无效。")
    if "mock" in body:
        validate_mock(body["mock"])
    digest = sha256(packed(body).encode()).hexdigest()
    expected = body["expected_version"]
    failure = None
    with store._transaction(write=True) as db:
        order = store._order(db, access, order_id)
        link = sales_link(db, order_id)
        latest = latest_snapshot(db, order_id)
        replay = db.execute(
            """SELECT e.*, c.operation, c.request_digest, c.reason_code FROM order_transition e
               LEFT JOIN fulfillment_command c ON c.event_id = e.event_id
               WHERE e.actor = ? AND e.order_id = ? AND e.request_key = ?""", (access.actor, order_id, key),
        ).fetchone()
        if replay:
            authorize(order, link, latest)
            if (replay["operation"], replay["request_digest"]) != (operation, digest):
                raise CommerceError(409, "IDEMPOTENCY_CONFLICT", "同一重试标识对应了不同的请求。")
            return {**store._event_dto(replay), "operation": operation, "reason_code": replay["reason_code"]}
        if expected != order["version"]:
            raise CommerceError(409, "COMMERCE_VERSION_CONFLICT", "订单状态已变化，请回读后重试。")
        if order["order_state"] not in ("confirmed", "cancelled"):
            raise CommerceError(409, "ORDER_NOT_CONFIRMED", "仅已确认或原生已取消的订单可记录履约。")

        now = utc_now()
        snapshot = None
        if operation == "refresh":
            lines = [dict(row) for row in db.execute("SELECT * FROM order_line WHERE order_id = ? ORDER BY line_number",
                                                    (order_id,))]
            old_mock = latest["mock"] if latest else None
            mock = body.get("mock", old_mock)
            if mock is not None and any(mock[field] != order[field] for field in SOURCE_FIELDS):
                raise CommerceError(409, "MOCK_SOURCE_MISMATCH", "模拟快照的渠道订单或修订不匹配。")
            if "mock" in body and old_mock and mock != old_mock:
                stamp = lambda value: datetime.fromisoformat(value.replace("Z", "+00:00"))
                if stamp(mock["observed_at"]) <= stamp(old_mock["observed_at"]):
                    raise CommerceError(409, "MOCK_OBSERVATION_STALE", "模拟快照早于或等于已保存观测。")
            try:
                native = native_read(order, lines, link, latest)
            except CommerceError as error:
                if error.status != 503:
                    raise
                failure = error
                db.execute("INSERT INTO fulfillment_read_failure VALUES (?, ?, ?, ?, ?, ?)",
                           (uuid4().hex, order_id, access.actor, key, error.code, now))
            else:
                snapshot = project(order, lines, native, mock, utc_now())

        if failure is None:
            axis = "fulfillment" if snapshot is not None else "aftersales"
            previous = order[f"{axis}_state"]
            if snapshot is None:
                authorize(order, link, latest)
                if latest is None:
                    raise CommerceError(409, "FULFILLMENT_SNAPSHOT_REQUIRED", "请先读取履约快照。")
                target = body["state"]
                validate_transition(order, axis, target)
                db.execute("UPDATE channel_order SET aftersales_state = ? WHERE id = ?", (target, order_id))
            else:
                target = snapshot["fulfillment_state"]
                snapshot["version"] = expected + 1
                db.execute("""UPDATE channel_order SET order_state = ?, fulfillment_state = ?, payment_state = ?
                               WHERE id = ?""", (snapshot["order_state"], target, snapshot["payment_state"], order_id))
            event = {"event_id": uuid4().hex, "order_id": order_id, "version": expected + 1,
                     "actor": access.actor, "request_key": key, "axis": axis, "previous_state": previous,
                     "next_state": target, "expected_version": expected, "occurred_at": now}
            fields = list(event)
            db.execute(f"INSERT INTO order_transition ({', '.join(fields)}) VALUES ({placeholders(fields)})",
                       tuple(event.values()))
            reason = body.get("reason_code")
            db.execute("INSERT INTO fulfillment_command VALUES (?, ?, ?, ?)",
                       (event["event_id"], operation, digest, reason))
            if snapshot is not None:
                db.execute("INSERT INTO fulfillment_snapshot VALUES (?, ?, ?, ?)",
                           (event["event_id"], order_id, event["version"], packed(snapshot)))
            db.execute("UPDATE channel_order SET version = ?, updated_at = ?, updated_by = ? WHERE id = ?",
                       (event["version"], now, access.actor, order_id))
            db.execute("INSERT INTO outbox (event_id) VALUES (?)", (event["event_id"],))
            return {**store._event_dto(event), "operation": operation, "reason_code": reason}
    raise failure


def detail(store, db, access, order_id, authorize, *, with_audit=False):
    access.require_staff()
    order = store._order(db, access, order_id)
    snapshot = latest_snapshot(db, order_id)
    authorize(order, sales_link(db, order_id), snapshot)
    result = {"order_id": order_id, "version": order["version"], "aftersales_state": order["aftersales_state"],
              "snapshot": snapshot}
    if with_audit:
        result["audit"] = [dict(row) for row in db.execute(
            """SELECT e.event_id, e.actor, e.occurred_at, e.version, e.previous_state, e.next_state,
                      e.request_key, c.operation, c.reason_code
               FROM fulfillment_command c JOIN order_transition e ON e.event_id = c.event_id
               WHERE e.order_id = ? ORDER BY e.version DESC LIMIT 50""", (order_id,),
        )]
        result["read_failures"] = [dict(row) for row in db.execute(
            """SELECT audit_id, actor, request_key, code, occurred_at FROM fulfillment_read_failure
               WHERE order_id = ? ORDER BY occurred_at DESC, audit_id DESC LIMIT 50""", (order_id,),
        )]
    return result
