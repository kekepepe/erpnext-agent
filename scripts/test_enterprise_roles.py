"""Offline CR-009 contract tests. Only the public example and synthetic workflow fixtures are loaded."""

import copy
import importlib
import importlib.util
import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/hardware_erp"))
from hardware_erp import enterprise_roles as er, inventory_control as inventory

EXAMPLE = ROOT / "phase0/enterprise-staff.example.json"
COMPANY = "示例业务公司"
ROLES = ("业务员", "仓库负责人", "财务与采购负责人", "企业主管")
P0, R1 = er.SYNTHETIC


def script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Row(dict):
    __getattr__ = dict.get
    __setattr__ = dict.__setitem__


class Workflow(Row):
    def remove(self, child):
        self.transitions.remove(child)

    def append(self, field, spec):
        self[field].append(Row(spec))


class Voucher(Row):
    def get_doc_before_save(self):
        return self._old

    def as_dict(self):
        return {k: v for k, v in self.items() if k not in ("meta", "flags", "_old")}


def voucher(dt, state="Pending", company=COMPANY):
    return Voucher(doctype=dt, company=company, owner="demo", modified_by="demo", currency="CNY",
                   purpose="Material Receipt", grand_total=50000, flags=Row(),
                   workflow_state=state, docstatus={"Pending": 0, "Approved": 1, "Rejected": 2}[state],
                   meta=SimpleNamespace(get_workflow=lambda: "Approval"))


