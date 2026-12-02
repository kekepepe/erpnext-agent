"""Offline unit tests for Batch 14 commerce order filtering, exceptions, retry, and audit."""

from dataclasses import replace
import json
from pathlib import Path
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/hardware_erp"))
from hardware_erp.commerce.catalog import write_publication
from hardware_erp.commerce.model import Access, CommerceError
from hardware_erp.commerce.ops import list_audit, list_exceptions, retry_sync_cursor, validate_order_query
from hardware_erp.commerce.store import CommerceStore


FIXTURE = json.loads((ROOT / "phase0/expansion/commerce.fixtures.json").read_text(encoding="utf-8"))
COMPANY = FIXTURE["company_id"]
MAIN, SECONDARY = FIXTURE["warehouse_ids"]
CUSTOMER_A = FIXTURE["customer_accounts"]["b9.customer-a@synthetic.invalid"]
REVIEWER = Access("manager@example.invalid", "staff", COMPANY, (MAIN, SECONDARY), can_review=True)
STAFF_RO = Access("sales@example.invalid", "staff", COMPANY, (MAIN, SECONDARY), can_review=False)
WAREHOUSE = Access("stock@example.invalid", "warehouse", COMPANY, (MAIN,))
CUSTOMER = Access("buyer@example.invalid", "customer", COMPANY, (MAIN,), (CUSTOMER_A,))


class CommerceOpsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = CommerceStore(Path(temp.name) / "commerce.sqlite3")
        self.store.migrate()
        self.store.seed_synthetic(FIXTURE)

    def assert_error(self, status, code, fn, *args, **kwargs):
        with self.assertRaises(CommerceError) as raised:
            fn(*args, **kwargs)
        self.assertEqual((raised.exception.status, raised.exception.code), (status, code))

    def test_order_query_validation_and_role_filtering(self):
        # Customer rejects extra filter params
        self.assert_error(400, "INVALID_COMMERCE_QUERY", validate_order_query, CUSTOMER, {"channel_id": "synthetic-b2b"})
        # Warehouse rejects commercial filters
        self.assert_error(400, "INVALID_COMMERCE_QUERY", validate_order_query, WAREHOUSE, {"aftersales_state": "none"})
        self.assert_error(400, "INVALID_COMMERCE_QUERY", validate_order_query, WAREHOUSE, {"has_issues": "1"})
        # Invalid enum rejected
        self.assert_error(400, "INVALID_COMMERCE_QUERY", validate_order_query, REVIEWER, {"order_state": "invalid"})

        # Staff filtering by channel and search (external_order_no)
        _, _, flt = validate_order_query(REVIEWER, {"channel_id": "synthetic-external", "search": "EXT-DEMO"})
        res = self.store.orders(REVIEWER, filters=flt)
        self.assertEqual([r["id"] for r in res["orders"]], ["syn-order-ext-a"])
        self.assertIn("sales_order_id", res["orders"][0])
        self.assertEqual(res["orders"][0]["issue_count"], 0)

        # Warehouse search only matches order id, never external_order_no, and hides commercial fields
        _, _, wh_ext = validate_order_query(WAREHOUSE, {"search": "EXT-DEMO"})
        self.assertEqual(self.store.orders(WAREHOUSE, filters=wh_ext)["orders"], [])
        _, _, wh_id = validate_order_query(WAREHOUSE, {"search": "syn-order-ext"})
        wh_rows = self.store.orders(WAREHOUSE, filters=wh_id)["orders"]
        self.assertEqual([r["id"] for r in wh_rows], ["syn-order-ext-a"])
        self.assertNotIn("sales_order_id", wh_rows[0])
        self.assertNotIn("issue_count", wh_rows[0])

    def test_exceptions_retry_idempotency_and_unified_audit(self):
        # Seed a failed sync cursor, an intake issue, a read failure, a sales draft link, and a catalog op
        event = self.store.review(REVIEWER, "syn-order-b2b-a-r2", {"state": "confirmed", "expected_version": 1}, "rev-1")
        with self.store._transaction(write=True) as db:
            db.execute(
                """UPDATE sync_cursor SET status = 'failed', failure_count = 2, error_code = 'UPSTREAM_TIMEOUT',
                          updated_at = '2026-12-01T13:00:00.000+00:00'
                   WHERE channel_id = 'synthetic-external' AND warehouse_id = ? AND stream = 'orders'""",
                (MAIN,),
            )
            db.execute(
                "INSERT INTO order_receipt VALUES (?, ?, ?, ?, ?)",
                ("syn-order-b2b-a-r2", "digest-1", "REF-1", "{}", "[]"),
            )
            db.execute(
                "INSERT INTO order_receipt_line VALUES (?, ?, ?, ?, ?)",
                ("syn-order-b2b-a-r2", 1, "{}", "{}", "50"),
            )
            db.execute(
                "INSERT INTO order_receipt VALUES (?, ?, ?, ?, ?)",
                ("syn-order-ext-a", "digest-2", "REF-2", "{}", json.dumps([{"code": "PRICE_MISMATCH"}])),
            )
            db.execute(
                "INSERT INTO order_receipt_line VALUES (?, ?, ?, ?, ?)",
                ("syn-order-ext-a", 1, "{}", "{}", "50"),
            )
            db.execute(
                "INSERT INTO sales_draft_link VALUES (?, ?, ?, ?, ?, ?)",
                ("syn-order-b2b-a-r2", "COM-SO-TEST123", event["event_id"], "digest-1",
                 "2026-12-01T13:05:00.000+00:00", REVIEWER.actor),
            )
            db.execute(
                "INSERT INTO fulfillment_read_failure VALUES (?, ?, ?, ?, ?, ?)",
                ("fail-1", "syn-order-b2b-a-r2", REVIEWER.actor, "ful-key-1",
                 "NATIVE_FULFILLMENT_UNAVAILABLE", "2026-12-01T13:10:00.000+00:00"),
            )

        write_publication(self.store, REVIEWER, "synthetic-b2b", None, {"enabled": False}, "pub-off", lambda _: None)

        # Warehouse cannot access exceptions or audit
        self.assert_error(403, "COMMERCE_FORBIDDEN", list_exceptions, self.store, WAREHOUSE)
        self.assert_error(403, "COMMERCE_FORBIDDEN", list_audit, self.store, WAREHOUSE)

        # Order detail includes sales_order_id for staff, not warehouse
        staff_detail = self.store.order(STAFF_RO, "syn-order-b2b-a-r2")
        self.assertEqual(staff_detail["sales_order_id"], "COM-SO-TEST123")
        wh_detail = self.store.order(WAREHOUSE, "syn-order-b2b-a-r2")
        self.assertNotIn("sales_order_id", wh_detail)

        # Exceptions aggregate all 3 kinds
        exc = list_exceptions(self.store, STAFF_RO)
        self.assertEqual(exc["summary"]["sync_cursor_failures"], 1)
        self.assertEqual(exc["summary"]["intake_issues"], 1)
        self.assertEqual(exc["summary"]["fulfillment_failures"], 1)
        self.assertEqual(exc["summary"]["total"], 3)

        # Read-only staff cannot retry sync cursor
        retry_body = {"kind": "sync_cursor", "channel_id": "synthetic-external", "warehouse_id": MAIN, "stream": "orders"}
        self.assert_error(403, "COMMERCE_FORBIDDEN", retry_sync_cursor, self.store, STAFF_RO, retry_body, "retry-1")

        # Narrow-warehouse reviewer scoped out of secondary warehouse cannot edit synthetic-b2b (needs all warehouses)
        narrow = replace(REVIEWER, warehouses=(MAIN,))
        b2b_body = {"kind": "sync_cursor", "channel_id": "synthetic-b2b", "warehouse_id": MAIN, "stream": "orders"}
        self.assert_error(403, "COMMERCE_FORBIDDEN", retry_sync_cursor, self.store, narrow, b2b_body, "retry-narrow")

        # Authorized reviewer retries synthetic-external sync cursor idempotently
        retried = retry_sync_cursor(self.store, REVIEWER, retry_body, "retry-ext-1")
        self.assertEqual(retried["status"], "idle")
        self.assertEqual(retried["previous_status"], "failed")
        self.assertEqual(retried["previous_error_code"], "UPSTREAM_TIMEOUT")
        self.assertEqual(retry_sync_cursor(self.store, REVIEWER, retry_body, "retry-ext-1"), retried)
        self.assert_error(409, "IDEMPOTENCY_CONFLICT", retry_sync_cursor, self.store, REVIEWER,
                          {**retry_body, "stream": "other"}, "retry-ext-1")

        # Sync cursor failure cleared from exceptions
        exc_after = list_exceptions(self.store, REVIEWER)
        self.assertEqual(exc_after["summary"]["sync_cursor_failures"], 0)
        self.assertEqual(exc_after["summary"]["total"], 2)

        # Unified audit contains all categories
        audit_all = list_audit(self.store, REVIEWER)
        categories = {ev["category"] for ev in audit_all["events"]}
        self.assertTrue({"order_review", "sales_draft", "failure", "catalog", "exception_retry"} <= categories)
        retry_audit = list_audit(self.store, REVIEWER, category="exception_retry")
        self.assertEqual(len(retry_audit["events"]), 1)
        self.assertEqual(retry_audit["events"][0]["action"], "sync_cursor_retry")


if __name__ == "__main__":
    unittest.main()
