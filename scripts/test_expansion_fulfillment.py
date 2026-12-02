"""Batch 13 deterministic discrepancy and transaction probes."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import sqlite3
import tempfile
from pathlib import Path
import unittest

from test_expansion_commerce import FIXTURE, ORDER, STAFF
from hardware_erp.commerce.fulfillment import detail, fulfill_command, project
from hardware_erp.commerce.model import CommerceError
from hardware_erp.commerce.store import CommerceStore


class FulfillmentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = CommerceStore(Path(temp.name) / "fulfillment.sqlite3")
        self.store.migrate()
        self.store.seed_synthetic(FIXTURE)
        self.store.review(STAFF, ORDER, {"state": "confirmed", "expected_version": 1}, "confirm")
        self.reads = 0

    def read(self, order, lines, link, previous):
        self.reads += 1
        return {"association": "missing", "documents": [], "updated_at": None, "docstatus": None, "id": None,
                "status": None, "quantities_complete": False, "differences": [{"code": "SALES_ORDER_LINK_MISSING"}]}

    def refresh(self, key, *, access=STAFF, version=2, reader=None):
        return fulfill_command(self.store, access, ORDER, "refresh", {"expected_version": version}, key,
                               reader or self.read, lambda *args: None)

    def detail(self):
        with self.store._transaction() as db:
            return detail(self.store, db, STAFF, ORDER, lambda *args: None, with_audit=True)

    def test_concurrent_refresh_idempotency_and_replay_after_scope_loss(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(self.refresh, ["refresh", "refresh"]))
        self.assertEqual(replies[0], replies[1])
        self.assertEqual(self.reads, 1)
        self.assertEqual(self.detail()["snapshot"]["differences"], [{"code": "SALES_ORDER_LINK_MISSING"}])
        with self.assertRaises(CommerceError) as raised:
            self.refresh("refresh", version=3)
        self.assertEqual(raised.exception.code, "IDEMPOTENCY_CONFLICT")
        with self.assertRaises(CommerceError) as raised:
            self.refresh("next")
        self.assertEqual(raised.exception.code, "COMMERCE_VERSION_CONFLICT")
        with self.assertRaises(CommerceError) as raised:
            self.refresh("refresh", access=replace(STAFF, customers=("other",)))
        self.assertEqual(raised.exception.status, 404)
        with self.store._transaction() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM fulfillment_snapshot").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM outbox WHERE event_id = ?",
                                        (replies[0]["event_id"],)).fetchone()[0], 1)

    def test_failed_observation_audits_without_consuming_retry_key(self):
        def unavailable(*args):
            raise CommerceError(503, "NATIVE_FULFILLMENT_UNAVAILABLE", "synthetic failure")

        first = self.refresh("first")
        previous = self.detail()["snapshot"]
        with self.assertRaises(CommerceError):
            self.refresh("retry", version=first["version"], reader=unavailable)
        after = self.detail()
        self.assertEqual(after["snapshot"], previous)
        self.assertEqual(after["version"], first["version"])
        self.assertEqual(after["read_failures"][0]["code"], "NATIVE_FULFILLMENT_UNAVAILABLE")
        self.assertEqual(self.refresh("retry", version=first["version"])["version"], first["version"] + 1)
        self.assertEqual(len(self.detail()["audit"]), 2)

    def test_outbox_failure_rolls_back_snapshot_transition_and_version(self):
        with self.store._transaction(write=True) as db:
            db.execute("""CREATE TRIGGER fail_outbox BEFORE INSERT ON outbox
                          BEGIN SELECT RAISE(ABORT, 'injected outbox failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.refresh("retry")
        self.assertEqual(self.detail()["version"], 2)
        self.assertIsNone(self.detail()["snapshot"])
        self.assertFalse(self.detail()["audit"])
        with self.store._transaction(write=True) as db:
            db.execute("DROP TRIGGER fail_outbox")
        self.assertEqual(self.refresh("retry")["version"], 3)

    def test_over_shipment_and_over_return_by_original_delivery_and_order_line(self):
        order = self.store.order(STAFF, ORDER)
        lines = order["lines"]
        line = lines[0]
        row = {"line_number": line["line_number"], "native_line_id": "d-line", "stock_uom": line["stock_uom"],
               "quantity": "101", "original_line_id": None}
        docs = [
            {"id": "delivery", "docstatus": 1, "is_return": False, "lines": [row]},
            {"id": "return", "return_against": "delivery", "docstatus": 1, "is_return": True,
             "lines": [{**row, "quantity": "102", "native_line_id": "r-line", "original_line_id": "d-line"}]},
            {"id": "cancelled", "docstatus": 2, "is_return": False, "lines": [{**row, "quantity": "80"}]},
        ]
        native = {**self.read(None, None, None, None), "association": "linked", "docstatus": 1, "status": "To Bill",
                  "quantities_complete": True, "documents": docs, "differences": []}
        snapshot = project(order, lines, native, None, "2026-12-01T12:00:00Z")
        self.assertEqual(snapshot["fulfillment_state"], "shipped")
        self.assertEqual(snapshot["payment_state"], "unpaid")
        self.assertEqual((snapshot["lines"][0]["shipped"], snapshot["lines"][0]["returned"]), ("101", "102"))
        self.assertEqual({row["code"] for row in snapshot["differences"]},
                         {"OVER_SHIPPED", "OVER_RETURNED", "EXCESS_RETURN_AGAINST_DELIVERY"})
        print("FULFILLMENT_SOURCE_DIFFERENCES " + json.dumps(snapshot["differences"]))
