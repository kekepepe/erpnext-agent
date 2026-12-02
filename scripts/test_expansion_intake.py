"""Order intake validation, transaction and time-window tests without Frappe."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hmac
import json
from pathlib import Path
import tempfile
import unittest

from test_expansion_commerce import CUSTOMER_A, CUSTOMER_B, FIXTURE, MAIN, SECONDARY, STAFF
from hardware_erp.commerce.catalog import RESERVATIONS, availability
from hardware_erp.commerce.intake import check_signature, receive_order
from hardware_erp.commerce.model import CommerceError
from hardware_erp.commerce.store import CommerceStore


B2B, MOCK = "synthetic-b2b", "synthetic-external"
ORDERS = json.loads((Path(__file__).resolve().parents[1] /
                     "phase0/expansion/commerce.intake.fixtures.json").read_text())
BUYER = replace(STAFF, actor="buyer-a", role="customer", customers=(CUSTOMER_A,), can_review=False)
NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)


class IntakeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = CommerceStore(Path(temp.name) / "commerce.sqlite3")
        self.store.migrate()
        self.store.seed_synthetic(FIXTURE)
        self.body = deepcopy(ORDERS[B2B])
        self.price = "32.5"

    def snapshot(self, channel, mapping, policy, warehouse, requested):
        row = {"actual_qty": "501", **dict.fromkeys(RESERVATIONS, "0")}
        stock = availability(mapping, Decimal(1), requested,
                             [{"row": row, "observed_at": NOW}], NOW)
        return {"label": "合成商品", "price": {"unit_price": self.price, "currency": "CNY",
                                             "uom": "Box", "source": "party_price"}, "availability": stock}

    def receive(self, key="intake-1", *, body=None, access=BUYER, channel=B2B, snapshot=None):
        return receive_order(self.store, access, channel, self.body if body is None else body,
                             key, FIXTURE["mock_receivers"].get(channel), snapshot or self.snapshot)

    def error(self, code, callback, *args, **kwargs):
        with self.assertRaises(CommerceError) as caught:
            callback(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)

    def test_concurrent_replay_and_scoped_snapshot(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(self.receive, ("same", "other", "same", "other")))
        receipt = results[0]
        self.assertTrue(all(result == receipt for result in results))
        self.assertEqual(receipt["issues"], [])
        order = self.store.order(STAFF, receipt["order_id"])
        self.assertEqual(order["warehouse_id"], MAIN)
        self.assertEqual(order["shipping_address"], self.body["shipping_address"])
        self.assertEqual(order["source_reference"], self.body["source_reference"])
        self.assertEqual(order["lines"][0]["quote"]["unit_price"], "32.5")
        self.assertEqual(order["lines"][0]["units_per_pack"], "50")
        self.assertNotIn("shipping_address", self.store.order(BUYER, order["id"]))
        with self.store._transaction() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM order_receipt").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM order_intake_attempt").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 1)
        self.error("CATALOG_NOT_FOUND", self.receive, "same", access=replace(BUYER, warehouses=(SECONDARY,)))
        self.error("COMMERCE_ORDER_NOT_FOUND", self.receive, "same",
                   access=replace(BUYER, actor="buyer-b", customers=(CUSTOMER_B,)))

    def test_conflicts_are_deduplicated_and_repricing_preserves_previous_snapshot(self):
        first = self.receive()
        self.body["total_amount"] = "70"
        self.error("IDEMPOTENCY_CONFLICT", self.receive)
        self.error("IDEMPOTENCY_CONFLICT", self.receive)
        self.error("SOURCE_REVISION_CONFLICT", self.receive, "different")
        original = self.store.order(STAFF, first["order_id"])
        self.assertEqual({issue["code"] for issue in original["intake_conflicts"]},
                         {"IDEMPOTENCY_CONFLICT", "SOURCE_REVISION_CONFLICT"})
        self.assertEqual(len(original["intake_conflicts"]), 2)
        self.body.update(source_revision=2, source_reference="B11-CHANGED")
        self.body["lines"][0].update(unit_price="35", line_amount="70")
        self.price = "35"
        revision = self.receive("revision")
        self.assertEqual(revision["issues"], [])
        self.assertNotEqual(revision["order_id"], first["order_id"])
        self.assertEqual(self.store.order(STAFF, first["order_id"])["lines"][0]["quote"]["unit_price"], "32.5")
        self.assertEqual(self.store.order(STAFF, revision["order_id"])["lines"][0]["quote"]["unit_price"], "35")
        review = {"state": "confirmed", "expected_version": 1}
        self.error("SOURCE_REVISION_SUPERSEDED", self.store.review, STAFF, first["order_id"], review, "review")
        self.store.review(STAFF, revision["order_id"], review, "review")
        self.body["source_revision"] = 3
        self.error("SOURCE_REVISION_BLOCKED", self.receive, "late-revision")

    def test_stale_partial_and_amount_discrepancies_remain_pending(self):
        self.body["lines"][0].update(units_per_pack="49", unit_price="30", line_amount="55")
        self.body["lines"].append({**self.body["lines"][0], "sku": "UNKNOWN-SKU", "line_amount": "60"})
        self.body["total_amount"] = "115.01"

        def stale(channel, mapping, policy, warehouse, requested):
            snapshot = self.snapshot(channel, mapping, policy, warehouse, requested)
            snapshot["availability"] = availability(mapping, Decimal(1), requested,
                [{"row": None, "observed_at": NOW - timedelta(seconds=60)}], NOW)
            return snapshot

        receipt = self.receive(snapshot=stale)
        self.assertEqual(receipt["initial_state"], "pending_review")
        self.assertEqual({issue["code"] for issue in receipt["issues"]}, {
            "stale", "unknown_sku", "partial_match", "packaging_mismatch", "price_mismatch",
            "total_amount_mismatch", "line_amount_mismatch",
        })
        order = self.store.order(STAFF, receipt["order_id"])
        known, unknown = order["lines"]
        self.assertEqual((known["submitted_units_per_pack"], known["units_per_pack"]), ("49", "50"))
        self.assertIsNone(known["availability"]["max_quantity"])
        self.assertIsNone(unknown["item_id"])
        self.assertIsNone(unknown["quote"])
        self.error("ORDER_INTAKE_ISSUES", self.store.review, STAFF, order["id"],
                   {"state": "confirmed", "expected_version": 1}, "review")
        self.assertEqual(self.receive(), receipt)

    def test_validation_and_rollback_on_snapshot_failure(self):
        cases = (("version", 2, "UNSUPPORTED_ORDER_VERSION"), ("external_order_no", "", "INVALID_ORDER_REQUEST"),
                 ("source_revision", False, "INVALID_ORDER_REQUEST"), ("customer_id", "forged", "INVALID_ORDER_REQUEST"),
                 ("shipping_address", None, "INVALID_ORDER_REQUEST"), ("currency", "USD", "ORDER_CURRENCY_MISMATCH"))
        for field, value, code in cases:
            with self.subTest(field=field):
                self.error(code, self.receive, body={**self.body, field: value})
        self.error("INVALID_ORDER_REQUEST", self.receive, body={**self.body, "lines": self.body["lines"] * 2})

        def failed_snapshot(*args):
            raise RuntimeError("synthetic source error")

        with self.assertRaises(RuntimeError):
            self.receive(snapshot=failed_snapshot)
        self.assertFalse(self.receive()["issues"])

    def test_two_channel_identities_and_timestamp_bound_signature(self):
        mock = deepcopy(ORDERS[MOCK])
        mock["external_order_no"] = self.body["external_order_no"]
        self.assertNotEqual(self.receive()["order_id"],
                            self.receive(body=mock, access=STAFF, channel=MOCK)["order_id"])
        self.error("CATALOG_NOT_FOUND", self.receive, body=mock, channel=MOCK)
        self.error("COMMERCE_FORBIDDEN", self.receive, body=mock, channel=MOCK,
                   access=replace(STAFF, customers=(CUSTOMER_B,)))
        raw, key, secret = b"{}", "mock-intake", "ephemeral-test-value"
        at = str(int(NOW.timestamp()))
        message = b"\n".join((b"commerce-order-v1", MOCK.encode(), key.encode(), at.encode(), raw))
        signed = hmac.digest(secret.encode(), message, "sha256").hex()
        check_signature(secret, MOCK, key, at, signed, raw, NOW)
        self.error("MOCK_SIGNATURE_INVALID", check_signature, secret, MOCK, key, at, signed, b'{"changed": 1}', NOW)
        self.error("MOCK_SIGNATURE_INVALID", check_signature, secret, MOCK, "other", at, signed, raw, NOW)
        self.error("MOCK_MESSAGE_EXPIRED", check_signature, secret, MOCK, key, at, signed, raw,
                   NOW - timedelta(seconds=301))
        self.error("MOCK_MESSAGE_EXPIRED", check_signature, secret, MOCK, key, at, signed, raw,
                   NOW + timedelta(seconds=301))


if __name__ == "__main__":
    unittest.main()
