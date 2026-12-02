"""Versioned, site-local persistence for extension-owned data."""

from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from .model import Access, CommerceError, ID_PATTERN, TRANSITIONS, utc_now, validate_transition


SCHEMA_VERSION = 5
ORDER_QUERY = """FROM channel_order AS o JOIN channel AS c ON c.id = o.channel_id"""
NOT_FOUND = "订单不存在或超出当前授权范围。"
FIXTURE_COLUMNS = {
    "channel": "id company_id kind label enabled",
    "channel_warehouse": "channel_id company_id warehouse_id",
    "sku_mapping": "channel_id sku item_id variant_id sales_uom stock_uom units_per_pack minimum_quantity enabled",
    "channel_order": (
        "id channel_id company_id warehouse_id customer_id external_order_no source_revision version "
        "currency total_amount order_state payment_state fulfillment_state aftersales_state source_updated_at"
    ),
    "order_line": (
        "order_id line_number sku item_id variant_id label quantity sales_uom stock_uom units_per_pack "
        "unit_price line_amount"
    ),
    "catalog_policy": "channel_id price_list currency buffer_stock_qty",
    "catalog_customer_warehouse": "channel_id company_id customer_id warehouse_id",
    "sync_cursor": (
        "channel_id company_id warehouse_id stream position status failure_count last_success_at "
        "source_updated_at error_code"
    ),
}
FIXTURE_CONFLICT_KEYS = {
    "channel": "id",
    "channel_warehouse": "channel_id, company_id, warehouse_id",
    "sku_mapping": "channel_id, sku",
    "channel_order": "id",
    "order_line": "order_id, line_number",
    "sync_cursor": "channel_id, company_id, warehouse_id, stream",
    "catalog_policy": "channel_id",
    "catalog_customer_warehouse": "channel_id, company_id, customer_id, warehouse_id",
}


def placeholders(values):
    return ", ".join("?" for _ in values)


def order_scope(access):
    access.require_read()
    clauses = ["o.company_id = ?", f"o.warehouse_id IN ({placeholders(access.warehouses)})"]
    params = [access.company, *access.warehouses]
    if access.customers is not None:
        clauses.append(f"o.customer_id IN ({placeholders(access.customers)})")
        params.extend(access.customers)
    if access.role == "customer":
        clauses.append("c.kind = 'internal_b2b'")
    return " AND ".join(clauses), params


def order_dto(row, role):
    fields = ["id", "channel_id", "version", "order_state", "fulfillment_state",
              "source_updated_at", "created_at", "updated_at"]
    if role != "warehouse":
        fields += ["external_order_no", "source_revision", "currency", "total_amount",
                   "payment_state", "aftersales_state"]
    if role != "customer":
        fields += ["company_id", "warehouse_id"]
    if role == "staff":
        fields.append("customer_id")
    return {field: row[field] for field in fields}


