"""Fixed-clock and authorization regression for the synthetic catalog."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import sqlite3
import tempfile
import unittest
from pathlib import Path

from test_expansion_commerce import FIXTURE, STAFF, CommerceStore

from hardware_erp.commerce.catalog import (RESERVATIONS, availability, get_catalog_inputs, quantity,
                                           write_publication)
from hardware_erp.commerce.model import Access, CommerceError


NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
CHANNEL = "synthetic-b2b"
SKU = "SYN-SCREW-BOX"
MAIN, SECONDARY = FIXTURE["warehouse_ids"]
CUSTOMER_A = next(iter(FIXTURE["customer_accounts"].values()))
BUYER = Access("buyer", "customer", STAFF.company, (MAIN, SECONDARY), (CUSTOMER_A,))


def observation(actual, age=0, **reservations):
    return {"observed_at": NOW - timedelta(seconds=age), "row": {
        "actual_qty": actual, **dict.fromkeys(RESERVATIONS, "0"), **reservations,
    }}


class CatalogTests(unittest.TestCase):
    def test_exact_fractional_buffer_reserved_and_pack_floor(self):
        result = availability({"units_per_pack": "2.25"}, Decimal("0.125"), Decimal(3),
                              [observation("8", reserved_qty="0.5", reserved_stock="0.625")], NOW)
        self.assertEqual((result["status"], result["max_quantity"]), ("available", "3"))
        result = availability({"units_per_pack": "2.25"}, Decimal("0.126"), Decimal(3),
                              [observation("8", reserved_qty="0.5", reserved_stock="0.625")], NOW)
        self.assertEqual((result["status"], result["max_quantity"]), ("out_of_stock", "2"))

    def test_warehouses_not_pooled(self):
        result = availability({"units_per_pack": "50"}, Decimal(0), Decimal(2),
                              [observation(99), observation(99)], NOW)
        self.assertEqual((result["status"], result["max_quantity"]), ("out_of_stock", "1"))

    def test_zero_missing_stale_and_fresh_failed_are_distinct(self):
        for observations, expected in (
            ([observation(0)], ("out_of_stock", "0")),
            ([observation(1000), None], ("unknown", None)),
            ([observation(1000, age=60)], ("stale", None)),
            ([{"observed_at": NOW, "row": None}], ("unknown", None)),
            ([{"observed_at": NOW - timedelta(seconds=61), "row": None}], ("stale", None)),
        ):
            with self.subTest(expected=expected):
                result = availability({"units_per_pack": "50"}, Decimal(0), Decimal(2), observations, NOW)
                self.assertEqual((result["status"], result["max_quantity"]), expected)

    def test_quantity_requires_whole_positive_sales_units(self):
        self.assertEqual(quantity("2"), Decimal(2))
        for value in ("0", "1.5", "NaN", "1e2", "001", "1000000000", 2):
            with self.subTest(value=value), self.assertRaises(CommerceError):
                quantity(value)

    def test_upgrade_v1_preserves_rows_and_seeds_idempotently(self):
        with tempfile.TemporaryDirectory() as folder:
            store = CommerceStore(Path(folder) / "catalog.sqlite3")
            with sqlite3.connect(store.path) as db:
                ddl = Path(__file__).resolve().parents[1] / (
                    "apps/hardware_erp/hardware_erp/commerce/migrations/001.ddl")
                db.executescript(ddl.read_text())
                db.execute("PRAGMA user_version = 1")
                db.execute("INSERT INTO channel VALUES (?, ?, 'internal_b2b', 'retained', 0, 'a', 'a', 'a')",
                           (CHANNEL, STAFF.company))
            self.assertEqual(store.migrate(), {"schema_version": 5, "applied": [2, 3, 4, 5]})
            store.seed_synthetic(FIXTURE)
            self.assertFalse(any(store.seed_synthetic(FIXTURE).values()))
            self.assertEqual(store.migrate()["applied"], [])
            channel, warehouses, _, rows, _ = get_catalog_inputs(store, BUYER, CHANNEL)
            self.assertFalse(channel["enabled"])
            self.assertEqual(channel["label"], "retained")
            self.assertEqual((warehouses, rows), ((MAIN,), []))

    def test_scope_before_replay_and_customer_channel_grants(self):
        with tempfile.TemporaryDirectory() as folder:
            store = CommerceStore(Path(folder) / "catalog.sqlite3")
            store.migrate()
            store.seed_synthetic(FIXTURE)
            _, warehouses, _, _, _ = get_catalog_inputs(store, BUYER, CHANNEL)
            self.assertEqual(warehouses, (MAIN,))
            for access, channel in ((BUYER, "synthetic-external"), (
                Access("buyer", "customer", STAFF.company, (SECONDARY,), (CUSTOMER_A,)), CHANNEL
            )):
                with self.assertRaises(CommerceError) as error:
                    get_catalog_inputs(store, access, channel)
                self.assertEqual(error.exception.status, 404)
            first = write_publication(store, STAFF, CHANNEL, None, {"enabled": False}, "key", None)
            self.assertEqual(write_publication(store, STAFF, CHANNEL, None, {"enabled": False}, "key", None), first)
            restricted = Access(STAFF.actor, "staff", STAFF.company, (MAIN,), can_review=True)
            with self.assertRaises(CommerceError) as error:
                write_publication(store, restricted, CHANNEL, None, {"enabled": False}, "key", None)
            self.assertEqual(error.exception.status, 403)
