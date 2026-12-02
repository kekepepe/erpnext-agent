"""Offline unit tests for Batch 4 workbench expansion context and synthetic preview routes."""

import importlib.util
import json
import os
import sys
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
WORKBENCH_PATH = ROOT / "apps/erpnext_zh/erpnext_zh/workbench.py"
PILOT_PATH = ROOT / "scripts/phase0-pilot-api.py"


class ExpansionWorkbenchTests(unittest.TestCase):
    def _load_workbench(self, native_access=None, roles=None, readable_doctypes=None):
        readable = set(readable_doctypes or [])
        frappe = types.SimpleNamespace(
            whitelist=lambda: lambda fn: fn,
            session=types.SimpleNamespace(user="stock@example.invalid"),
            PermissionError=PermissionError,
            throw=Mock(side_effect=PermissionError),
            db=types.SimpleNamespace(get_value=Mock(return_value="System User")),
            has_permission=Mock(side_effect=lambda dt, ptype="read": ptype == "read" and dt in readable),
            get_roles=Mock(return_value=list(roles or [])),
            get_doc=Mock(return_value=types.SimpleNamespace(disabled=False, ref_doctype="GL Entry", is_permitted=lambda: False)),
            get_meta=Mock(return_value=types.SimpleNamespace(issingle=False)),
            get_list=Mock(return_value=[]),
            _=lambda value: value,
        )
        native_mod = types.ModuleType("hardware_erp.expansion_reports_native")

        class FakeLedger:
            def __init__(self, user, company, warehouses):
                self.user = user
                self.company = company
                self.warehouses = warehouses

            def authorize(self, metric):
                return native_access

        native_mod.NativeLedger = FakeLedger
        pkg = types.ModuleType("hardware_erp")
        pkg.expansion_reports_native = native_mod

        patcher = patch.dict(sys.modules, {
            "frappe": frappe,
            "hardware_erp": pkg,
            "hardware_erp.expansion_reports_native": native_mod,
        })
        patcher.start()
        self.addCleanup(patcher.stop)
        spec = importlib.util.spec_from_file_location("expansion_workbench_target", WORKBENCH_PATH)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_expansion_disabled_by_default(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ERP_EXPANSION_WORKBENCH_HOME", None)
            mod = self._load_workbench(native_access={"scope": {"company": ["C1"], "warehouse": ["W1"]}, "actions": ["summary"]})
            ctx = mod.get_context()
            self.assertNotIn("expansion", ctx)

    def test_expansion_enabled_exposes_native_mode_and_respects_role_denial(self):
        env = {
            "ERP_EXPANSION_WORKBENCH_HOME": "1",
            "ERP_EXPANSION_REPORTS_COMPANY": "Phase Zero Hardware Trading Demo",
            "ERP_EXPANSION_REPORTS_WAREHOUSES": '["P0 Main Warehouse - PZH"]',
        }
        with patch.dict(os.environ, env, clear=False):
            allowed_mod = self._load_workbench(native_access={
                "role": "warehouse",
                "scope": {"company": ["Phase Zero Hardware Trading Demo"], "warehouse": ["P0 Main Warehouse - PZH"]},
                "actions": ["summary", "drill", "export"],
                "denied_fields": [],
            })
            ctx = allowed_mod.get_context()
            exp = ctx["expansion"]
            self.assertTrue(exp["enabled"])
            self.assertEqual(exp["data_mode"], "native")
            self.assertEqual(exp["native_metrics"], ["warehouse.movements"])
            self.assertEqual(exp["allowed_domains"], ["warehouse"])
            self.assertTrue(exp["can_export"])

            denied_mod = self._load_workbench(native_access=None)
            denied_exp = denied_mod.get_context()["expansion"]
            self.assertEqual(denied_exp["allowed_domains"], [])
            self.assertEqual(denied_exp["scope"], {"company": [], "warehouse": []})
            self.assertFalse(denied_exp["can_export"])

            sales_mod = self._load_workbench(
                native_access=None,
                roles=["Sales User"],
                readable_doctypes=["Sales Order"],
            )
            sales_exp = sales_mod.get_context()["expansion"]
            self.assertEqual(sales_exp["allowed_domains"], ["sales"])
            self.assertEqual(sales_exp["native_metrics"], ["warehouse.movements"])

            purchase_mod = self._load_workbench(
                native_access=None,
                roles=["Purchase User"],
                readable_doctypes=["Purchase Order"],
            )
            purchase_exp = purchase_mod.get_context()["expansion"]
            self.assertEqual(purchase_exp["allowed_domains"], ["purchase"])
            self.assertEqual(purchase_exp["native_metrics"], ["warehouse.movements"])

            finance_mod = self._load_workbench(
                native_access=None,
                roles=["Accounts User"],
                readable_doctypes=["Sales Invoice", "Purchase Invoice"],
            )
            finance_exp = finance_mod.get_context()["expansion"]
            self.assertEqual(finance_exp["allowed_domains"], ["finance"])
            self.assertEqual(finance_exp["native_metrics"], ["warehouse.movements"])

            r1_finance_mod = self._load_workbench(
                native_access=None,
                roles=["R1财务复核"],
                readable_doctypes=["Purchase Invoice"],
            )
            self.assertEqual(r1_finance_mod.get_context()["expansion"]["allowed_domains"], ["finance"])
            self.assertFalse(r1_finance_mod.get_context()["expansion"]["realtime_enabled"])

            with patch.dict(os.environ, {"ERP_EXPANSION_REALTIME": "1"}, clear=False):
                rt_mod = self._load_workbench(native_access={
                    "role": "warehouse",
                    "scope": {"company": ["Phase Zero Hardware Trading Demo"], "warehouse": ["P0 Main Warehouse - PZH"]},
                    "actions": ["summary", "drill", "export"],
                    "denied_fields": [],
                })
                rt_exp = rt_mod.get_context()["expansion"]
                self.assertTrue(rt_exp["realtime_enabled"])
                self.assertEqual(rt_exp["realtime_endpoint"], "/api/business/v1/realtime/subscriptions")
                self.assertEqual(rt_exp["realtime_actions_endpoint"], "/api/business/v1/realtime/actions")
                self.assertEqual(rt_exp["realtime_sources"], ["stock_ledger"])
                self.assertEqual(rt_exp["realtime_poll_seconds"], 30)
                self.assertEqual(rt_exp["realtime_stale_seconds"], 60)

    def test_commerce_context_gate_and_role_visibility(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ERP_EXPANSION_COMMERCE", None)
            mod = self._load_workbench()
            self.assertNotIn("commerce", mod.get_context())

        class FakeCommerceError(Exception):
            pass

        fake_native = types.ModuleType("hardware_erp.commerce.native")
        fake_native.fixture = lambda: {"company_id": "C1", "warehouse_ids": ["W1"]}
        fake_native.resolve_access = lambda _u, _c: types.SimpleNamespace(
            actor="mgr@example.invalid", role="staff", company="C1", warehouses=("W1",), can_review=True
        )
        fake_model = types.ModuleType("hardware_erp.commerce.model")
        fake_model.CommerceError = FakeCommerceError
        fake_commerce = types.ModuleType("hardware_erp.commerce")

        with patch.dict(os.environ, {"ERP_EXPANSION_COMMERCE": "1"}, clear=False):
            with patch.dict(sys.modules, {
                "hardware_erp.commerce": fake_commerce,
                "hardware_erp.commerce.model": fake_model,
                "hardware_erp.commerce.native": fake_native,
            }):
                mod = self._load_workbench()
                ctx = mod.get_context()
                self.assertTrue(ctx["commerce"]["enabled"])
                self.assertEqual(ctx["commerce"]["role"], "staff")
                self.assertTrue(ctx["commerce"]["can_review"])

                fake_native.resolve_access = lambda _u, _c: (_ for _ in ()).throw(FakeCommerceError("denied"))
                denied_ctx = mod.get_context()
                self.assertNotIn("commerce", denied_ctx)


class SyntheticHomeRouteTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("phase0_pilot_api_b4", PILOT_PATH)
        self.pilot = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.pilot)

    def _start_server(self, actor="management", health="ok"):
        server = self.pilot.PilotServer(("127.0.0.1", 0), actor, report_health=health)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        return server, f"http://127.0.0.1:{server.server_port}"

    def _get(self, url, headers=None):
        req = Request(url, headers=headers or {})
        try:
            resp = urlopen(req, timeout=2)
        except HTTPError as err:
            resp = err
        with resp:
            return resp.status, resp.read()

    def test_synthetic_home_context_assets_and_traversal_block(self):
        server, origin = self._start_server("management")
        status, html = self._get(f"{origin}/expansion-home")
        self.assertEqual(status, 200)
        self.assertIn(server.report_token.encode(), html)

        # Context requires bearer token
        status, _ = self._get(f"{origin}/api/business/v1/reports/context")
        self.assertEqual(status, 401)
        status, raw = self._get(
            f"{origin}/api/business/v1/reports/context",
            headers={"Authorization": f"Bearer {server.report_token}"},
        )
        self.assertEqual(status, 200)
        data = json.loads(raw)["data"]
        self.assertEqual(data["data_mode"], "synthetic")
        self.assertEqual(data["role"], "management")
        self.assertIn("management", data["allowed_domains"])

        # Dedicated Sales and Purchase preview entrypoints
        status, sales_html = self._get(f"{origin}/expansion-sales")
        self.assertEqual(status, 200)
        self.assertIn(b'content="sales_analytics"', sales_html)
        self.assertIn(server.report_token.encode(), sales_html)

        status, purchase_html = self._get(f"{origin}/expansion-purchase")
        self.assertEqual(status, 200)
        self.assertIn(b'content="purchase_analytics"', purchase_html)
        self.assertIn(server.report_token.encode(), purchase_html)

        # Dedicated Inventory, Finance and Realtime preview entrypoints
        status, inv_html = self._get(f"{origin}/expansion-inventory")
        self.assertEqual(status, 200)
        self.assertIn(b'content="inventory_analytics"', inv_html)
        self.assertIn(server.report_token.encode(), inv_html)

        status, fin_html = self._get(f"{origin}/expansion-finance")
        self.assertEqual(status, 200)
        self.assertIn(b'content="finance_analytics"', fin_html)
        self.assertIn(server.report_token.encode(), fin_html)

        status, rt_html = self._get(f"{origin}/expansion-realtime")
        self.assertEqual(status, 200)
        self.assertIn(b'content="realtime_workbench"', rt_html)
        self.assertIn(server.report_token.encode(), rt_html)

        # Asset serving and path traversal rejection
        status, js_bytes = self._get(f"{origin}/assets/erpnext_zh/expansion/dashboard.js")
        self.assertEqual(status, 200)
        self.assertIn(b"hardware_expansion_dashboard", js_bytes)
        status, rt_js_bytes = self._get(f"{origin}/assets/erpnext_zh/expansion/realtime_client.js")
        self.assertEqual(status, 200)
        self.assertIn(b"hardware_expansion_realtime", rt_js_bytes)
        status, _ = self._get(f"{origin}/assets/erpnext_zh/expansion/../../workbench.py")
        self.assertEqual(status, 404)

    def _post_json(self, url, body, headers=None):
        req = Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", **(headers or {})},
            method="POST",
        )
        try:
            resp = urlopen(req, timeout=2)
        except HTTPError as err:
            resp = err
        with resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_realtime_actions_permissions_and_audit_boundaries(self):
        # 1. warehouse: can view & acknowledge low_stock, cannot assign/retry or cross-warehouse
        wh_server, wh_origin = self._start_server("warehouse")
        wh_headers = {"Authorization": f"Bearer {wh_server.report_token}"}
        status, _ = self._get(f"{wh_origin}/api/business/v1/realtime/actions")
        self.assertEqual(status, 401)
        status, raw = self._get(f"{wh_origin}/api/business/v1/realtime/actions", headers=wh_headers)
        self.assertEqual(status, 200)
        perms = json.loads(raw)["data"]["permissions"]
        self.assertTrue(perms["low_stock"]["view"] and perms["low_stock"]["acknowledge"])
        self.assertFalse(perms["low_stock"]["assign"])
        self.assertFalse(perms["sync_failure"]["view"])

        st, res = self._post_json(
            f"{wh_origin}/api/business/v1/realtime/actions",
            {"category": "low_stock", "item_id": "ST-2", "action": "acknowledge", "scope": {"company": "C1", "warehouse": "WH-A"}},
            headers=wh_headers,
        )
        self.assertEqual(st, 200)
        self.assertEqual(res["data"]["status"], "acknowledged")

        # Denied assign on low_stock for warehouse role
        st, res = self._post_json(
            f"{wh_origin}/api/business/v1/realtime/actions",
            {"category": "low_stock", "item_id": "ST-2", "action": "assign", "assignee": "ops-lead@synthetic.invalid"},
            headers=wh_headers,
        )
        self.assertEqual(st, 403)
        self.assertEqual(res["error"]["code"], "REALTIME_ACTION_FORBIDDEN")

        # Denied cross-warehouse scope
        st, res = self._post_json(
            f"{wh_origin}/api/business/v1/realtime/actions",
            {"category": "low_stock", "item_id": "ST-3", "action": "acknowledge", "scope": {"company": "C1", "warehouse": "WH-B"}},
            headers=wh_headers,
        )
        self.assertEqual(st, 403)
        self.assertEqual(res["error"]["code"], "REALTIME_ACTION_SCOPE_FORBIDDEN")

        # 2. channel_operator: can retry sync_failure, cannot view/acknowledge low_stock
        ch_server, ch_origin = self._start_server("channel_operator")
        ch_headers = {"Authorization": f"Bearer {ch_server.report_token}"}
        st, res = self._post_json(
            f"{ch_origin}/api/business/v1/realtime/actions",
            {"category": "sync_failure", "item_id": "SYNC-2", "action": "retry", "scope": {"company": "C1", "channel": "B2B"}},
            headers=ch_headers,
        )
        self.assertEqual(st, 200)
        self.assertEqual(res["data"]["status"], "retry_queued")
        self.assertEqual(res["data"]["retry_count"], 1)

        st, res = self._post_json(
            f"{ch_origin}/api/business/v1/realtime/actions",
            {"category": "low_stock", "item_id": "ST-2", "action": "acknowledge"},
            headers=ch_headers,
        )
        self.assertEqual(st, 403)

        # 3. finance: denied realtime todo actions (snapshot-only finance dashboard)
        fin_server, fin_origin = self._start_server("finance")
        fin_headers = {"Authorization": f"Bearer {fin_server.report_token}"}
        status, _ = self._get(f"{fin_origin}/api/business/v1/realtime/actions", headers=fin_headers)
        self.assertEqual(status, 403)


if __name__ == "__main__":
    unittest.main()
