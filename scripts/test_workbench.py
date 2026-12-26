"""Read-only workbench permission isolation regression (no database access)."""
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'apps/hardware_erp') not in sys.path:
    sys.path.insert(0, str(ROOT / 'apps/hardware_erp'))
PATH = ROOT / 'apps/erpnext_zh/erpnext_zh/workbench.py'

class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.frappe = types.SimpleNamespace(
            whitelist=lambda *a, **kw: lambda fn: fn,
            session=types.SimpleNamespace(user='buyer@example.invalid'),
            PermissionError=PermissionError,
            throw=Mock(side_effect=PermissionError),
            db=types.SimpleNamespace(get_value=Mock(return_value='System User')),
            has_permission=Mock(return_value=False),
            get_roles=Mock(return_value=[]),
            get_doc=Mock(return_value=types.SimpleNamespace(disabled=False, ref_doctype='GL Entry', is_permitted=lambda: False)),
            get_meta=Mock(return_value=types.SimpleNamespace(issingle=False)),
            get_list=Mock(return_value=[]),
            _=lambda value: value,
        )
        self.patch = patch.dict(sys.modules, {'frappe': self.frappe})
        self.patch.start(); self.addCleanup(self.patch.stop)
        spec = importlib.util.spec_from_file_location('workbench_test_target', PATH)
        self.module = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.module)

    def test_guest_and_website_users_are_denied_before_queries(self):
        self.frappe.session.user = 'Guest'
        with self.assertRaises(PermissionError): self.module.get_context()
        self.frappe.get_list.assert_not_called()
        self.frappe.session.user = 'customer@example.invalid'
        self.frappe.db.get_value.return_value = 'Website User'
        with self.assertRaises(PermissionError): self.module.get_context()

    def test_no_permissions_has_no_navigation_or_recent_documents(self):
        result = self.module.get_context()
        self.assertEqual(result['groups'], []); self.assertEqual(result['recent'], [])
        self.assertFalse(result['can_view_actions']); self.frappe.get_list.assert_not_called()

    def test_permission_queries_are_bounded_and_doctype_deduplicated(self):
        self.frappe.has_permission.side_effect = lambda dt, permission: dt == 'Purchase Receipt' and permission == 'read'
        self.frappe.get_list.return_value = [{'name': 'PR-1', 'modified': '2026-10-28', 'docstatus': 0}]
        result = self.module.get_context()
        self.assertEqual([g['id'] for g in result['groups']], ['purchase'])
        items = result['groups'][0]['items']
        self.assertEqual([i['filters']['is_return'] for i in items], [0, 1])
        self.assertTrue(all(not i['can_create'] for i in items))
        self.frappe.get_list.assert_called_once_with('Purchase Receipt', fields=['name','modified','docstatus'], order_by='modified desc', page_length=3)
        self.assertEqual(len(result['recent']), 1)

    def test_permissions_are_not_cached_across_sessions(self):
        self.frappe.has_permission.side_effect = lambda dt, permission: dt == 'Item'
        self.assertTrue(self.module.get_context()['groups'])
        self.frappe.session.user = 'other@example.invalid'
        self.frappe.has_permission.side_effect = lambda dt, permission: False
        self.assertEqual(self.module.get_context()['groups'], [])

    def test_tools_require_target_and_import_job_permissions(self):
        permissions = {("Purchase Order", "read"), ("Purchase Order", "create"),
                       ("Purchase Order", "import"), ("Purchase Order", "print")}
        self.frappe.has_permission.side_effect = lambda dt, perm: (dt, perm) in permissions
        self.frappe.get_meta.return_value.allow_import = True
        def purchase_order():
            return self.module.allowed_catalog()[0]["items"][0]
        self.assertTrue(purchase_order()["can_print"])
        self.assertFalse(purchase_order()["can_export"])
        self.assertFalse(purchase_order()["can_import"])
        permissions.update({("Data Import", "create"), ("Purchase Order", "export")})
        self.assertTrue(purchase_order()["can_import"])
        self.assertTrue(purchase_order()["can_export"])
        self.frappe.get_meta.return_value.allow_import = False
        self.assertFalse(purchase_order()["can_import"])

    def test_report_requires_both_report_roles_and_doctype_permission(self):
        self.frappe.get_doc.return_value.is_permitted = lambda: True
        self.assertEqual(self.module.allowed_catalog(), [])
        self.frappe.has_permission.side_effect = lambda dt, permission: dt == 'GL Entry' and permission == 'report'
        self.assertEqual(len(next(group for group in self.module.allowed_catalog() if group['id'] == 'reports')['items']), 7)
        self.frappe.get_doc.return_value.disabled = True
        self.assertEqual(self.module.allowed_catalog(), [])

    def test_hardware_inventory_page_requires_item_and_warehouse_read_and_leads_stock_group(self):
        self.frappe.has_permission.side_effect = lambda dt, perm: (dt, perm) == ("Item", "read")
        stock_only_item = [g for g in self.module.allowed_catalog() if g["id"] == "stock"]
        self.assertEqual(stock_only_item, [])

        self.frappe.has_permission.side_effect = lambda dt, perm: (dt, perm) == ("Warehouse", "read")
        stock_only_wh = [g for g in self.module.allowed_catalog() if g["id"] == "stock"]
        self.assertEqual(stock_only_wh, [])

        self.frappe.has_permission.side_effect = lambda dt, perm: (dt, perm) in {
            ("Item", "read"),
            ("Warehouse", "read"),
            ("Stock Entry", "read"),
        }
        stock_group = next(g for g in self.module.allowed_catalog() if g["id"] == "stock")
        self.assertEqual(stock_group["items"][0]["id"], "hardware-inventory")
        self.assertEqual(stock_group["items"][0]["page"], "hardware-inventory")

    def test_inventory_navigation_with_all_native_permissions(self):
        self.frappe.has_permission.return_value = True
        self.frappe.get_doc.return_value.is_permitted = lambda: True
        groups = {g["id"]: [i["id"] for i in g["items"]] for g in self.module.allowed_catalog()}
        self.assertEqual(groups["stock"][0], "hardware-inventory")
        self.assertEqual(groups["stock"].count("hardware-inventory"), 1)
        self.assertNotIn("product-inventory", groups["stock"])
        self.assertNotIn("item-group", groups["master"])
        self.assertIn("item", groups["master"])

    def test_enterprise_roles_settings_visibility_statement_access_and_role_label(self):
        settings_doctypes = {"Company", "Workflow", "User", "Role"}
        self.frappe.has_permission.side_effect = lambda dt, perm: dt in settings_doctypes and perm == "read"

        for role in ("企业主管", "财务与采购负责人"):
            self.frappe.get_roles.return_value = [role]
            ctx = self.module.get_context()
            group_ids = [g["id"] for g in ctx["groups"]]
            self.assertIn("settings", group_ids, f"{role} should see settings group")
            self.assertIn("statement_tools", group_ids, f"{role} should see statement_tools group")
            self.assertEqual(ctx["enterprise_role_label"], role)

        self.frappe.get_roles.return_value = ["System Manager"]
        sys_ctx = self.module.get_context()
        self.assertIn("settings", [g["id"] for g in sys_ctx["groups"]])
        self.assertEqual(sys_ctx["enterprise_role_label"], "")

        self.frappe.get_roles.return_value = ["业务员"]
        clerk_ctx = self.module.get_context()
        clerk_groups = [g["id"] for g in clerk_ctx["groups"]]
        self.assertNotIn("settings", clerk_groups)
        self.assertIn("statement_tools", clerk_groups)
        self.assertEqual(clerk_ctx["enterprise_role_label"], "业务员")

        self.frappe.get_roles.return_value = ["仓库负责人"]
        wh_ctx = self.module.get_context()
        wh_groups = [g["id"] for g in wh_ctx["groups"]]
        self.assertNotIn("settings", wh_groups)
        self.assertNotIn("statement_tools", wh_groups)
        self.assertEqual(wh_ctx["enterprise_role_label"], "仓库负责人")

    def test_cr011_settings_user_and_role_default_filters(self):
        self.frappe.has_permission.return_value = True
        self.frappe.get_roles.return_value = ["System Manager"]
        settings = next(g for g in self.module.allowed_catalog() if g["id"] == "settings")
        by_id = {item["id"]: item for item in settings["items"]}
        self.assertEqual(by_id["role"]["filters"], {"is_custom": 1})
        self.assertEqual(by_id["user"]["filters"], {"enabled": 1, "user_type": "System User"})

    def test_cr012_invoice_merges_credit_notes_while_preserving_physical_returns(self):
        self.frappe.has_permission.return_value = True
        self.frappe.get_roles.return_value = ["System Manager"]
        groups = {g["id"]: {i["id"]: i for i in g["items"]} for g in self.module.allowed_catalog()}
        self.assertEqual(list(groups["purchase"]), ["purchase-order", "purchase-receipt", "purchase-invoice", "purchase-return"])
        self.assertNotIn("purchase-credit", groups["purchase"])
        self.assertEqual(groups["purchase"]["purchase-invoice"]["filters"], {})
        self.assertEqual(groups["purchase"]["purchase-return"]["doctype"], "Purchase Receipt")
        self.assertEqual(groups["purchase"]["purchase-return"]["filters"], {"is_return": 1})

        self.assertEqual(list(groups["sales"]), ["quotation", "sales-order", "delivery", "sales-invoice", "sales-return"])
        self.assertNotIn("sales-credit", groups["sales"])
        self.assertEqual(groups["sales"]["sales-invoice"]["filters"], {})
        self.assertEqual(groups["sales"]["sales-return"]["doctype"], "Delivery Note")
        self.assertEqual(groups["sales"]["sales-return"]["filters"], {"is_return": 1})

    def test_cr012_recent_invoices_only_query_readable_doctypes_without_return_filter(self):
        for group, dt in (("purchase", "Purchase Invoice"), ("sales", "Sales Invoice")):
            with self.subTest(doctype=dt):
                self.frappe.has_permission.side_effect = lambda name, perm: name == dt and perm == "read"
                self.frappe.get_list.reset_mock()
                self.frappe.get_list.return_value = [
                    {"name": "ORIGINAL", "modified": "2026-12-25", "docstatus": 1},
                    {"name": "RETURN", "modified": "2026-12-26", "docstatus": 1},
                ]
                result = self.module.get_context()
                items = [i for g in result["groups"] for i in g["items"]]
                self.assertEqual([i["id"] for i in items], [group + "-invoice"])
                self.assertFalse(items[0]["can_create"])
                self.frappe.get_list.assert_called_once_with(
                    dt, fields=["name", "modified", "docstatus"], order_by="modified desc", page_length=3)
                self.assertEqual([(r["doctype"], r["name"]) for r in result["recent"]],
                                 [(dt, "RETURN"), (dt, "ORIGINAL")])

    def test_v22_dashboard_access_across_four_enterprise_roles_and_doctype_perms(self):
        self.frappe.has_permission.return_value = True

        # Administrator gets full access even with empty roles list
        self.frappe.session.user = "Administrator"
        self.frappe.get_roles.return_value = []
        self.assertEqual(
            self.module.get_context()["dashboard_access"],
            {"enabled": True, "scope": "full", "sections": {"sales": True, "inventory": True, "finance": True}},
        )

        # Full-access roles: System Manager, 企业主管, 财务与采购负责人
        self.frappe.session.user = "lead@example.invalid"
        for role in ("System Manager", "企业主管", "财务与采购负责人"):
            with self.subTest(role=role):
                self.frappe.get_roles.return_value = [role]
                self.assertEqual(
                    self.module.get_context()["dashboard_access"],
                    {"enabled": True, "scope": "full", "sections": {"sales": True, "inventory": True, "finance": True}},
                )

        # Inventory-only roles: 仓库负责人, Stock Manager
        for role in ("仓库负责人", "Stock Manager"):
            with self.subTest(role=role):
                self.frappe.get_roles.return_value = [role]
                self.assertEqual(
                    self.module.get_context()["dashboard_access"],
                    {"enabled": True, "scope": "inventory_only", "sections": {"sales": False, "inventory": True, "finance": False}},
                )

        # Clerk & unprivileged roles: disabled
        for roles in (["业务员"], []):
            self.frappe.get_roles.return_value = roles
            self.assertEqual(
                self.module.get_context()["dashboard_access"],
                {"enabled": False, "scope": "none", "sections": {"sales": False, "inventory": False, "finance": False}},
            )

        # Underlying DocType read permission check still blocks data leakage
        self.frappe.get_roles.return_value = ["企业主管"]
        self.frappe.has_permission.side_effect = lambda dt, perm: dt in {"Company", "Warehouse", "Item", "Bin"} and perm == "read"
        self.assertEqual(
            self.module.get_context()["dashboard_access"],
            {"enabled": True, "scope": "inventory_only", "sections": {"sales": False, "inventory": True, "finance": False}},
        )

        self.frappe.get_roles.return_value = ["仓库负责人"]
        self.frappe.has_permission.side_effect = lambda dt, perm: False
        self.assertEqual(
            self.module.get_context()["dashboard_access"],
            {"enabled": False, "scope": "none", "sections": {"sales": False, "inventory": False, "finance": False}},
        )

if __name__ == '__main__': unittest.main()
