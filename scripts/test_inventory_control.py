"""Offline CR-008 invariants and document boundary tests."""

import importlib.util
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/hardware_erp"))
from hardware_erp import hooks, inventory_control as inv, trade_fields


class Record(dict):
    __getattr__ = dict.get
    __setattr__ = dict.__setitem__


class Forbidden(PermissionError):
    http_status_code = 403


def reject(message, exc=ValueError):
    raise exc(message)


def reservation(qty=60, **extra):
    return dict(voucher_type="Sales Order", voucher_no="SO-A", voucher_detail_no="LINE",
                reserved_qty=qty, **extra)


LINE = dict(against_sales_order="SO-A", so_detail="LINE")


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.site = MagicMock()
        self.site.throw = reject
        self.site.ValidationError = ValueError
        self.site.PermissionError = Forbidden
        self.site.session.user = "test"
        self.site.local.response = {}
        self.site.has_permission.return_value = True
        self.site.get_roles.return_value = ["业务员"]
        target = patch.object(inv, "frappe", self.site)
        target.start()
        self.addCleanup(target.stop)

    def test_money(self):
        self.assertEqual(inv.compute_tax_inclusive_amount("1.5", "1.23"), Decimal("1.85"))
        self.assertEqual(inv.compute_tax_inclusive_amount(10, 113), Decimal("1130.00"))
        self.assertIsNone(inv.compute_tax_inclusive_amount(5, None))
        self.assertEqual(inv.tax_exclusive_from_inclusive(113), Decimal("100.0000"))
        self.assertEqual(inv.tax_exclusive_from_inclusive(1), Decimal(".8850"))
        self.assertEqual(inv.tax_inclusive_from_exclusive("0.50"), Decimal(".57"))
        for invalid in ("NaN", "-1", "inf", "invalid"):
            with self.assertRaises(ValueError):
                inv.nonnegative(invalid, "含税单价")

    def test_explicit_zero_and_valuation(self):
        self.assertEqual(inv.resolve_rate(dict(custom_tax_inclusive_rate=0), 1), (0, "custom"))
        self.assertEqual(inv.resolve_rate(dict(custom_tax_inclusive_rate=0, custom_tax_price_set=0), 100),
                         (113, "cost_converted"))
        self.assertEqual(inv.resolve_rate(dict(custom_trade_reference_cost=100)), (113, "cost_converted"))
        self.assertEqual(inv.resolve_rate({}), (None, "unset"))

    def test_impa_validation_and_duplicate(self):
        with patch.dict(sys.modules, {"frappe": self.site}):
            self.site.db.get_value.return_value = None
            doc = Record(name="A", custom_impa_code="   AX/1.2_-   ")
            trade_fields.validate_item_inventory_fields(doc)
            self.assertEqual(doc.custom_impa_code, "AX/1.2_-")
            self.assertEqual(self.site.db.get_value.call_args.args[1]["name"], ["!=", "A"])
            self.site.db.get_value.return_value = "B"
            with self.assertRaisesRegex(ValueError, "其他启用"):
                trade_fields.validate_item_inventory_fields(doc)
            doc.disabled = 1
            trade_fields.validate_item_inventory_fields(doc)
            doc.custom_impa_code = ""
            trade_fields.validate_item_inventory_fields(doc)
            doc.custom_tax_inclusive_rate = "NaN"
            with self.assertRaises(ValueError):
                trade_fields.validate_item_inventory_fields(doc)
        for code in ("A B", "a" * 33, "商品", "a@b"):
            with self.assertRaises(ValueError):
                inv.normalize_impa(code)

    def test_snapshot_and_hooks(self):
        with patch.dict(sys.modules, {"frappe": self.site}):
            self.site.get_cached_doc.return_value = Record(custom_impa_code="A-1")
            row = Record(item_code="A")
            row.set = row.__setitem__
            trade_fields.populate_product_details(SimpleNamespace(items=[row], get_doc_before_save=lambda: None))
            self.assertEqual(row.custom_impa_code, "A-1")
        self.assertEqual(len(trade_fields.TRADE_DOCUMENTS), 7)
        for dt in ("Delivery Note", "Stock Entry"):
            for event in ("before_validate", "before_submit"):
                values = hooks.doc_events[dt][event]
                self.assertIn("hardware_erp.inventory_control.validate_outbound_stock_lock", values)
                self.assertTrue(values[0].startswith("hardware_erp.approval."))

    def test_edit_modes(self):
        self.assertEqual(inv.resolve_inventory_edit_mode("Administrator", []), "director_direct")
        for role in ("企业主管", "System Manager"):
            self.assertEqual(inv.resolve_inventory_edit_mode("test", [role]), "director_direct")
        for role in ("仓库负责人", "Stock Manager", "R1库存经办", "R1库存复核"):
            self.assertEqual(inv.resolve_inventory_edit_mode("test", [role]), "warehouse_manager")
        for role in ("业务员", "R1销售经办", "R1采购经办", "R1财务经办"):
            self.assertEqual(inv.resolve_inventory_edit_mode("test", [role]), "readonly")
        finance = ["财务与采购负责人", "System Manager", "Stock Manager"]
        self.assertEqual(inv.resolve_inventory_edit_mode("test", finance), "readonly")
        self.assertEqual(inv.resolve_inventory_edit_mode("test", finance + ["企业主管"]), "director_direct")

    def test_enterprise_grid_and_role_conflicts(self):
        from hardware_erp.enterprise_roles import permission_spec

        with patch.object(inv, "_scope", return_value=("C", [], "CNY", [])), \
                patch.object(inv, "_records", return_value=[]), patch.object(inv, "report_tiers", return_value=[]), \
                patch.object(inv, "_prices", return_value={}):
            for role, mode in (("企业主管", "director_direct"), ("仓库负责人", "warehouse_manager"),
                               ("业务员", "readonly"), ("财务与采购负责人", "readonly")):
                self.site.get_roles.return_value = [role, "System Manager"] if role in ("企业主管", "财务与采购负责人") else [role]
                self.site.has_permission.side_effect = lambda dt, perm: bool(permission_spec(dt, role)[perm])
                caps = inv.get_inventory_grid({})["capabilities"]
                self.assertEqual(caps["stock_edit_role_mode"], mode)
                self.assertTrue(caps["role_hint"])
                self.assertEqual(caps["can_adjust_stock"], mode != "readonly")
                self.assertEqual(caps["can_manage_reservation"], mode != "readonly")
                self.assertEqual(caps["can_direct_adjust_stock"], role == "企业主管")
                for key in ("can_manage_inventory_ledger", "can_create_item", "can_edit_item", "can_create_warehouse"):
                    self.assertEqual(caps[key], mode != "readonly")
                if mode == "readonly":
                    with self.assertRaises(Forbidden):
                        inv.save_inventory_row(dict(warehouse="W", item_code="A", qty=2))
                    self.assertEqual(self.site.local.response["error_code"], "INVENTORY_EDIT_FORBIDDEN")
                    self.site.get_doc.assert_not_called()
        self.assertEqual(inv.resolve_inventory_edit_mode("demo", ["System Manager"], company="C"), "director_direct")
        for roles in (["业务员", "System Manager"], ["财务与采购负责人", "System Manager"], ["R1库存经办"]):
            self.assertEqual(inv.resolve_inventory_edit_mode("demo", roles, company="C"), "readonly")

    def test_ledger_grid_and_lock_details_with_full_native_permissions(self):
        events = inv._empty()
        events["reservations"] = [Record(reservation(), sre_name="SRE1", remaining_locked_qty=60)]
        whs = [Record(name="W", warehouse_name="测试仓")]
        with patch.object(inv, "_scope") as scope, patch.object(inv, "_records", return_value=[]), \
                patch.object(inv, "_price_lists", return_value={"零售价"}), \
                patch.object(inv, "report_tiers", return_value=[]), patch.object(inv, "_prices", return_value={}), \
                patch.object(inv, "_snapshot", return_value=({}, events)):
            for company in ("C", *inv.SYNTHETIC):
                scope.return_value = (company, [], "CNY", whs)
                for user, roles, allowed in (("Administrator", [], True), ("demo", ["企业主管"], True),
                                             ("demo", ["System Manager"], True), ("demo", ["仓库负责人"], True),
                                             ("demo", ["业务员"], False),
                                             ("demo", ["财务与采购负责人", "System Manager"], False)):
                    with self.subTest(company=company, user=user, roles=roles):
                        self.site.session.user = user
                        self.site.get_roles.return_value = roles
                        caps = inv.get_inventory_grid({})["capabilities"]
                        for key in ("can_manage_inventory_ledger", "can_create_item", "can_edit_item",
                                    "can_edit_price", "can_adjust_stock", "can_create_warehouse",
                                    "can_manage_reservation"):
                            self.assertIs(caps[key], allowed, key)
                        self.assertIs(caps["can_direct_adjust_stock"], caps["inventory_edit_mode"] == "director_direct")
                        self.assertTrue(caps["can_export"])
                        details = inv.get_stock_lock_details("A", "W", company)
                        self.assertIs(details["reservations"][0]["can_cancel"], allowed)
            self.site.session.user = "Administrator"
            self.site.has_permission.side_effect = lambda dt, perm, doc=None: perm == "read"
            caps = inv.get_inventory_grid({})["capabilities"]
            self.assertTrue(caps["can_manage_inventory_ledger"])
            self.assertFalse(any(v for k, v in caps.items() if k.startswith("can_") and k != "can_manage_inventory_ledger"))
            self.assertFalse(inv.get_stock_lock_details("A", "W")["reservations"][0]["can_cancel"])

    def test_managers_can_create_edit_price_and_create_warehouse(self):
        self.site.db.exists.return_value = False
        self.site.db.get_value.return_value = "默认叶子分类"
        with patch.object(inv, "_scope", return_value=("C", [], "CNY", [])), \
                patch.object(inv, "_insert_warehouse", return_value=Record(name="W", company="C")) as create, \
                patch.object(inv, "inventory_grid", return_value={"rows": [{"item_code": "A"}]}), \
                patch.object(inv, "_price_lists", return_value={"零售价"}), \
                patch.object(inv, "report_tiers", return_value=[dict(name="零售价")]), \
                patch.object(inv, "_prices", return_value={}):
            for user, roles in (("Administrator", []), ("demo", ["企业主管"]), ("demo", ["System Manager"]),
                                ("demo", ["仓库负责人"])):
                with self.subTest(user=user, roles=roles):
                    self.site.session.user = user
                    self.site.get_roles.return_value = roles
                    item, price = MagicMock(is_stock_item=True), MagicMock()
                    item.name = "A"
                    self.site.get_doc.side_effect = [item, item, price]
                    row = dict(company="C", warehouse="W", item_code="A", item_name="示例")
                    inv.save_inventory_row(dict(row, is_new=1))
                    self.assertEqual(self.site.get_doc.call_args.args[0]["item_group"], "默认叶子分类")
                    item.insert.assert_called_once()
                    inv.save_inventory_row(dict(row, item_name="更新", prices={"零售价": 12}))
                    item.set.assert_any_call("item_name", "更新")
                    item.save.assert_called_once()
                    price.insert.assert_called_once()
                    inv.create_warehouse("测试仓", "C")
                    create.assert_called_once_with("测试仓", "C", None)
                    create.reset_mock()

    def test_403_before_changes(self):
        self.site.get_doc.return_value.is_stock_item = True
        with patch.object(inv, "_scope", return_value=("C", [], "CNY", [])), patch.object(inv, "_bins", return_value={}):
            with self.assertRaisesRegex(Forbidden, "当前岗位无权") as denied:
                inv.save_inventory_row(dict(warehouse="W", item_code="A", qty=10))
            self.assertEqual(denied.exception.http_status_code, 403)
            self.assertEqual(self.site.local.response["error_code"], "INVENTORY_EDIT_FORBIDDEN")
            self.site.get_doc.return_value.save.assert_not_called()

    def test_metadata_save_is_isolated_and_versioned(self):
        self.site.get_roles.return_value = ["企业主管"]
        item = self.site.get_doc.return_value
        item.is_stock_item, item.modified, item.name = True, "v2", "A"
        row = inv._row(dict(name="A", modified="v2"), "W", dict(actual_qty=7, modified="b2"), inv._empty())
        self.assertEqual((row["item_modified"], row["bin_modified"]), ("v2", "b2"))
        payload = dict(warehouse="W", item_code="A", item_name="更新")
        with patch.object(inv, "_scope", return_value=("C", [], "CNY", [])), patch.object(inv, "_stock_voucher") as post, \
                patch.object(inv, "inventory_grid", return_value={"rows": [row]}), patch.object(inv, "_save_prices"):
            for qty in (10, 0, "7"):
                with self.assertRaisesRegex(ValueError, "已分离"):
                    inv.save_inventory_row(dict(payload, qty=qty))
                self.assertEqual(self.site.local.response["error_code"], "STOCK_ADJUSTMENT_SEPARATED")
                self.assertEqual(self.site.local.response["http_status_code"], 422)
            with self.assertRaisesRegex(ValueError, "他人更新"):
                inv.save_inventory_row(dict(payload, expected_item_modified="v1"))
            self.site.get_doc.assert_called_once_with("Item", "A", for_update=True)
            self.assertEqual(self.site.local.response, dict(error_code="ITEM_CONFLICT", http_status_code=409,
                                                           current_item_modified="v2"))
            item.save.assert_not_called()
            result = inv.save_inventory_row(dict(payload, expected_item_modified="v2"))
            self.assertIsNone(result["stock_voucher"])
            self.assertEqual(result["row"]["qty"], 7)
            item.save.assert_called_once()
            item.set.assert_called_with("item_name", "更新")
            for qty in ("", None):
                inv.save_inventory_row(dict(payload, qty=qty, is_new=True))
            post.assert_not_called()
            item.get.return_value = None
            post.return_value = dict(status_label="已过账")
            inv.save_inventory_row(dict(payload, qty=10, is_new=True))
            self.assertEqual(post.call_args.args[3], 10)

    def test_adjustment_guards_and_native_audit(self):
        self.site.get_roles.return_value = ["企业主管"]
        item = Record(name="A", is_stock_item=1, stock_uom="件")
        doc = MagicMock(doctype="Stock Entry", docstatus=0)
        doc.submit.side_effect = lambda: setattr(doc, "docstatus", 1)
        self.site.get_doc.side_effect = lambda dt, *a, **kw: item if dt == "Item" else doc
        payload = dict(warehouse="W", item_code="A", target_qty=0, expected_qty=7,
                       adjustment_reason=" 盘亏 ", adjustment_note="测试")
        balance = {("W", "A"): dict(actual_qty=7, modified="b2", valuation_rate=1)}
        with patch.object(inv, "_scope", return_value=("C", [], "CNY", [])), \
                patch.object(inv, "_bins", return_value=balance) as bins, \
                patch.object(inv, "inventory_grid", return_value={"rows": [{"qty": 0}]}):
            for changes, code in [
                *[(dict(target_qty=x), "INVALID_TARGET_QTY") for x in ("", None, -1, "NaN", " ")],
                *[(dict(expected_qty=x), "EXPECTED_QTY_REQUIRED") for x in ("", None)],
                (dict(expected_qty=-1), "INVALID_EXPECTED_QTY"),
                (dict(adjustment_reason="  "), "ADJUSTMENT_REASON_REQUIRED"),
                (dict(adjustment_reason="其他", adjustment_note=" "), "ADJUSTMENT_NOTE_REQUIRED"),
                (dict(expected_qty=10), "STOCK_CONFLICT"),
                (dict(expected_bin_modified="b1"), "STOCK_CONFLICT"),
                (dict(target_qty=7), "NO_STOCK_CHANGE"),
                ({}, "ZERO_STOCK_CONFIRM_REQUIRED"),
            ]:
                with self.subTest(changes=changes), self.assertRaises(ValueError) as err:
                    inv.adjust_inventory_stock({**payload, **changes})
                response = self.site.local.response
                self.assertEqual(response["error_code"], code)
                self.assertEqual(response["http_status_code"], 409 if code == "STOCK_CONFLICT" else 422)
                self.assertEqual(err.exception.http_status_code, response["http_status_code"])
                if code == "STOCK_CONFLICT":
                    self.assertEqual(response["conflict"], dict(current_qty=7, expected_qty=changes.get("expected_qty", 7),
                                                                bin_modified="b2"))
            doc.insert.assert_not_called()
            result = inv.adjust_inventory_stock(dict(payload, confirm_zero_stock=True, expected_bin_modified="b2"))
            bins.assert_called_with(["W"], ["A"], lock=True)
            doc.insert.assert_called_once()
            doc.submit.assert_called_once()
            voucher = self.site.get_doc.call_args.args[0]
            self.assertEqual(voucher["purpose"], "Material Issue")
            self.assertEqual(voucher["items"][0]["qty"], 7)
            self.assertRegex(voucher["remarks"], "盘亏.*测试.*7 → 0.*-7")
            self.assertEqual(result["adjustment"], dict(reason="盘亏", note="测试", before_qty=7, after_qty=0, delta=-7))

    def test_direct_adjustment_token_not_forgeable(self):
        self.site.get_roles.return_value = ["企业主管"]
        doc = Record(doctype="Stock Entry", purpose="Material Receipt", docstatus=0, company="C",
                     flags=Record(inventory_direct=True))
        self.assertFalse(inv.is_direct_adjustment(doc))
        doc.flags.inventory_direct = inv._DIRECT
        self.assertTrue(inv.is_direct_adjustment(doc))
        for doc.company in inv.SYNTHETIC:
            self.assertFalse(inv.is_direct_adjustment(doc))

    def test_native_voucher_path(self):
        item = Record(name="A", stock_uom="件")
        for role, company, submit in [("企业主管", "C", True), ("仓库负责人", "C", False),
                                      ("企业主管", inv.SYNTHETIC[1], False)]:
            self.site.get_roles.return_value = [role]
            doc = MagicMock(doctype="Stock Entry", docstatus=0)
            doc.submit.side_effect = lambda: setattr(doc, "docstatus", 1)
            self.site.get_doc.return_value = doc
            result = inv._stock_voucher(item, company, "W", 10, 100, True)
            doc.insert.assert_called_once()
            self.assertEqual(doc.submit.called, submit)
            self.assertEqual(result["docstatus"], int(submit))
            self.assertEqual(self.site.get_doc.call_args.args[0]["items"][0]["basic_rate"], 100)

    def test_setup_idempotent(self):
        self.assertEqual(len(set(inv.COUNTING_UOMS)), 21)
        self.assertTrue({"件", "对", "袋"}.issubset(inv.COUNTING_UOMS))
        self.site.db.exists.side_effect = lambda dt, name: name != "件"
        inv.ensure_counting_uoms()
        self.assertEqual(self.site.get_doc.call_args.args[0]["must_be_whole_number"], 1)
        self.site.db.get_value.side_effect = [None, None, Record(name="W"), Record(name="E")]
        with patch.object(inv, "_insert_warehouse", side_effect=[Record(name="W"), Record(name="E")]) as create:
            for _ in range(2):
                self.assertEqual(inv.ensure_default_warehouses("C"), ["W", "E"])
            self.assertEqual([c.args[0] for c in create.call_args_list], ["主仓库", "电商仓库"])

    def test_so_dedup(self):
        orders = [dict(**LINE, remaining_qty=100)]
        drafts = [dict(**LINE, stock_qty=60)]
        metrics = inv.compute_stock_control_metrics(100, [reservation()], drafts, sales_orders=orders)
        self.assertEqual(metrics["reserved_stock_qty"], 60)
        self.assertEqual(metrics["unsettled_out_qty"], 60)
        self.assertEqual(metrics["pending_so_qty"], 40)
        self.assertEqual(metrics["pending_so_total_qty"], 100)
        self.assertEqual(metrics["free_available_qty"], 40)
        self.assertEqual(metrics["unsettled_out_breakdown"], dict(
            draft_out_qty=60, covered_draft_out_qty=60, uncovered_draft_out_qty=0, unreserved_so_qty=40
        ))
        drafts.append(dict(stock_qty=15))
        metrics = inv.compute_stock_control_metrics(100, [reservation()], drafts, sales_orders=orders)
        self.assertEqual(metrics["unsettled_out_breakdown"]["uncovered_draft_out_qty"], 15)
        self.assertEqual(metrics["unsettled_out_qty"], 75)
        self.assertEqual(metrics["pending_so_qty"], 40)
        self.assertEqual(metrics["free_available_qty"], 25)
        self.assertEqual(metrics["projected_available_qty"], -15)

    def test_split_drafts_partial_delivery_and_release(self):
        drafts = [dict(**LINE, stock_qty=40), dict(**LINE, stock_qty=35)]
        locks = [reservation(70, delivered_qty=10), reservation(50, status="Cancelled"), reservation(5, docstatus=0)]
        m = inv.compute_stock_control_metrics(100, locks, drafts, sales_orders=[dict(**LINE, remaining_qty=90)])
        self.assertEqual(m["reserved_stock_qty"], 60)
        self.assertEqual(m["unsettled_out_qty"], 75)
        self.assertEqual(m["unsettled_out_breakdown"]["covered_draft_out_qty"], 60)
        self.assertEqual(m["unsettled_out_breakdown"]["uncovered_draft_out_qty"], 15)
        self.assertEqual(m["pending_so_qty"], 15)
        self.assertEqual(m["unsettled_out_breakdown"]["unreserved_so_qty"], 15)
        self.assertEqual(m["free_available_qty"], 25)
        self.assertEqual(inv.compute_stock_control_metrics(100, [reservation(status="Cancelled")])["free_available_qty"], 100)

    def test_po_dedup(self):
        m = inv.compute_stock_control_metrics(0, draft_in=[dict(purchase_order_item="PO1", stock_qty=8)],
                                              purchase_orders=[dict(purchase_order_item="PO1", remaining_qty=20)])
        self.assertEqual(m["unsettled_in_breakdown"], dict(draft_in_qty=8, pending_po_qty=12))
        self.assertEqual(m["unsettled_in_qty"], 8)
        self.assertEqual(m["pending_po_qty"], 12)
        self.assertEqual(m["free_available_qty"], 0)
        self.assertEqual(m["projected_available_qty"], 20)

    def test_v22_req04_lock_and_drilldown_exact_identity(self):
        self.site._ = lambda text: text
        self.site.db.get_value.return_value = "示例商品"
        whs = [Record(name="W", warehouse_name="主仓库")]

        # Case 1: Lock 7 + linked draft DN 7 -> summary unsettled_out_qty == 7 (never 0 vs detail 7!)
        events = inv._empty()
        events["reservations"] = [Record(reservation(7), sre_name="SRE-1", remaining_locked_qty=7, status="Reserved")]
        events["draft_out"] = [Record(**LINE, doctype="Delivery Note", name="DN-1", detail="DNI-1",
                                      stock_qty=7, party="CUST-1", date="2026-12-25")]
        events["sales_orders"] = [Record(**LINE, doctype="Sales Order", name="SO-A", detail="LINE",
                                         remaining_qty=7, party="CUST-1", date="2026-12-24")]
        summary = inv.compute_stock_control_metrics(10, **events)
        with patch.object(inv, "_scope", return_value=("C", [], "CNY", whs)), \
                patch.object(inv, "_snapshot", return_value=(summary, events)):
            details = inv.get_stock_lock_details("A", "W", "C")
        self.assertEqual(details["summary"]["reserved_stock_qty"], 7)
        self.assertEqual(details["summary"]["unsettled_out_qty"], 7)
        self.assertEqual(details["summary"]["unsettled_out_breakdown"]["covered_draft_out_qty"], 7)
        self.assertEqual(details["summary"]["unsettled_out_breakdown"]["uncovered_draft_out_qty"], 0)
        self.assertEqual(details["summary"]["pending_so_qty"], 0)
        self.assertEqual(details["summary"]["free_available_qty"], 3)
        self.assertEqual(sum(d["remaining_locked_qty"] for d in details["reservations"]), details["summary"]["reserved_stock_qty"])
        self.assertEqual(len(details["unsettled_out_docs"]), 1)
        out_doc = details["unsettled_out_docs"][0]
        self.assertEqual((out_doc["doc_qty"], out_doc["qty"], out_doc["lock_covered_qty"], out_doc["net_uncovered_qty"]),
                         (7, 7, 7, 0))
        self.assertEqual(sum(d["doc_qty"] for d in details["unsettled_out_docs"]), details["summary"]["unsettled_out_qty"])
        self.assertEqual(sum(d["lock_covered_qty"] for d in details["unsettled_out_docs"]),
                         details["summary"]["unsettled_out_breakdown"]["covered_draft_out_qty"])
        self.assertEqual(sum(d["net_uncovered_qty"] for d in details["unsettled_out_docs"]),
                         details["summary"]["unsettled_out_breakdown"]["uncovered_draft_out_qty"])
        self.assertEqual(details["pending_so_docs"], [])

        # Case 2: Same SO line locked 7 + two draft DNs (4 and 6) passed out of order -> deterministic allocation
        events2 = inv._empty()
        events2["reservations"] = [Record(reservation(7), sre_name="SRE-1", remaining_locked_qty=7, status="Partially Reserved")]
        events2["draft_out"] = [
            Record(**LINE, doctype="Delivery Note", name="DN-2", detail="DNI-2", stock_qty=6, party="CUST-1", date="2026-12-26"),
            Record(**LINE, doctype="Delivery Note", name="DN-1", detail="DNI-1", stock_qty=4, party="CUST-1", date="2026-12-25"),
        ]
        summary2 = inv.compute_stock_control_metrics(15, **events2)
        with patch.object(inv, "_scope", return_value=("C", [], "CNY", whs)), \
                patch.object(inv, "_snapshot", return_value=(summary2, events2)):
            details2 = inv.get_stock_lock_details("A", "W", "C")
        self.assertEqual([d["name"] for d in details2["unsettled_out_docs"]], ["DN-1", "DN-2"])
        self.assertEqual([(d["doc_qty"], d["lock_covered_qty"], d["net_uncovered_qty"]) for d in details2["unsettled_out_docs"]],
                         [(4, 4, 0), (6, 3, 3)])
        self.assertEqual(sum(d["doc_qty"] for d in details2["unsettled_out_docs"]), details2["summary"]["unsettled_out_qty"])
        self.assertEqual(sum(d["lock_covered_qty"] for d in details2["unsettled_out_docs"]),
                         details2["summary"]["unsettled_out_breakdown"]["covered_draft_out_qty"])
        self.assertEqual(sum(d["net_uncovered_qty"] for d in details2["unsettled_out_docs"]),
                         details2["summary"]["unsettled_out_breakdown"]["uncovered_draft_out_qty"])
        self.assertEqual(details2["summary"]["free_available_qty"], 5)

    def test_v22_req04_pending_so_and_pending_po_separated_from_unsettled_drafts(self):
        self.site._ = lambda text: text
        whs = [Record(name="W", warehouse_name="主仓库")]
        events = inv._empty()
        events["sales_orders"] = [Record(**LINE, doctype="Sales Order", name="SO-1", detail="LINE",
                                         remaining_qty=10, party="CUST-1", date="2026-12-25")]
        events["purchase_orders"] = [Record(purchase_order_item="POI-1", doctype="Purchase Order", name="PO-1",
                                            detail="POI-1", remaining_qty=20, party="SUP-1", date="2026-12-25")]
        summary = inv.compute_stock_control_metrics(50, **events)
        self.assertEqual(summary["unsettled_out_qty"], 0)
        self.assertEqual(summary["pending_so_qty"], 10)
        self.assertEqual(summary["pending_so_total_qty"], 10)
        self.assertEqual(summary["unsettled_in_qty"], 0)
        self.assertEqual(summary["pending_po_qty"], 20)
        self.assertEqual(summary["free_available_qty"], 50)
        self.assertEqual(summary["projected_available_qty"], 60)
        with patch.object(inv, "_scope", return_value=("C", [], "CNY", whs)), \
                patch.object(inv, "_snapshot", return_value=(summary, events)):
            details = inv.get_stock_lock_details("A", "W", "C")
        self.assertEqual(details["unsettled_out_docs"], [])
        self.assertEqual(details["unsettled_in_docs"], [])
        self.assertEqual(len(details["pending_so_docs"]), 1)
        self.assertEqual((details["pending_so_docs"][0]["category"], details["pending_so_docs"][0]["qty"]),
                         ("unreserved_so", 10))
        self.assertEqual(len(details["pending_po_docs"]), 1)
        self.assertEqual((details["pending_po_docs"][0]["category"], details["pending_po_docs"][0]["qty"]),
                         ("pending_po", 20))

    def test_v22_audit5_restricted_drilldown_and_non_so_sre_consistency(self):
        self.site._ = lambda text: text
        self.site.db.get_value.side_effect = lambda dt, name, field: "私密客户A" if dt == "Sales Order" else "示例商品"
        whs = [Record(name="W", warehouse_name="主仓库")]

        events = inv._empty()
        events["reservations"] = [
            Record(reservation(6), sre_name="SRE-SO", remaining_locked_qty=6, status="Reserved"),
            Record(voucher_type="Work Order", voucher_no="WO-SECRET", voucher_detail_no="WOI-1",
                   sre_name="SRE-WO", reserved_qty=4, delivered_qty=0, remaining_locked_qty=4, status="Reserved"),
        ]
        events["draft_out"] = [
            Record(**LINE, doctype="Delivery Note", name="DN-VIS", detail="DNI-1",
                   stock_qty=4, party="客户可见", date="2026-12-25"),
            Record(doctype="Delivery Note", name="DN-SECRET", detail="DNI-2",
                   stock_qty=3, party="私密客户B", date="2026-12-26"),
        ]
        events["draft_in"] = [
            Record(doctype="Purchase Receipt", name="PR-SECRET", detail="PRI-1",
                   purchase_order_item="POI-1", stock_qty=5, party="私密供应商", date="2026-12-25"),
        ]
        events["sales_orders"] = [
            Record(**LINE, doctype="Sales Order", name="SO-A", detail="LINE",
                   remaining_qty=9, party="私密客户A", date="2026-12-24"),
        ]
        events["purchase_orders"] = [
            Record(doctype="Purchase Order", name="PO-SECRET", detail="POI-1",
                   purchase_order_item="POI-1", remaining_qty=12, party="私密供应商", date="2026-12-24"),
        ]
        summary = inv.compute_stock_control_metrics(20, **events)

        # 1. Full read permissions: non-SO SRE (Work Order) is shown cleanly, not silently dropped
        self.site.has_permission.side_effect = None
        self.site.has_permission.return_value = True
        with patch.object(inv, "_scope", return_value=("C", [], "CNY", whs)), \
                patch.object(inv, "_snapshot", return_value=(summary, events)):
            full = inv.get_stock_lock_details("A", "W", "C")
        self.assertFalse(full["has_restricted_docs"])
        self.assertEqual(len(full["reservations"]), 2)
        wo_row = next(r for r in full["reservations"] if r["voucher_type"] == "Work Order")
        self.assertFalse(wo_row["can_cancel"])
        self.assertEqual((wo_row["voucher_no"], wo_row["remaining_locked_qty"], wo_row["sales_order"]),
                         ("WO-SECRET", Decimal("4"), None))
        self.assertEqual(sum(r["remaining_locked_qty"] for r in full["reservations"]), summary["reserved_stock_qty"])

        # 2. Restricted permissions: deny WO-SECRET, DN-SECRET, PR-SECRET, SO-A, PO-SECRET
        denied_docs = {
            ("Work Order", "WO-SECRET"),
            ("Delivery Note", "DN-SECRET"),
            ("Purchase Receipt", "PR-SECRET"),
            ("Sales Order", "SO-A"),
            ("Purchase Order", "PO-SECRET"),
        }
        self.site.has_permission.side_effect = lambda dt, perm="read", doc=None: (dt, doc) not in denied_docs
        with patch.object(inv, "_scope", return_value=("C", [], "CNY", whs)), \
                patch.object(inv, "_snapshot", return_value=(summary, events)):
            restricted = inv.get_stock_lock_details("A", "W", "C")

        self.assertTrue(restricted["has_restricted_docs"])
        # Exact 100% identity across all 5 drill-down groups despite restricted docs
        self.assertEqual(sum(r["remaining_locked_qty"] for r in restricted["reservations"]),
                         summary["reserved_stock_qty"])
        self.assertEqual(sum(d["doc_qty"] for d in restricted["unsettled_out_docs"]),
                         summary["unsettled_out_qty"])
        self.assertEqual(sum(d["lock_covered_qty"] for d in restricted["unsettled_out_docs"]),
                         summary["unsettled_out_breakdown"]["covered_draft_out_qty"])
        self.assertEqual(sum(d["net_uncovered_qty"] for d in restricted["unsettled_out_docs"]),
                         summary["unsettled_out_breakdown"]["uncovered_draft_out_qty"])
        self.assertEqual(sum(d["qty"] for d in restricted["unsettled_in_docs"]),
                         summary["unsettled_in_qty"])
        self.assertEqual(sum(d["qty"] for d in restricted["pending_so_docs"]),
                         summary["pending_so_qty"])
        self.assertEqual(sum(d["qty"] for d in restricted["pending_po_docs"]),
                         summary["pending_po_qty"])

        # Restricted rows are anonymized and leak ZERO secret docnames/parties
        serialized = str(restricted)
        for secret in ("WO-SECRET", "DN-SECRET", "PR-SECRET", "SO-A", "PO-SECRET", "私密客户A", "私密客户B", "私密供应商"):
            self.assertNotIn(secret, serialized)
        self.assertTrue(any(r["is_restricted"] and r["docname"] == "（权限受限）" and not r["can_cancel"]
                            for r in restricted["reservations"]))
        for group_key in ("unsettled_out_docs", "unsettled_in_docs", "pending_so_docs", "pending_po_docs"):
            self.assertTrue(any(r["is_restricted"] and r["doctype"] == "" and r["party"] == "—"
                                for r in restricted[group_key]), group_key)

    def test_competing_issue_and_delivery(self):
        events = inv._empty()
        events.update(reservations=[reservation(7)], draft_out=[dict(stock_qty=2)])
        summary = inv.compute_stock_control_metrics(10, **events)
        with patch.object(inv, "_snapshot", return_value=(summary, events)) as snapshot:
            for dt in ("Delivery Note", "Stock Entry"):
                doc = SimpleNamespace(doctype=dt, name="X", company="C", get=lambda key: None,
                                      items=[Record(item_code="A", warehouse="W", s_warehouse="W", qty=1)] * 2)
                with self.assertRaisesRegex(ValueError, "SO-A.*锁仓 7.*待出库 2.*可用 1"):
                    inv.validate_outbound_stock_lock(doc, "before_submit")
                self.assertEqual(snapshot.call_args.kwargs["exclude"], (dt, "X"))
            doc.doctype = "Delivery Note"
            doc.items = [Record(**LINE, item_code="A", warehouse="W", qty=7)]
            inv.validate_outbound_stock_lock(doc)
            events["draft_out"].append(dict(**LINE, stock_qty=7))
            with self.assertRaises(ValueError):
                inv.validate_outbound_stock_lock(doc)
            with self.assertRaises(ValueError):
                inv.validate_reservation(Record(voucher_type="Sales Order", warehouse="W", item_code="A", reserved_qty=2))

    def test_manual_reserve_bounded_and_native_cancel_scoped(self):
        doc = SimpleNamespace(name="SO-B", docstatus=1, status="To Deliver", company="C")
        native = MagicMock()
        lines = [dict(so_detail="L", reserve_stock=1, unreserved_qty=5, warehouse="W", item_code="A",
                      free_available_qty=3)]
        module = "erpnext.stock.doctype.stock_reservation_entry.stock_reservation_entry"
        with patch.dict(sys.modules, {module: native}), patch.object(inv, "_order_lines", return_value=lines):
            self.site.get_single_value.return_value = 1
            inv._reserve(doc, None)
            details = native.create_stock_reservation_entries_for_so_items.call_args.kwargs["items_details"]
            self.assertEqual(details[0]["qty_to_reserve"], 3)
            lines[0]["free_available_qty"] = 10
            inv._reserve(doc, [dict(sales_order_item="L", qty=5)])
            details = native.create_stock_reservation_entries_for_so_items.call_args.kwargs["items_details"]
            self.assertEqual(details[0]["qty_to_reserve"], 5)
            for role in ("业务员", "财务与采购负责人"):
                self.site.get_roles.return_value = [role, "System Manager"]
                self.site.get_doc.return_value = doc
                for action in ("reserve", "cancel"):
                    with self.assertRaises(Forbidden):
                        inv.manage_sales_order_reservation("SO-B", action)
            self.site.get_roles.return_value = ["仓库负责人"]
            sre = MagicMock()
            self.site.get_doc.side_effect = [doc, sre]
            with patch.object(inv, "_records", return_value=[Record(name="SRE1", warehouse="W")]) as read:
                inv.manage_sales_order_reservation("SO-B", "cancel", sre_name="SRE1")
                self.assertEqual(read.call_args.args[2]["voucher_no"], "SO-B")
                sre.cancel.assert_called_once()

    def test_auto_reservation_cannot_consume_draft_or_change_synthetic_defaults(self):
        doc = SimpleNamespace(company=inv.SYNTHETIC[0], flags=Record(), is_new=lambda: True,
                              get=lambda key: 0, items=[Record(item_code="A", warehouse="W", reserve_stock=1,
                                                              stock_qty=9)])
        inv.auto_reserve_sales_order_hook(doc, "before_validate")
        doc.reserve_stock = 1
        inv.auto_reserve_sales_order_hook(doc, "before_save")
        self.assertEqual(doc.reserve_stock, 0)
        doc.get = lambda key: 1
        events = inv._empty()
        events["draft_out"].append(dict(stock_qty=2))
        with patch.object(inv, "_snapshot", return_value=(inv.compute_stock_control_metrics(10, **events), events)):
            with self.assertRaisesRegex(ValueError, "可用 8"):
                inv.auto_reserve_sales_order_hook(doc, "before_submit")

    def test_price_change_requires_permission_and_blank_clear_is_explicit(self):
        item = Record(name="A", stock_uom="件")
        current = {("A", "零售价"): Record(name="P", price_list_rate=12)}
        with patch.object(inv, "_price_lists", return_value={"零售价"}), patch.object(
                inv, "report_tiers", return_value=[dict(name="零售价")]), patch.object(
                inv, "_prices", return_value=current):
            self.site.has_permission.return_value = False
            inv._save_prices(item, {"零售价": "12"}, False, "CNY")
            inv._save_prices(item, {"零售价": ""}, False, "CNY")
            with self.assertRaises(Forbidden):
                inv._save_prices(item, {"零售价": 0}, False, "CNY")
            with self.assertRaises(Forbidden):
                inv._save_prices(item, {"零售价": ""}, True, "CNY")
            self.site.delete_doc.assert_not_called()
            self.site.has_permission.return_value = True
            inv._save_prices(item, {"零售价": ""}, True, "CNY")
            self.site.delete_doc.assert_called_once_with("Item Price", "P")

    def test_header_order_and_dynamic_prices(self):
        base = ROOT / "apps/erpnext_zh/erpnext_zh"
        self.site.get_app_path.return_value = str(base / "price_tiers.json")
        tiers = inv.report_tiers({"预设售价8", "预设售价6档"})
        path = base / "hardware_workbench/report/product_inventory/product_inventory.py"
        spec = importlib.util.spec_from_file_location("inventory_report", path)
        report = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"frappe": self.site, "frappe.desk.query_report": MagicMock(),
                                      "frappe.utils": MagicMock()}):
            spec.loader.exec_module(report)
        labels = [c["label"] for c in report.columns(tiers, "CNY")]
        self.assertEqual(labels, "仓库 IMPA码 商品名称 简名 英文名称 规格 型号 品牌 数量 单位 含税单价 金额 锁仓数量 已出库未核算 销售待发货 已入库未核算 采购在途 可用数量 零售价".split()
                         + [f"预设售价{i}" for i in (1, 2, 3, 4, 5, 6, 8)])
        self.assertEqual(len(report.columns(tiers[:6], "CNY")), 24)
        self.assertIn('"strings_to_formulas": False', path.read_text())
