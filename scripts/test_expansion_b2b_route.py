"""Offline unit tests for standalone /b2b-order website route authorization and isolation."""

import importlib.util
import json
import os
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parent.parent
ROUTE_FILE = ROOT / "apps/erpnext_zh/erpnext_zh/www/b2b_order.py"


class _FakeRedirect(Exception):
    pass


class _FakeContext(dict):
    def __getattr__(self, key):
        return self.get(key)

    def __setattr__(self, key, value):
        self[key] = value


def _load_route_module(fake_frappe):
    spec = importlib.util.spec_from_file_location("b2b_order_route_test", ROUTE_FILE)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"frappe": fake_frappe}):
        spec.loader.exec_module(module)
    return module


def _make_fake_frappe(user="Guest", user_type="Website User", full_name="Synthetic Buyer"):
    mod = types.ModuleType("frappe")
    mod.Redirect = _FakeRedirect
    mod.session = types.SimpleNamespace(user=user)
    mod.local = types.SimpleNamespace(flags=types.SimpleNamespace(redirect_location=None))

    class _DB:
        @staticmethod
        def get_value(doctype, name, fields, as_dict=False):
            if doctype == "User":
                return {"user_type": user_type, "full_name": full_name}
            return None

    mod.db = _DB()
    return mod


class B2BOrderRouteTest(unittest.TestCase):
    def test_disabled_flag_returns_404_without_leaking_data(self):
        fake = _make_fake_frappe(user="b9.customer-a@synthetic.invalid")
        mod = _load_route_module(fake)
        ctx = _FakeContext()
        with patch.dict(os.environ, {"ERP_EXPANSION_COMMERCE": "0"}, clear=False):
            mod.get_context(ctx)
        self.assertEqual(ctx.http_status_code, 404)
        boot = json.loads(ctx.bootstrap_json)
        self.assertEqual(boot["accessState"], "disabled")
        self.assertEqual(boot["deniedCode"], "COMMERCE_DISABLED")
        self.assertIsNone(boot["userEmail"])

    def test_guest_redirects_to_login(self):
        fake = _make_fake_frappe(user="Guest")
        mod = _load_route_module(fake)
        ctx = _FakeContext()
        with patch.dict(os.environ, {"ERP_EXPANSION_COMMERCE": "1"}, clear=False):
            with self.assertRaises(_FakeRedirect):
                mod.get_context(ctx)
        self.assertEqual(fake.local.flags.redirect_location, "/login?redirect-to=/b2b-order")

    def test_system_user_or_unbound_website_user_receives_403_denied(self):
        for email, utype, expected_sys in (
            ("p0.sales@example.invalid", "System User", True),
            ("unbound@synthetic.invalid", "Website User", False),
        ):
            fake = _make_fake_frappe(user=email, user_type=utype, full_name="Test User")
            mod = _load_route_module(fake)
            ctx = _FakeContext()
            with patch.dict(os.environ, {"ERP_EXPANSION_COMMERCE": "1"}, clear=False):
                with patch.object(mod, "_authorize_b2b_customer", return_value=(False, "COMMERCE_FORBIDDEN", "denied")):
                    mod.get_context(ctx)
            self.assertEqual(ctx.http_status_code, 403)
            boot = json.loads(ctx.bootstrap_json)
            self.assertEqual(boot["accessState"], "denied")
            self.assertEqual(boot["isSystemUser"], expected_sys)
            for forbidden in ("customer_id", "warehouse_id", "company_id", "item_id", "csrf_token"):
                self.assertNotIn(forbidden, boot)

    def test_authorized_customer_gets_200_and_zero_internal_identifiers(self):
        fake = _make_fake_frappe(
            user="b9.customer-a@synthetic.invalid",
            user_type="Website User",
            full_name="Synthetic Buyer <A>",
        )
        mod = _load_route_module(fake)
        ctx = _FakeContext()
        with patch.dict(os.environ, {"ERP_EXPANSION_COMMERCE": "1"}, clear=False):
            with patch.object(mod, "_authorize_b2b_customer", return_value=(True, None, "合成 B2B")):
                mod.get_context(ctx)
        self.assertEqual(ctx.http_status_code, 200)
        self.assertNotIn("<", ctx.bootstrap_json)
        boot = json.loads(ctx.bootstrap_json)
        self.assertEqual(boot["accessState"], "allowed")
        self.assertEqual(boot["channelId"], "synthetic-b2b")
        self.assertEqual(boot["userEmail"], "b9.customer-a@synthetic.invalid")
        self.assertFalse(boot["isSystemUser"])
        for forbidden in ("customer_id", "warehouse_id", "company_id", "item_id", "price_list", "csrf_token"):
            self.assertNotIn(forbidden, boot)


if __name__ == "__main__":
    unittest.main()
