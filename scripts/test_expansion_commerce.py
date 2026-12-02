"""Batch 9 storage, state and authorization cases without Frappe."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/hardware_erp"))
from hardware_erp.commerce.model import Access, CommerceError
from hardware_erp.commerce.store import CommerceStore


FIXTURE = json.loads((ROOT / "phase0/expansion/commerce.fixtures.json").read_text())
COMPANY = FIXTURE["company_id"]
MAIN, SECONDARY = FIXTURE["warehouse_ids"]
CUSTOMER_A, CUSTOMER_B = FIXTURE["customer_accounts"].values()
STAFF = Access("synthetic-reviewer", "staff", COMPANY, (MAIN, SECONDARY), can_review=True)
ORDER = "syn-order-b2b-a-r2"


class CommerceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = CommerceStore(Path(temp.name) / "commerce.sqlite3")

    def seed(self):
        self.store.migrate()
        self.store.seed_synthetic(FIXTURE)

    def assert_error(self, status, code, fn, *args):
        with self.assertRaises(CommerceError) as raised:
            fn(*args)
        self.assertEqual((raised.exception.status, raised.exception.code), (status, code))

    def review(self, key="review", state="confirmed", expected=1):
        return self.store.review(STAFF, ORDER, {"state": state, "expected_version": expected}, key)

    def test_migration_and_fixture_are_rerunnable(self):
        with self.assertRaises(sqlite3.OperationalError):
            self.store.orders(STAFF)
        self.assertFalse(self.store.path.exists())
        with ThreadPoolExecutor(max_workers=2) as pool:
            migrations = list(pool.map(lambda _: self.store.migrate()["applied"], range(2)))
        self.assertCountEqual(migrations, ([1, 2, 3, 4, 5], []))
        with ThreadPoolExecutor(max_workers=2) as pool:
            seeds = list(pool.map(lambda _: self.store.seed_synthetic(FIXTURE), range(2)))
        expected_counts = dict(channel=2, channel_warehouse=3, sku_mapping=2, channel_order=4,
                               order_line=4, sync_cursor=3, catalog_policy=2, catalog_customer_warehouse=2)
        self.assertIn(expected_counts, seeds)
        self.assertIn(dict.fromkeys(expected_counts, 0), seeds)
        event = self.review()
        reopened = CommerceStore(self.store.path)
        self.assertEqual(reopened.migrate(), {"schema_version": 5, "applied": []})
        self.assertFalse(any(reopened.seed_synthetic(FIXTURE).values()))
        self.assertEqual(reopened.order(STAFF, ORDER)["version"], event["version"])

    def test_rejects_unknown_schema_version(self):
        self.seed()
        with self.store._connect("rw") as db:
            db.execute("PRAGMA user_version = 999")
        self.assert_error(503, "COMMERCE_MIGRATION_REQUIRED", self.store.migrate)
        self.assert_error(503, "COMMERCE_MIGRATION_REQUIRED", self.store.orders, STAFF)

    def test_unique_revision_fk_and_exact_snapshot(self):
        self.seed()
        order = self.store.order(STAFF, ORDER)
        line = order["lines"][0]
        self.assertEqual(order["source_revision"], 2)
        self.assertEqual((order["total_amount"], line["unit_price"]), ("21.00", "10.50"))
        self.assertEqual(Decimal(line["quantity"]) * Decimal(line["unit_price"]), Decimal(order["total_amount"]))
        with self.store._connect("rw") as db:
            cursor = db.execute("SELECT * FROM channel_order WHERE id = ?", (ORDER,))
            values = dict(cursor.fetchone())
            values["id"] = "different-id-same-source"
            fields = list(values)
            insert = f"INSERT INTO channel_order ({', '.join(fields)}) VALUES ({', '.join('?' for _ in fields)})"
            with self.assertRaisesRegex(sqlite3.IntegrityError, "UNIQUE"):
                db.execute(insert, tuple(values.values()))
            values.update(source_revision=3, company_id="other-company")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "FOREIGN KEY"):
                db.execute(insert, tuple(values.values()))
            values.update(company_id=COMPANY, warehouse_id="other-warehouse")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "FOREIGN KEY"):
                db.execute(insert, tuple(values.values()))
            db.execute("UPDATE sku_mapping SET units_per_pack = '99' WHERE channel_id = 'synthetic-b2b'")
        self.assertEqual(self.store.order(STAFF, ORDER)["lines"][0]["units_per_pack"], "50")

    def test_scope_permissions_and_pagination(self):
        self.seed()
        narrow = replace(STAFF, warehouses=(MAIN,))
        first = self.store.orders(narrow, limit=1)
        self.assertEqual(len(first["orders"]), 1)
        following = self.store.orders(narrow, after=first["next_after"])
        self.assertEqual(len(following["orders"]), 2)
        self.assertIsNone(following["next_after"])
        self.assertTrue(all(row["warehouse_ids"] == [MAIN] for row in self.store.channels(narrow)))
        self.assert_error(404, "COMMERCE_ORDER_NOT_FOUND", self.store.order, narrow, "syn-order-b2b-b")
        wrong_company = replace(narrow, company="other-company")
        self.assertEqual(self.store.orders(wrong_company)["orders"], [])
        self.assert_error(404, "COMMERCE_ORDER_NOT_FOUND", self.store.order, wrong_company, ORDER)
        self.assert_error(403, "COMMERCE_FORBIDDEN", self.store.orders, replace(narrow, warehouses=()))

    def test_customer_and_warehouse_field_isolation(self):
        self.seed()
        buyer = Access("buyer-a", "customer", COMPANY, (MAIN, SECONDARY), (CUSTOMER_A,))
        self.assertEqual(len(self.store.orders(buyer)["orders"]), 2)
        self.assertEqual(len(self.store.orders(replace(buyer, customers=(CUSTOMER_B,)))["orders"]), 1)
        for hidden in ("syn-order-b2b-b", "syn-order-ext-a"):
            self.assert_error(404, "COMMERCE_ORDER_NOT_FOUND", self.store.order, buyer, hidden)
        self.assertNotIn("item_id", self.store.order(buyer, ORDER)["lines"][0])
        self.assert_error(403, "COMMERCE_FORBIDDEN", self.store.channels, buyer)
        self.assert_error(403, "COMMERCE_FORBIDDEN", self.store.orders, replace(buyer, customers=None))
        warehouse = replace(STAFF, role="warehouse")
        result = self.store.order(warehouse, ORDER)
        self.assertNotIn("payment_state", result)
        self.assertNotIn("customer_id", result)
        self.assertNotIn("unit_price", result["lines"][0])
        self.assert_error(403, "COMMERCE_FORBIDDEN", self.store.review, warehouse, ORDER, {}, "key")

    def test_independent_state_transitions_and_causal_guards(self):
        self.seed()
        apply = self.store._transition
        self.assert_error(409, "ORDER_NOT_CONFIRMED", apply, STAFF, ORDER, "fulfillment", "shipped", 1, "ship")
        self.assert_error(409, "SOURCE_REVISION_SUPERSEDED", apply, STAFF, "syn-order-b2b-a",
                          "order", "confirmed", 1, "old")
        self.review()
        apply(STAFF, ORDER, "fulfillment", "partially_shipped", 2, "partial-ship")
        self.assertEqual(self.store.order(STAFF, ORDER)["payment_state"], "unpaid")
        self.assert_error(409, "FULFILLMENT_STARTED", apply, STAFF, ORDER, "order", "cancelled", 3, "cancel")
        apply(STAFF, ORDER, "fulfillment", "shipped", 3, "ship")
        apply(STAFF, ORDER, "payment", "paid", 4, "pay")
        apply(STAFF, ORDER, "aftersales", "requested", 5, "return")
        apply(STAFF, ORDER, "aftersales", "approved", 6, "approve")
        self.assertEqual(self.store.order(STAFF, ORDER)["payment_state"], "paid")
        apply(STAFF, ORDER, "payment", "partially_refunded", 7, "refund")
        apply(STAFF, ORDER, "aftersales", "closed", 8, "close")
        self.assert_error(409, "INVALID_STATE_TRANSITION", apply, STAFF, ORDER, "payment", "authorized", 9, "bad")

    def test_concurrent_replay_stale_version_and_audit_outbox(self):
        self.seed()
        with ThreadPoolExecutor(max_workers=4) as pool:
            events = list(pool.map(lambda _: self.review(), range(4)))
        self.assertTrue(all(event == events[0] for event in events))
        self.assert_error(409, "IDEMPOTENCY_CONFLICT", self.review, "review", "rejected")
        self.assert_error(409, "COMMERCE_VERSION_CONFLICT", self.review, "different-key")
        self.assert_error(409, "INVALID_STATE_TRANSITION", self.review, "different-key", "confirmed", 2)
        self.assert_error(422, "INVALID_COMMERCE_REVIEW", self.review, "new", "confirmed", True)
        revoked = replace(STAFF, warehouses=(SECONDARY,))
        self.assert_error(404, "COMMERCE_ORDER_NOT_FOUND", self.store.review, revoked, ORDER,
                          {"state": "confirmed", "expected_version": 1}, "review")
        with self.store._connect("ro") as db:
            rows = db.execute("SELECT t.*, o.published_at FROM order_transition t JOIN outbox o USING (event_id)").fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["actor"], STAFF.actor)
            self.assertEqual((rows[0]["previous_state"], rows[0]["next_state"]), ("pending_review", "confirmed"))
            self.assertIsNone(rows[0]["published_at"])

    def test_failed_outbox_insert_rolls_back_state_and_audit(self):
        self.seed()
        with self.store._connect("rw") as db:
            db.execute("""CREATE TRIGGER outbox_failure BEFORE INSERT ON outbox
                          BEGIN SELECT RAISE(ABORT, 'synthetic fault'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.review()
        self.assertEqual(self.store.order(STAFF, ORDER)["version"], 1)
        with self.store._connect("ro") as db:
            self.assertEqual(db.execute("SELECT count(*) FROM order_transition").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
