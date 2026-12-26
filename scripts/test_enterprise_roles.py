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
    return Voucher(doctype=dt, name=f"{dt}-1", company=company, owner="demo", modified_by="demo", currency="CNY",
                   purpose="Material Receipt", grand_total=50000, flags=Row(),
                   workflow_state=state,
                   docstatus={"Pending": 0, "Returned": 0, "Approved": 1, "Rejected": 2}[state],
                   meta=SimpleNamespace(get_workflow=lambda: "Approval"))


def workflow(dt):
    return Workflow(document_type=dt, workflow_state_field="workflow_state", save=MagicMock(),
                    states=[
                        Row(state="Pending", doc_status="0", allow_edit="All"),
                        Row(state="Returned", doc_status="0", allow_edit="All"),
                        Row(state="Approved", doc_status="1", allow_edit="R1采购经理"),
                        Row(state="Rejected", doc_status="2", allow_edit="R1采购经理"),
                    ],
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
            s_len = len(wf.states)
            self.assertTrue(er._sync_workflow(wf, COMPANY, False))
            self.assertEqual(wf.transitions, original["transitions"])
            self.assertEqual(wf.states, original["states"])
            self.assertTrue(er._sync_workflow(wf, COMPANY, True))
            self.assertEqual(wf.states[:s_len], original["states"])
            self.assertEqual(wf.states[-1], Row(state="Returned", doc_status="0", allow_edit="All"))
            self.assertEqual(wf.transitions[:n], original["transitions"])
            expected_added = len(er.enterprise_transitions(dt, COMPANY))
            self.assertEqual(len(wf.transitions) - n, expected_added)
            self.assertFalse(er._sync_workflow(wf, COMPANY, True))
            wf.save.assert_called_once()
            wf.transitions[-1].allow_self_approval = 0
            self.assertTrue(er._sync_workflow(wf, COMPANY, True))
            self.assertEqual(wf.transitions[n:], er.enterprise_transitions(dt, COMPANY))
            self.assertEqual(wf.transitions[:n], original["transitions"])

            # Audit #7: wrong Returned.allow_edit must be detected (not falsely 0 changes) and repaired
            wf.save.reset_mock()
            returned_row = next(s for s in wf.states if s.state == "Returned")
            returned_row.allow_edit = "企业主管"
            self.assertTrue(er._sync_workflow(wf, COMPANY, False))
            self.assertEqual(returned_row.allow_edit, "企业主管")
            self.assertTrue(er._sync_workflow(wf, COMPANY, True))
            self.assertEqual((returned_row.doc_status, returned_row.allow_edit), ("0", "All"))
            self.assertNotIn("style", returned_row)
            wf.save.assert_called_once()
            self.assertFalse(er._sync_workflow(wf, COMPANY, True))

    def test_v16_reloaded_workflow_uses_master_style_only(self):
        site = MagicMock()
        site.db.exists.return_value = True
        master = Row(style="Primary", save=MagicMock())
        site.db.get_value.side_effect = lambda *args: master.style
        site.get_doc.return_value = master
        with patch.object(er, "frappe", site):
            for dt in er.APPROVERS:
                wf = workflow(dt)
                wf.states = [r for r in wf.states if r.state != "Returned"]
                self.assertTrue(er._sync_workflow(wf, COMPANY, True))
                self.assertNotIn("style", wf.states[-1])
                wf.save.assert_called_once()
                wf.save.reset_mock()
                # Only the persisted Workflow Document State fields survive a DB reload.
                wf.states = [Row({k: r[k] for k in ("state", "doc_status", "allow_edit") if k in r})
                             for r in wf.states]
                self.assertFalse(er._sync_workflow(wf, COMPANY, False))
                wf.save.assert_not_called()
        master.save.assert_called_once()
        self.assertEqual(master.style, "Warning")

    def test_audit7_validate_enterprise_site_workflow_contract(self):
        validator = script("validate-enterprise-site")
        for dt in er.APPROVERS:
            wf = dict(
                name=f"企业-{dt}-审批",
                document_type=dt,
                states=[
                    dict(state="Pending", doc_status="0", allow_edit="All"),
                    dict(state="Returned", doc_status="0", allow_edit="All"),
                    dict(state="Approved", doc_status="1", allow_edit="企业主管"),
                    dict(state="Rejected", doc_status="2", allow_edit="企业主管"),
                ],
                transitions=er.enterprise_transitions(dt, COMPANY),
            )
            validator.validate_workflow_doc(wf, COMPANY)

            # Wrong Returned.allow_edit must fail
            bad_edit = copy.deepcopy(wf)
            bad_edit["states"][1]["allow_edit"] = er.DIRECTOR
            with self.assertRaises(AssertionError):
                validator.validate_workflow_doc(bad_edit, COMPANY)

            validator.validate_returned_master({"name": "Returned", "style": "Warning"})
            with self.assertRaises(AssertionError):
                validator.validate_returned_master({"name": "Returned", "style": "Primary"})

            # Wrong company condition on return/resubmit transition must fail
            bad_cond = copy.deepcopy(wf)
            for t in bad_cond["transitions"]:
                if t["action"] == "退回":
                    t["condition"] = "doc.company == '另一家公司'"
            with self.assertRaises(AssertionError):
                validator.validate_workflow_doc(bad_cond, COMPANY)

            # Wrong allowed role on resubmit transition must fail
            bad_role = copy.deepcopy(wf)
            for t in bad_role["transitions"]:
                if t["action"] == "重新提交审批":
                    t["allowed"] = "Guest"
            with self.assertRaises(AssertionError):
                validator.validate_workflow_doc(bad_role, COMPANY)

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
                self.assertEqual(result["changes"]["custom_fields"], 9)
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
            self.assertEqual([s["state"] for s in spec["states"]], ["Pending", "Returned", "Approved", "Rejected"])
            for s in spec["states"]:
                self.assertNotIn("R1", s["allow_edit"])
            for t in spec["transitions"]:
                self.assertNotIn("R1", t["allowed"])
            actions = {(t["state"], t["action"], t["next_state"]) for t in spec["transitions"]}
            self.assertTrue({("Pending", "批准", "Approved"), ("Pending", "退回", "Returned"),
                             ("Returned", "重新提交审批", "Pending"), ("Approved", "撤销", "Rejected")} <= actions)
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

    def test_v22_req05_return_and_resubmit_full_matrix_all_9_doctypes(self):
        for dt in er.APPROVERS:
            approvers = er.APPROVERS[dt]
            makers = er.MAKERS[dt]
            for role in ROLES + ("System Manager", "R1采购经理"):
                # 0. Direct Pending -> Returned WITHOUT server return token MUST be blocked for EVERY role
                ret_bypass = voucher(dt, "Returned")
                ret_bypass._old = voucher(dt, "Pending")
                self.check(role, ret_bypass, "before_validate", False)

                ret_bypass_with_reason = voucher(dt, "Returned")
                ret_bypass_with_reason._old = voucher(dt, "Pending")
                ret_bypass_with_reason.custom_return_reason = "伪造客户端原因"
                self.check(role, ret_bypass_with_reason, "before_validate", False)

                # 1. Pending -> Returned WITH valid server return token: only approvers, no business tampering
                ctx_token = er._RETURN_CONTEXT.set(dict(
                    token=er._RETURN_TOKEN,
                    doctype=dt,
                    docname=f"{dt}-1",
                    user=self.site.session.user,
                    reason="单价需重新确认",
                ))
                try:
                    ret_with_reason = voucher(dt, "Returned")
                    ret_with_reason._old = voucher(dt, "Pending")
                    ret_with_reason.custom_return_reason = "单价需重新确认"
                    self.check(role, ret_with_reason, "before_validate", role in approvers)

                    # Even if apply_workflow reloaded doc before save (resetting field to old value), hook writes ctx reason
                    ret_reloaded = voucher(dt, "Returned")
                    ret_reloaded._old = voucher(dt, "Pending")
                    self.check(role, ret_reloaded, "before_validate", role in approvers)
                    if role in approvers:
                        self.assertEqual(ret_reloaded.custom_return_reason, "单价需重新确认")

                    # Tampering business fields during return is strictly blocked
                    ret_tampered = voucher(dt, "Returned")
                    ret_tampered._old = voucher(dt, "Pending")
                    ret_tampered.custom_return_reason = "单价需重新确认"
                    ret_tampered.grand_total += 10
                    self.check(role, ret_tampered, "before_validate", False)
                finally:
                    er._RETURN_CONTEXT.reset(ctx_token)

                # 2. Returned -> Returned (draft editing by makers, custom_return_reason preserved)
                edit_ret = voucher(dt, "Returned")
                edit_ret._old = voucher(dt, "Returned")
                edit_ret.custom_return_reason = "单价需重新确认"
                edit_ret._old.custom_return_reason = "单价需重新确认"
                edit_ret.grand_total += 20
                self.check(role, edit_ret, "before_validate", role in makers)

                # Tampering custom_return_reason on new doc / Pending->Pending / Returned->Returned / Returned->Pending blocked!
                new_tamper = voucher(dt, "Pending")
                new_tamper.custom_return_reason = "私自填写原因"
                self.check(role, new_tamper, "before_validate", False)

                pending_tamper = voucher(dt, "Pending")
                pending_tamper._old = voucher(dt, "Pending")
                pending_tamper.custom_return_reason = "私自篡改"
                self.check(role, pending_tamper, "before_validate", False)

                ret_edit_tamper = voucher(dt, "Returned")
                ret_edit_tamper._old = voucher(dt, "Returned")
                ret_edit_tamper._old.custom_return_reason = "原原因"
                ret_edit_tamper.custom_return_reason = "被篡改原因"
                self.check(role, ret_edit_tamper, "before_validate", False)

                resub_tamper = voucher(dt, "Pending")
                resub_tamper._old = voucher(dt, "Returned")
                resub_tamper._old.custom_return_reason = "原原因"
                resub_tamper.custom_return_reason = ""
                self.check(role, resub_tamper, "before_validate", False)

                # 3. Returned -> Pending (resubmit by makers, preserving custom_return_reason)
                resub = voucher(dt, "Pending")
                resub._old = voucher(dt, "Returned")
                resub._old.custom_return_reason = "单价需重新确认"
                resub.custom_return_reason = "单价需重新确认"
                self.check(role, resub, "before_validate", role in makers)

                # 4. Returned -> Approved direct jump strictly blocked for EVERY role
                jump = voucher(dt, "Approved")
                jump._old = voucher(dt, "Returned")
                self.check(role, jump, "before_validate", False)
                self.check(role, jump, "before_submit", False)

    def test_v22_req05_atomic_return_api_and_trade_fields(self):
        from hardware_erp import trade_fields

        self.site.PermissionError = PermissionError
        self.site.local.response = {}
        self.site.db.get_value.return_value = "System User"
        self.wf.is_transition_condition_satisfied.return_value = True

        # Legacy record_return_reason must reject bypass directly
        with self.assertRaises(ValueError):
            er.record_return_reason("Purchase Order", "PO-1", "绕过")

        def make_doc(*, can_read=True, can_write=True, company=COMPANY, state="Pending", docstatus=0, modified="2026-12-26 10:00:00"):
            d = Voucher(
                doctype="Purchase Order", name="PO-1", company=company, owner="clerk@example.invalid",
                modified_by="clerk@example.invalid", currency="CNY", grand_total=100,
                docstatus=docstatus, workflow_state=state, modified=modified,
                custom_return_reason="", flags=Row(),
                meta=SimpleNamespace(get_workflow=lambda: "Approval", has_field=lambda f: f == "custom_return_reason"),
            )
            d.has_permission = lambda perm: can_read if perm == "read" else can_write
            d.add_comment = MagicMock()
            return d

        doc = make_doc()
        self.site.get_doc.return_value = doc

        # Guest, Administrator, Website User rejected
        self.site.session.user = "Guest"
        with self.assertRaises(PermissionError):
            er.return_document_for_revision("Purchase Order", "PO-1", "价格错误", expected_modified=doc.modified)
        self.site.session.user = "Administrator"
        self.site.get_roles.return_value = ["System Manager"]
        with self.assertRaises(PermissionError):
            er.return_document_for_revision("Purchase Order", "PO-1", "价格错误", expected_modified=doc.modified)
        self.site.session.user = "web@example.invalid"
        self.site.db.get_value.return_value = "Website User"
        self.site.get_roles.return_value = [er.FINANCE]
        with self.assertRaises(PermissionError):
            er.return_document_for_revision("Purchase Order", "PO-1", "价格错误", expected_modified=doc.modified)
        self.site.db.get_value.return_value = "System User"

        # Non-approver role rejected
        self.site.session.user = "clerk@example.invalid"
        self.site.get_roles.return_value = [er.CLERK]
        with self.assertRaises(PermissionError):
            er.return_document_for_revision("Purchase Order", "PO-1", "价格错误", expected_modified=doc.modified)
        self.site.get_roles.return_value = [er.DIRECTOR]
        with self.assertRaises(PermissionError):
            er.return_document_for_revision("Purchase Order", "PO-1", "价格错误", expected_modified=doc.modified)

        # Valid approver, missing read or write permission rejected
        self.site.session.user = "finance@example.invalid"
        self.site.get_roles.return_value = [er.FINANCE]
        self.site.get_doc.return_value = make_doc(can_read=False, can_write=True)
        with self.assertRaises(PermissionError):
            er.return_document_for_revision("Purchase Order", "PO-1", "价格错误", expected_modified=doc.modified)
        self.site.get_doc.return_value = make_doc(can_read=True, can_write=False)
        with self.assertRaises(PermissionError):
            er.return_document_for_revision("Purchase Order", "PO-1", "价格错误", expected_modified=doc.modified)

        # Invalid arguments, wrong state, synthetic company, and expected_modified 409 conflict
        self.site.get_doc.return_value = doc
        for bad_args in (
            ("Quotation", "Q-1", "原因"),
            ("Purchase Order", "", "原因"),
            ("Purchase Order", "PO-1", "   "),
            ("Purchase Order", "PO-1", "x" * 501),
        ):
            with self.assertRaises(ValueError):
                er.return_document_for_revision(*bad_args)
        self.site.get_doc.return_value = make_doc(state="Returned")
        with self.assertRaises(ValueError):
            er.return_document_for_revision("Purchase Order", "PO-1", "原因", expected_modified=doc.modified)
        self.site.get_doc.return_value = make_doc(docstatus=1)
        with self.assertRaises(ValueError):
            er.return_document_for_revision("Purchase Order", "PO-1", "原因", expected_modified=doc.modified)
        self.site.get_doc.return_value = make_doc(company=R1)
        with self.assertRaises(ValueError):
            er.return_document_for_revision("Purchase Order", "PO-1", "原因", expected_modified=doc.modified)
        self.site.get_doc.return_value = make_doc(modified="2026-12-26 10:00:00")
        with self.assertRaises(ValueError) as conflict_err:
            er.return_document_for_revision("Purchase Order", "PO-1", "原因", expected_modified="2026-12-26 09:00:00")
        self.assertEqual(conflict_err.exception.http_status_code, 409)
        self.assertEqual(self.site.local.response["http_status_code"], 409)

        for missing in ({}, {"expected_modified": None}, {"expected_modified": "  "}):
            with self.assertRaises(ValueError) as missing_err:
                er.return_document_for_revision("Purchase Order", "PO-1", "原因", **missing)
            self.assertEqual(missing_err.exception.http_status_code, 422)
            self.assertEqual(self.site.local.response["http_status_code"], 422)
        self.wf.apply_workflow.assert_not_called()

        # Workflow transition condition mismatch rejected
        self.site.get_doc.return_value = make_doc()
        self.wf.is_transition_condition_satisfied.return_value = False
        with self.assertRaises(PermissionError):
            er.return_document_for_revision("Purchase Order", "PO-1", "原因", expected_modified=doc.modified)
        self.wf.is_transition_condition_satisfied.return_value = True

        # Atomic failure: if apply_workflow fails, add_comment MUST NOT be called and _RETURN_CONTEXT cleaned up
        fail_doc = make_doc()
        self.site.get_doc.return_value = fail_doc
        self.wf.apply_workflow.side_effect = RuntimeError("workflow failed")
        with self.assertRaises(RuntimeError):
            er.return_document_for_revision("Purchase Order", "PO-1", "价格超预算", expected_modified=doc.modified)
        fail_doc.add_comment.assert_not_called()
        self.assertIsNone(er._RETURN_CONTEXT.get())

        # Valid atomic call: locks row (for_update=True), runs validate_enterprise_approval inside apply_workflow, adds comment
        ok_doc = make_doc(modified="2026-12-26 10:00:00")
        self.site.get_doc.return_value = ok_doc

        def fake_apply_workflow(target_doc, action):
            self.assertEqual(action, "退回")
            old_snap = Voucher(copy.deepcopy(target_doc.as_dict()))
            old_snap.workflow_state = "Pending"
            old_snap.custom_return_reason = ""
            target_doc._old = old_snap
            target_doc.workflow_state = "Returned"
            target_doc.modified = "2026-12-26 10:01:00"
            self.guard.check_before_validation(target_doc, "before_validate")
            return target_doc

        self.wf.apply_workflow.side_effect = fake_apply_workflow
        res = er.return_document_for_revision(
            "Purchase Order", "PO-1", "  含税单价超预算  ", expected_modified="2026-12-26 10:00:00"
        )
        self.site.get_doc.assert_called_with("Purchase Order", "PO-1", for_update=True)
        self.assertEqual(res, dict(
            doctype="Purchase Order",
            docname="PO-1",
            workflow_state="Returned",
            reason="含税单价超预算",
            modified="2026-12-26 10:01:00",
        ))
        self.assertEqual(ok_doc.custom_return_reason, "含税单价超预算")
        ok_doc.add_comment.assert_called_once_with("Comment", "审批退回原因：含税单价超预算")
        self.assertIsNone(er._RETURN_CONTEXT.get())

        # Verify trade_fields.install registers custom_return_reason on all 9 approval doctypes
        fake_cf = MagicMock()
        with patch.dict(sys.modules, {"frappe.custom.doctype.custom_field.custom_field": fake_cf}):
            trade_fields.install()
        installed = fake_cf.create_custom_fields.call_args.args[0]
        for dt in er.APPROVERS:
            fields_by_name = {f["fieldname"]: f for f in installed[dt]}
            self.assertIn("custom_return_reason", fields_by_name)
            self.assertEqual(fields_by_name["custom_return_reason"]["fieldtype"], "Small Text")
            self.assertEqual(fields_by_name["custom_return_reason"]["read_only"], 1)
            self.assertEqual(fields_by_name["custom_return_reason"]["no_copy"], 1)