def workflow(dt):
    return Workflow(document_type=dt, workflow_state_field="workflow_state", save=MagicMock(),
                    states=[Row(state=name, doc_status=str(i), allow_edit="All" if not i else "R1采购经理")
                            for i, name in enumerate(("Pending", "Approved", "Rejected"))],
                    transitions=[Row(r) for r in er.enterprise_transitions(dt, COMPANY)])


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.example = json.loads(EXAMPLE.read_text())

    def test_template(self):
        self.assertEqual(self.example["company"], COMPANY)
        self.assertEqual(self.example["email_domain"], "example.invalid")
        normalized = er.validate_staff_manifest(self.example)
        self.assertEqual(
            tuple(er.STAFF_ROLE_KEYS[u["role_key"]] for u in normalized["users"]),
            (*ROLES, "System Manager"),
        )
        for u in normalized["users"]:
            self.assertTrue(u["username"].startswith("demo_") and u["full_name"].startswith("示例"))
            self.assertEqual(u["email"], u["username"] + "@example.invalid")
            self.assertEqual(u["password"], "change-me-on-first-login")
        self.example["users"][0]["email"] = "explicit@example.invalid"
        self.assertEqual(er.validate_staff_manifest(self.example)["users"][0]["email"], "explicit@example.invalid")

    def test_invalid_manifests(self):
        for company in (P0, R1, "", None, " " + P0.lower()):
            with self.assertRaises(ValueError):
                er.validate_staff_manifest(dict(self.example, company=company))
        for patch_fields in (dict(role_key="unknown"), dict(username="Guest"), dict(username="a b"),
                             dict(password=""), dict(username="demo_warehouse"), dict(email="invalid"),
                             dict(email="demo_warehouse@example.invalid")):
            broken = copy.deepcopy(self.example)
            broken["users"][0].update(patch_fields)
            with self.assertRaises(ValueError):
                er.validate_staff_manifest(broken)

    def test_permissions(self):
        def grants(dt, role):
            return {k for k, v in er.permission_spec(dt, role).items() if v}

        for dt in er.TRADE:
            self.assertEqual(grants(dt, er.CLERK), {"read", "write", "create", "print", "report", "amend"})
            self.assertEqual(grants(dt, er.WAREHOUSE), {"read", "print", "report"})
        for dt in (*er.STOCK, er.RESERVATION):
            self.assertEqual(grants(dt, er.WAREHOUSE), er.FULL)
            self.assertEqual(grants(dt, er.CLERK), er.VIEW if dt in er.STOCK[:2] else {"read"})
        for role in (er.CLERK, er.WAREHOUSE):
            for dt in ("Sales Invoice", "Purchase Invoice", "Payment Entry"):
                self.assertFalse(grants(dt, role))
        for dt in ("Warehouse", "Item", "Brand"):
            self.assertEqual(grants(dt, er.CLERK), {"read"})
            self.assertEqual(grants(dt, er.WAREHOUSE), {"read", "write", "create"})
        for role in er.LEADS:
            for dt in er.DOCTYPES:
                self.assertTrue(er.FULL <= grants(dt, role))

    def test_readonly_ledger_rejects_before_native_permissions_or_payload_parsing(self):
        def reject(message, exc):
            raise exc(message)

        site = MagicMock()
        site.session.user = "demo"
        site.PermissionError = PermissionError
        site.throw.side_effect = reject
        site.has_permission.return_value = True
        row = dict(company=COMPANY, warehouse="W", item_code="A")
        with patch.object(inventory, "frappe", site):
            for roles in ([er.CLERK], [er.FINANCE, "System Manager"]):
                site.get_roles.return_value = roles
                for payload in (dict(row, item_name="示例"), dict(row, prices={"零售价": 12}),
                                dict(row, qty=0, short_name="示例"), dict(row, is_new=1), "{}"):
                    with self.subTest(roles=roles, payload=payload):
                        site.local.response = {}
                        with self.assertRaisesRegex(PermissionError, "当前岗位无权新增或编辑商品库存"):
                            inventory.save_inventory_row(payload)
                        self.assertEqual(site.local.response["error_code"], "INVENTORY_EDIT_FORBIDDEN")
                site.local.response = {}
                with self.assertRaises(PermissionError):
                    inventory.adjust_inventory_stock("{}")
                self.assertEqual(site.local.response, dict(http_status_code=403, error_code="INVENTORY_EDIT_FORBIDDEN"))
                with self.assertRaisesRegex(PermissionError, "当前岗位无权新增或编辑商品库存"):
                    inventory.create_warehouse("测试仓", COMPANY)
                self.assertEqual(site.local.response["error_code"], "INVENTORY_EDIT_FORBIDDEN")
        site.parse_json.assert_not_called()
        site.has_permission.assert_not_called()
        site.get_doc.assert_not_called()

    def test_real_synthetic_workflow_definitions_intact_and_idempotent(self):
        access = script("phase0-configure-access")
        cfg = json.loads((ROOT / "phase0/release-access.json").read_text())
        self.assertEqual(set(access.TYPES), set(er.APPROVERS))
        for dt in access.TYPES:
            original = access.workflow_spec(dt, cfg)
            wf = Workflow(original, save=MagicMock())
            wf.states = list(map(Row, original["states"]))
            wf.transitions = list(map(Row, original["transitions"]))
            n = len(wf.transitions)
            self.assertTrue(er._sync_workflow(wf, COMPANY, False))
            self.assertEqual(wf.transitions, original["transitions"])
            self.assertTrue(er._sync_workflow(wf, COMPANY, True))
            self.assertEqual(wf.states, original["states"])
            self.assertEqual(wf.transitions[:n], original["transitions"])
            self.assertEqual(len(wf.transitions) - n, 4 if dt in er.STOCK else 2)
            self.assertFalse(er._sync_workflow(wf, COMPANY, True))
            wf.save.assert_called_once()
            wf.transitions[-1].allow_self_approval = 0
            self.assertTrue(er._sync_workflow(wf, COMPANY, True))
            self.assertEqual(wf.transitions[n:], er.enterprise_transitions(dt, COMPANY))
            self.assertEqual(wf.transitions[:n], original["transitions"])

    def test_permission_and_page_updates_preserve_existing_grants(self):
        site, api = MagicMock(), MagicMock()
        site.get_meta.return_value.is_submittable = False
        site.get_all.return_value = []
        created = []
        def make_doc(data):
            doc = Row(data, save=MagicMock(), name="rule")
            created.append(doc)
            return doc

        site.get_doc.side_effect = make_doc
        with patch.object(er, "frappe", site), patch.dict(sys.modules, {"frappe.permissions": api}):
            self.assertEqual(er._sync_permissions("Item", False), 4)
            site.get_doc.assert_not_called()
            self.assertEqual(er._sync_permissions("Item", True), 4)
            self.assertEqual({doc.role for doc in created}, set(ROLES))
            self.assertTrue(all(not (doc.submit or doc.amend or doc.cancel) for doc in created))
            api.setup_custom_perms.assert_called_with("Item")
            site.get_all.return_value = created
            self.assertEqual(er._sync_permissions("Item", True), 0)
            existing = Row(roles=[Row(role="Desk User")], save=MagicMock())
            existing.append = lambda field, row: existing[field].append(Row(row))
            site.get_doc.side_effect = None
            site.get_doc.return_value = existing
            for page in er.PAGES:
                self.assertTrue(er._sync_page(page, True))
                self.assertFalse(er._sync_page(page, True))
                self.assertEqual([r.role for r in existing.roles], ["Desk User", *ROLES])
                existing.roles = existing.roles[:1]

    def test_configuration_boundary_and_read_only(self):
        site = MagicMock()
        site.parse_json.side_effect = lambda x: x
        site.db.exists.side_effect = lambda dt, name: name if dt == "Company" else None
        site.get_all.return_value = ["one"]
        site.get_single.return_value.allow_login_using_user_name = 0
        with patch.object(er, "frappe", site):
            for company in (P0, R1):
                with self.assertRaises(ValueError):
                    er.configure_enterprise_access(company, apply=True)
            with self.assertRaises(ValueError):
                er.apply_enterprise_configuration({"company": COMPANY, "apply": "false"})
            site.only_for.side_effect = PermissionError
            with self.assertRaises(PermissionError):
                er.apply_enterprise_configuration({"company": COMPANY, "apply": True})
            site.only_for.side_effect = None
            with patch.object(er, "_sync_permissions", return_value=0), patch.object(er, "_sync_page", return_value=0), \
                    patch.object(er, "_sync_workflow", return_value=1), patch.object(er, "_sync_user", return_value=1):
                result = er.apply_enterprise_configuration({"company": COMPANY, "staff_manifest": self.example})
                self.assertFalse(result["applied"])
                self.assertEqual(result["changes"]["workflows"], 9)
                self.assertEqual(result["users"], len(self.example["users"]))
                self.assertNotIn("demo_", str(result))
                site.new_doc.assert_not_called()
                site.get_single.return_value.save.assert_not_called()
                site.only_for.assert_called_with("System Manager")

    def test_staff_creation_exact_roles_and_defaults(self):
        passwords = MagicMock()
        site = MagicMock()
        site.db.exists.return_value = None
        site.get_all.return_value = []
        with patch.object(er, "frappe", site), patch.dict(sys.modules, {"frappe.utils.password": passwords}):
            for row in er.validate_staff_manifest(self.example)["users"]:
                user = Row(roles=[], flags=Row(), save=MagicMock())
                user.set = lambda key, values: user.update({key: list(map(Row, values))})
                binding = MagicMock()
                site.get_doc.side_effect = [user, binding]
                self.assertTrue(er._sync_user(row, COMPANY, True))
                is_admin = row["role_key"] == er.ADMIN_ROLE_KEY
                role = er.STAFF_ROLE_KEYS[row["role_key"]]
                expected_roles = (
                    [er.DIRECTOR, er.FINANCE, "System Manager"]
                    if is_admin
                    else ([role] + (["System Manager"] if role in er.LEADS else []))
                )
                self.assertEqual([r.role for r in user.roles], expected_roles)
                self.assertEqual((user.first_name, user.language, user.send_welcome_email), (row["full_name"], "zh", 0))
                self.assertNotIn("password", user)
                passwords.update_password.assert_called_with(row["email"], row["password"])
                site.defaults.set_user_default.assert_called_with("Company", COMPANY, user=row["email"])
                self.assertEqual(binding.insert.called, (not is_admin) and role not in er.LEADS)
                if not is_admin and role not in er.LEADS:
                    self.assertEqual(site.get_doc.call_args.args[0]["for_value"], COMPANY)
            site.db.exists.side_effect = [row["email"], None]
            site.get_doc.side_effect = [Row(name=row["email"], roles=[Row(role="R1采购经理")])]
            with self.assertRaises(ValueError):
                er._sync_user(row, COMPANY, True)

    def test_cr011_cleanup_and_seed_spec_contracts(self):
        mod = script("cleanup-and-seed-1225")
        self.assertEqual(set(mod.ENTERPRISE_WORKFLOW_NAMES), set(er.APPROVERS))
        for dt in er.APPROVERS:
            spec = mod.build_clean_enterprise_workflow_spec(dt, COMPANY, er.enterprise_transitions)
            self.assertFalse(spec["workflow_name"].startswith(("P0 ", "R1 ")))
            self.assertEqual([s["state"] for s in spec["states"]], ["Pending", "Approved", "Rejected"])
            for s in spec["states"]:
                self.assertNotIn("R1", s["allow_edit"])
            for t in spec["transitions"]:
                self.assertNotIn("R1", t["allowed"])
        self.assertEqual(len(mod.SEED_1225_CUSTOMERS), 3)
        self.assertEqual(len(mod.SEED_1225_SUPPLIERS), 2)
        self.assertEqual(len(mod.SEED_1225_ITEMS), 6)
        self.assertTrue(mod.is_legacy_test_user("r1.sales@example.invalid"))
        self.assertTrue(mod.is_legacy_test_user("p0.sales@example.invalid"))
        self.assertFalse(mod.is_legacy_test_user("Administrator"))
        self.assertFalse(mod.is_legacy_test_user("demo_clerk_1@example.invalid"))
        self.assertTrue(mod.is_legacy_test_user("legacy@example.invalid", {"legacy@example.invalid"}))
        localize_src = (ROOT / "scripts/phase0-localize.py").read_text(encoding="utf-8")
        self.assertIn("subject_field = title_field or \"name\"", localize_src)
        self.assertIn('<span class=\\"ellipsis\\">', localize_src)

    def test_existing_account_is_not_reset(self):
        site = MagicMock()
        row = er.validate_staff_manifest(self.example)["users"][0]
        site.db.exists.return_value = row["email"]
        site.defaults.get_user_default.return_value = COMPANY
        site.get_all.return_value = [Row(for_value=COMPANY, apply_to_all_doctypes=1)]
        user = Row(name=row["email"], email=row["email"], username=row["username"], roles=[Row(role=er.CLERK)],
                   language="zh", first_name=row["full_name"], send_welcome_email=0, user_type="System User",
                   enabled=1, save=MagicMock())
        site.get_doc.return_value = user
        with patch.object(er, "frappe", site):
            self.assertFalse(er._sync_user(row, COMPANY, True))
            user.save.assert_not_called()
            site.defaults.set_user_default.assert_not_called()

    def test_cli_redacts_errors_and_response(self):
        cli = script("configure-enterprise-roles")
        api = MagicMock()
        report = dict(roles=4, workflows=9, pages=3, users=4)
        api.call.return_value = dict(**report, changes=dict(**report, permissions=1, username_login=0),
                                     applied=False, private=self.example)
        out = io.StringIO()
        with patch.object(cli, "ERPNextAPI", return_value=api), patch.dict(cli.os.environ, {"PHASE0_PASSWORD": "demo"}), \
                patch.object(sys, "argv", ["configure", "--staff-file", str(EXAMPLE)]), \
                redirect_stdout(out), redirect_stderr(out):
            self.assertEqual(cli.main(), 0)
            self.assertFalse(api.call.call_args.args[1]["config"]["apply"])
            api.call.side_effect = RuntimeError(str(self.example))
            self.assertEqual(cli.main(), 1)
        for secret in ("change-me", "demo_", COMPANY):
            self.assertNotIn(secret, out.getvalue())


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.site = MagicMock()
        self.site.ValidationError = ValueError
        self.site.session.user = "demo"
        self.site.throw.side_effect = lambda message, exc: self.fail_with(exc(message))
        self.wf = MagicMock()
        self.wf.get_workflow.side_effect = workflow
        modules = {"frappe": self.site, "frappe.model.workflow": self.wf}
        for ctx in (patch.dict(sys.modules, modules), patch.object(er, "frappe", self.site),
                    patch.object(inventory, "frappe", self.site)):
            ctx.start()
            self.addCleanup(ctx.stop)
        self.guard = importlib.import_module("hardware_erp.approval")

    @staticmethod
    def fail_with(error):
        raise error

    def check(self, role, doc, event, allowed):
        self.site.get_roles.return_value = [role] + (["System Manager"] if role in er.LEADS else [])
        hook = self.guard.check_transition if event in ("before_submit", "before_cancel") else self.guard.check_before_validation
        with self.subTest(role=role, dt=doc.doctype, event=event, state=doc.workflow_state):
            if allowed:
                hook(doc, event)
            else:
                with self.assertRaises(self.guard.ApprovalBoundaryError):
                    hook(doc, event)

    def test_full_matrix_including_self_approval_and_cancel(self):
        # Approved.allow_edit stays R1-only. Frappe v16 validates a change of state
        # through get_transitions, independently from same-state editing rights.
        for dt in er.APPROVERS:
            stock = dt in er.STOCK
            approvers = (er.WAREHOUSE, er.DIRECTOR) if stock else (er.DIRECTOR,) if dt.startswith("Sales") else (er.FINANCE,)
            makers = approvers if stock else er.LEADS + ((er.CLERK,) if dt in er.ORDERS else ())
            for role in ROLES + ("System Manager", "R1采购经理"):
                draft = voucher(dt)
                self.check(role, draft, "before_validate", role in makers)
                draft._old = voucher(dt)
                draft.grand_total += 1
                self.check(role, draft, "before_validate", role in makers)
                for old, new, event in (("Pending", "Approved", "before_submit"), ("Approved", "Rejected", "before_cancel")):
                    doc = voucher(dt, new)
                    doc._old = voucher(dt, old)
                    if event == "before_submit":
                        self.check(role, doc, "before_validate", role in approvers)
                    self.check(role, doc, event, role in approvers)
                    doc.grand_total += 1
                    self.check(role, doc, "before_validate" if event == "before_submit" else event, False)

    def test_cr012_return_invoice_approval_and_stock_boundary(self):
        for dt, approver in (("Purchase Invoice", er.FINANCE), ("Sales Invoice", er.DIRECTOR)):
            draft, approved, cancelled = (voucher(dt, state) for state in ("Pending", "Approved", "Rejected"))
            for doc in (draft, approved, cancelled):
                doc.update(is_return=1, return_against="INV-ORIGINAL", grand_total=-125, update_stock=0)
            approved._old = draft
            cancelled._old = approved
            for role in ROLES:
                self.check(role, draft, "before_validate", role in (er.FINANCE, er.DIRECTOR))
                self.check(role, approved, "before_validate", role == approver)
                self.check(role, approved, "before_submit", role == approver)
                self.check(role, cancelled, "before_cancel", role == approver)

            approved.return_against = "INV-OTHER"
            self.check(approver, approved, "before_validate", False)
            approved.return_against = draft.return_against
            draft.update_stock = approved.update_stock = 1
            self.check(er.FINANCE, draft, "before_validate", False)
            self.check(er.FINANCE, approved, "before_submit", False)
            self.check(er.DIRECTOR, draft, "before_validate", True)

    def test_no_forged_transition_or_cross_company(self):
        doc = voucher("Purchase Order", "Approved")
        doc._old = voucher(doc.doctype)
        doc.company = "另一示例公司"
        self.check(er.FINANCE, doc, "before_submit", False)
        doc._old.company = doc.company
        self.check(er.FINANCE, doc, "before_submit", False)
        doc.workflow_state = "Pending"
        self.check(er.FINANCE, doc, "before_submit", False)
        doc.company = P0
        self.check(er.FINANCE, doc, "before_submit", False)
        invoice = voucher("Purchase Invoice")
        invoice.update_stock = 1
        self.check(er.FINANCE, invoice, "before_validate", False)

    def test_direct_stock_token(self):
        doc = voucher("Stock Entry")
        doc.docstatus = 1
        doc.flags.inventory_direct = True
        self.check(er.DIRECTOR, doc, "before_submit", False)
        doc.flags.inventory_direct = inventory._DIRECT
        self.check(er.DIRECTOR, doc, "before_submit", True)
        self.check(er.FINANCE, doc, "before_submit", False)

    def test_synthetic_exemption_and_independence(self):
        self.check(er.CLERK, voucher("Purchase Order", company=P0), "before_validate", True)
        draft = voucher("Purchase Order", company=R1)
        self.check("R1采购经办", draft, "before_validate", True)
        self.check(er.FINANCE, draft, "before_validate", False)
        doc = voucher("Purchase Order", "Approved", R1)
        doc._old = draft
        self.check("R1采购经理", doc, "before_submit", False)  # self
        self.site.session.user = "reviewer"
        self.check("R1采购经理", doc, "before_submit", False)  # over threshold
        doc.grand_total = draft.grand_total = 100
        wf = workflow(doc.doctype)
        wf.transitions.append(Row(state="Pending", next_state="Approved", allowed="R1采购经理", allow_self_approval=0))
        self.wf.get_workflow.side_effect = None
        self.wf.get_workflow.return_value = wf
        self.check("R1采购经理", doc, "before_submit", True)
        self.check(er.FINANCE, doc, "before_submit", False)