class CommerceStore:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def _connect(self, mode):
        connection = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode={mode}", uri=True,
                                     timeout=5, isolation_level=None)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            yield connection
        finally:
            connection.close()

    @contextmanager
    def _transaction(self, *, write=False, migrate=False):
        with self._connect("rwc" if migrate else "rw" if write else "ro") as connection:
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            with connection:
                version = connection.execute("PRAGMA user_version").fetchone()[0]
                if not migrate and version != SCHEMA_VERSION:
                    raise CommerceError(503, "COMMERCE_MIGRATION_REQUIRED", "电商存储版本不可用。")
                yield connection

    def migrate(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self._transaction(write=True, migrate=True) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if not 0 <= version <= SCHEMA_VERSION:
                raise CommerceError(503, "COMMERCE_MIGRATION_REQUIRED", "无法识别电商存储版本。")
            applied = []
            for target in range(version + 1, SCHEMA_VERSION + 1):
                migration = Path(__file__).with_name("migrations") / f"{target:03}.ddl"
                statement = ""
                for line in migration.read_text(encoding="utf-8").splitlines(keepends=True):
                    statement += line
                    if sqlite3.complete_statement(statement):
                        db.execute(statement)
                        statement = ""
                if statement.strip():
                    raise ValueError("Incomplete commerce migration")
                db.execute(f"PRAGMA user_version = {target}")
                applied.append(target)
            return {"schema_version": SCHEMA_VERSION, "applied": applied}

    def seed_synthetic(self, fixture):
        now = fixture["fixture_at"]
        inserted = {}
        with self._transaction(write=True) as db:
            for table, fields in FIXTURE_COLUMNS.items():
                keys = FIXTURE_CONFLICT_KEYS[table]
                fields = fields.split()
                if table in {"channel", "channel_order"}:
                    fields.append("created_at")
                if table not in {"channel_warehouse", "order_line", "catalog_policy", "catalog_customer_warehouse"}:
                    fields.extend(("updated_at", "updated_by"))
                defaults = {"created_at": now, "updated_at": now, "updated_by": "synthetic_fixture"}
                sql = (f"INSERT INTO {table} ({', '.join(fields)}) VALUES ({placeholders(fields)}) "
                       f"ON CONFLICT ({keys}) DO NOTHING")
                inserted[table] = sum(db.execute(
                    sql, [{**defaults, **row}[field] for field in fields]).rowcount for row in fixture.get(table, ()))
        return inserted

    def channels(self, access: Access):
        access.require_staff()
        with self._transaction() as db:
            rows = db.execute(
                f"""SELECT c.id, c.kind, c.label, c.enabled, w.company_id, w.warehouse_id
                    FROM channel AS c JOIN channel_warehouse AS w ON w.channel_id = c.id
                    WHERE w.company_id = ? AND w.warehouse_id IN ({placeholders(access.warehouses)})
                    ORDER BY c.id, w.warehouse_id""",
                (access.company, *access.warehouses),
            )
            channels = {}
            for row in rows:
                channel = channels.setdefault(row["id"], {
                    "id": row["id"], "kind": row["kind"], "label": row["label"],
                    "enabled": bool(row["enabled"]), "company_id": row["company_id"], "warehouse_ids": [],
                })
                channel["warehouse_ids"].append(row["warehouse_id"])
            return list(channels.values())

    def orders(self, access, *, after="", limit=50, filters=None):
        where, params = order_scope(access)
        extra_clauses = []
        extra_params = []
        active = filters or {}
        if active.get("channel_id"):
            extra_clauses.append("o.channel_id = ?")
            extra_params.append(active["channel_id"])
        if active.get("order_state"):
            extra_clauses.append("o.order_state = ?")
            extra_params.append(active["order_state"])
        if active.get("fulfillment_state"):
            extra_clauses.append("o.fulfillment_state = ?")
            extra_params.append(active["fulfillment_state"])
        if active.get("aftersales_state") and access.role == "staff":
            extra_clauses.append("o.aftersales_state = ?")
            extra_params.append(active["aftersales_state"])
        if active.get("warehouse_id"):
            extra_clauses.append("o.warehouse_id = ?")
            extra_params.append(active["warehouse_id"])
        if active.get("search"):
            pattern = f"%{active['search'].lower()}%"
            if access.role == "staff":
                extra_clauses.append("(lower(o.id) LIKE ? OR lower(o.external_order_no) LIKE ?)")
                extra_params.extend((pattern, pattern))
            else:
                extra_clauses.append("lower(o.id) LIKE ?")
                extra_params.append(pattern)
        if "has_issues" in active and access.role == "staff":
            issue_expr = (
                "(EXISTS (SELECT 1 FROM order_receipt r WHERE r.order_id = o.id AND r.issues <> '[]') "
                "OR EXISTS (SELECT 1 FROM order_intake_conflict k WHERE k.order_id = o.id))"
            )
            extra_clauses.append(issue_expr if active["has_issues"] else f"NOT {issue_expr}")
        where_sql = " AND ".join([where, *extra_clauses, "o.id > ?"])
        with self._transaction() as db:
            rows = list(db.execute(
                f"SELECT o.* {ORDER_QUERY} WHERE {where_sql} ORDER BY o.id LIMIT ?",
                (*params, *extra_params, after, limit + 1),
            ))
            page = rows[:limit]
            items = [order_dto(row, access.role) for row in page]
            if access.role == "staff" and items:
                ids = [item["id"] for item in items]
                links = {
                    row["order_id"]: row["native_name"]
                    for row in db.execute(
                        f"SELECT order_id, native_name FROM sales_draft_link WHERE order_id IN ({placeholders(ids)})",
                        ids,
                    )
                }
                receipt_issues = {
                    row["order_id"]: len(json.loads(row["issues"]))
                    for row in db.execute(
                        f"SELECT order_id, issues FROM order_receipt WHERE order_id IN ({placeholders(ids)})",
                        ids,
                    )
                }
                conflict_counts = {
                    row["order_id"]: row["cnt"]
                    for row in db.execute(
                        f"SELECT order_id, COUNT(*) AS cnt FROM order_intake_conflict "
                        f"WHERE order_id IN ({placeholders(ids)}) GROUP BY order_id",
                        ids,
                    )
                }
                for item in items:
                    oid = item["id"]
                    item["sales_order_id"] = links.get(oid)
                    item["issue_count"] = receipt_issues.get(oid, 0) + conflict_counts.get(oid, 0)
            return {
                "orders": items,
                "next_after": page[-1]["id"] if len(rows) > limit else None,
            }

    def _order(self, db, access, order_id):
        where, params = order_scope(access)
        row = db.execute(f"SELECT o.* {ORDER_QUERY} WHERE {where} AND o.id = ?",
                         (*params, order_id)).fetchone()
        if row is None:
            raise CommerceError(404, "COMMERCE_ORDER_NOT_FOUND", NOT_FOUND)
        return row

    def order(self, access, order_id):
        with self._transaction() as db:
            result = order_dto(self._order(db, access, order_id), access.role)
            fields = ["line_number", "sku", "label", "quantity", "sales_uom"]
            if access.role != "warehouse":
                fields += ["unit_price", "line_amount"]
            if access.role != "customer":
                fields += ["item_id", "variant_id", "stock_uom", "units_per_pack"]
            result["lines"] = [
                dict(row) for row in db.execute(f"SELECT {', '.join(fields)} FROM order_line "
                                                "WHERE order_id = ? ORDER BY line_number", (order_id,))
            ]
            if access.role != "warehouse":
                receipt = db.execute("SELECT * FROM order_receipt WHERE order_id = ?", (order_id,)).fetchone()
                if receipt:
                    result["issues"] = json.loads(receipt["issues"])
                    snapshots = {row["line_number"]: row for row in db.execute(
                        "SELECT * FROM order_receipt_line WHERE order_id = ?", (order_id,))}
                    for line in result["lines"]:
                        snapshot = snapshots[line["line_number"]]
                        line["quote"] = json.loads(snapshot["quote"])
                        line["availability"] = json.loads(snapshot["availability"])
                        line["submitted_units_per_pack"] = snapshot["submitted_units_per_pack"]
                    if access.role == "staff":
                        result["source_reference"] = receipt["source_reference"]
                        result["shipping_address"] = json.loads(receipt["shipping_address"])
                if access.role == "staff":
                    conflicts = [dict(row) for row in db.execute(
                        "SELECT code, source_revision, occurred_at FROM order_intake_conflict "
                        "WHERE order_id = ? ORDER BY occurred_at, code", (order_id,))]
                    if conflicts:
                        result["intake_conflicts"] = conflicts
                    draft_link = db.execute(
                        "SELECT native_name, linked_at, linked_by FROM sales_draft_link WHERE order_id = ?",
                        (order_id,),
                    ).fetchone()
                    if draft_link:
                        result["sales_order_id"] = draft_link["native_name"]
                        result["sales_draft_linked_at"] = draft_link["linked_at"]
                        result["sales_draft_linked_by"] = draft_link["linked_by"]
            return result

    def review(self, access, order_id, body, key):
        access.require_review()
        if (not isinstance(body, dict) or set(body) != {"expected_version", "state"}
                or body["state"] not in ("confirmed", "rejected")
                or type(body["expected_version"]) is not int or body["expected_version"] < 1):
            raise CommerceError(422, "INVALID_COMMERCE_REVIEW", "请提供正整数版本和有效的复核结果。")
        if not isinstance(key, str) or not ID_PATTERN.fullmatch(key):
            raise CommerceError(400, "INVALID_IDEMPOTENCY_KEY", "请求缺少有效的 Idempotency-Key。")
        return self._transition(access, order_id, "order", body["state"], body["expected_version"], key)

    def _transition(self, access, order_id, axis, target, expected, key):
        # Called by authorized commands. Later adapters will need their own command authorization.
        if axis not in TRANSITIONS:
            raise CommerceError(422, "INVALID_STATE_AXIS", "状态分类无效。")
        with self._transaction(write=True) as db:
            order = self._order(db, access, order_id)
            recorded = db.execute(
                "SELECT * FROM order_transition WHERE actor = ? AND order_id = ? AND request_key = ?",
                (access.actor, order_id, key),
            ).fetchone()
            if recorded is not None:
                if (axis, target, expected) != (recorded["axis"], recorded["next_state"], recorded["expected_version"]):
                    raise CommerceError(409, "IDEMPOTENCY_CONFLICT", "同一重试标识对应了不同的请求。")
                return self._event_dto(recorded)
            if order["version"] != expected:
                raise CommerceError(409, "COMMERCE_VERSION_CONFLICT", "订单状态已变化，请回读后再复核。")
            if axis == "order" and target in ("confirmed", "rejected") and db.execute(
                """SELECT 1 FROM channel_order WHERE channel_id = ? AND external_order_no = ?
                   AND source_revision > ? LIMIT 1""",
                (order["channel_id"], order["external_order_no"], order["source_revision"]),
            ).fetchone():
                raise CommerceError(409, "SOURCE_REVISION_SUPERSEDED", "该来源修订已被更新的修订替代。")
            if axis == "order" and target == "confirmed" and db.execute(
                """SELECT 1 FROM order_receipt WHERE order_id = ? AND issues <> '[]'
                   UNION ALL SELECT 1 FROM order_intake_conflict WHERE order_id = ?
                   AND code IN ('IDEMPOTENCY_CONFLICT', 'SOURCE_REVISION_CONFLICT') LIMIT 1""",
                (order_id, order_id),
            ).fetchone():
                raise CommerceError(409, "ORDER_INTAKE_ISSUES", "请先处理接单异常或提交更正修订。")
            previous = validate_transition(order, axis, target)
            event = {
                "event_id": uuid4().hex, "order_id": order_id, "version": expected + 1,
                "actor": access.actor, "request_key": key, "axis": axis,
                "previous_state": previous, "next_state": target,
                "expected_version": expected, "occurred_at": utc_now(),
            }
            db.execute(f"UPDATE channel_order SET {axis}_state = ?, version = ?, updated_at = ?, updated_by = ? "
                       "WHERE id = ?", (target, event["version"], event["occurred_at"], access.actor, order_id))
            fields = list(event)
            db.execute(f"INSERT INTO order_transition ({', '.join(fields)}) VALUES ({placeholders(fields)})",
                       tuple(event.values()))
            db.execute("INSERT INTO outbox (event_id) VALUES (?)", (event["event_id"],))
            return self._event_dto(event)

    @staticmethod
    def _event_dto(event):
        return {key: event[key] for key in ("event_id", "order_id", "version", "axis",
                                            "previous_state", "next_state", "occurred_at")}
