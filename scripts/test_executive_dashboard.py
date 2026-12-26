"""Offline unit tests for V22-REQ-07 Executive Dashboard (15 KPIs + 4-role RBAC)."""

import datetime
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/hardware_erp"))

from hardware_erp import executive_dashboard as ed


class Forbidden(PermissionError):
    http_status_code = 403


class InvalidInput(ValueError):
    http_status_code = 422


def _mock_throw(message, exc=InvalidInput):
    raise exc(message)


class DashboardRBACTests(unittest.TestCase):
    def test_role_matrix_all_four_enterprise_roles_and_system_roles(self):
        full = {"enabled": True, "scope": "full", "sections": {"sales": True, "inventory": True, "finance": True}}
        inv_only = {
            "enabled": True,
            "scope": "inventory_only",
            "sections": {"sales": False, "inventory": True, "finance": False},
        }
        none = {"enabled": False, "scope": "none", "sections": {"sales": False, "inventory": False, "finance": False}}

        self.assertEqual(ed.resolve_dashboard_access(user="Administrator", roles=[]), full)
        self.assertEqual(ed.resolve_dashboard_access(user="admin@example.invalid", roles=["System Manager"]), full)
        self.assertEqual(ed.resolve_dashboard_access(user="director@example.invalid", roles=["企业主管"]), full)
        self.assertEqual(ed.resolve_dashboard_access(user="fin@example.invalid", roles=["财务与采购负责人"]), full)
        self.assertEqual(ed.resolve_dashboard_access(user="wh@example.invalid", roles=["仓库负责人"]), inv_only)
        self.assertEqual(ed.resolve_dashboard_access(user="sm@example.invalid", roles=["Stock Manager"]), inv_only)
        self.assertEqual(ed.resolve_dashboard_access(user="clerk@example.invalid", roles=["业务员"]), none)
        self.assertEqual(ed.resolve_dashboard_access(user="other@example.invalid", roles=[]), none)
        self.assertEqual(ed.resolve_dashboard_access(user="Guest", roles=["System Manager"]), none)

    def test_doctype_permission_revocation_narrows_access(self):
        site = MagicMock()
        site.session.user = "director@example.invalid"
        site.get_roles.return_value = ["企业主管"]
        # Revoke Sales Invoice & Payment Entry read; keep inventory doctypes only.
        allowed = {"Company", "Warehouse", "Item", "Bin"}
        site.has_permission.side_effect = lambda dt, perm: dt in allowed and perm == "read"
        with patch.object(ed, "frappe", site):
            res = ed.resolve_dashboard_access(check_permissions=True)
        self.assertEqual(
            res,
            {
                "enabled": True,
                "scope": "inventory_only",
                "sections": {"sales": False, "inventory": True, "finance": False},
            },
        )

        # Warehouse manager without Bin permission gets none.
        site.session.user = "wh@example.invalid"
        site.get_roles.return_value = ["仓库负责人"]
        site.has_permission.side_effect = lambda dt, perm: dt in {"Company", "Warehouse", "Item"}
        with patch.object(ed, "frappe", site):
            res_wh = ed.resolve_dashboard_access(check_permissions=True)
        self.assertEqual(res_wh["scope"], "none")
        self.assertFalse(res_wh["enabled"])


class SalesMetricsTests(unittest.TestCase):
    def test_01_today_sales_with_credit_note_and_orders(self):
        today_invs = [
            {
                "name": "SINV-001", "posting_date": "2026-12-26", "customer": "C-1", "customer_name": "客户甲",
                "owner": "u1@example.invalid", "currency": "CNY", "net_total": "1000.10",
                "base_net_total": "1000.10", "base_grand_total": "1130.11", "is_return": 0,
            },
            {
                "name": "SINV-002", "posting_date": "2026-12-26", "customer": "C-1", "customer_name": "客户甲",
                "owner": "u1@example.invalid", "currency": "CNY", "net_total": "-200.05",
                "base_net_total": "-200.05", "base_grand_total": "-226.06", "is_return": 1,
            },
        ]
        today_orders = [{"name": "SO-001", "base_net_total": "5000.00"}]
        metric, drill = ed.compute_today_sales(
            today_invs, today_orders, currency="CNY", today="2026-12-26",
            user_names={"u1@example.invalid": "张业务"},
        )
        self.assertEqual(metric["value"], 800.05)
        self.assertEqual(metric["count"], 2)
        self.assertEqual(metric["return_count"], 1)
        self.assertEqual(metric["today_order_amount"], 5000.0)
        self.assertEqual(metric["today_order_count"], 1)
        self.assertAlmostEqual(sum(r["base_net_total"] for r in drill["rows"]), metric["value"], places=2)
        self.assertEqual(drill["rows"][0]["route_target"]["doctype"], "Sales Invoice")

    def test_02_month_sales_and_party_filter(self):
        invs = [
            {"name": "SINV-1", "posting_date": "2026-12-02", "customer": "C-A", "customer_name": "客户A",
             "owner": "u1", "currency": "CNY", "net_total": "1200.55", "base_net_total": "1200.55",
             "base_grand_total": "1356.62", "is_return": 0},
            {"name": "SINV-2", "posting_date": "2026-12-10", "customer": "C-B", "customer_name": "客户B",
             "owner": "u2", "currency": "USD", "net_total": "100.00", "base_net_total": "720.00",
             "base_grand_total": "720.00", "is_return": 0},
            {"name": "SINV-3", "posting_date": "2026-12-15", "customer": "C-A", "customer_name": "客户A",
             "owner": "u1", "currency": "CNY", "net_total": "-100.55", "base_net_total": "-100.55",
             "base_grand_total": "-113.62", "is_return": 1},
        ]
        metric, drill = ed.compute_month_sales(invs, currency="CNY", month="2026-12")
        self.assertEqual(metric["value"], 1820.0)
        self.assertEqual(len(metric["currency_breakdown"]), 2)
        self.assertAlmostEqual(sum(r["base_net_total"] for r in drill["rows"]), metric["value"], places=2)

        _, filtered_drill = ed.compute_month_sales(invs, currency="CNY", month="2026-12", filter_party="C-A")
        self.assertEqual(len(filtered_drill["rows"]), 2)
        self.assertAlmostEqual(sum(r["base_net_total"] for r in filtered_drill["rows"]), 1100.0, places=2)

    def test_03_actual_gross_profit_complete_cost_fallbacks_and_honesty_redline(self):
        invs = [
            {"name": "SINV-10", "posting_date": "2026-12-10", "customer": "C-1", "customer_name": "客户1"},
            {"name": "SINV-11", "posting_date": "2026-12-12", "customer": "C-1", "customer_name": "客户1"},
        ]
        items = [
            # Line 1: direct incoming_rate on SINV Item
            {"parent": "SINV-10", "item_code": "SKU-1", "item_name": "扳手", "stock_qty": 10,
             "base_net_amount": "1000.00", "incoming_rate": "60.00"},
            # Line 2: incoming_rate=0 -> fallback to DN Item incoming_rate
            {"parent": "SINV-10", "item_code": "SKU-2", "item_name": "螺丝", "stock_qty": 5,
             "base_net_amount": "500.00", "incoming_rate": 0, "delivery_note": "DN-1", "dn_detail": "DNI-1"},
            # Line 3: incoming_rate=0 -> fallback to SLE valuation_rate, plus return reversal (qty=-2)
            {"parent": "SINV-11", "item_code": "SKU-1", "item_name": "扳手", "stock_qty": -2,
             "base_net_amount": "-200.00", "incoming_rate": 0},
        ]
        metric, drill = ed.compute_actual_gross_profit(
            invs, items,
            dn_item_rates={"DNI-1": 40},
            sle_rates={("Sales Invoice", "SINV-11", "SKU-1"): 60},
            currency="CNY", month="2026-12",
        )
        # Revenue = 1000 + 500 - 200 = 1300; Cost = 600 + 200 - 120 = 680; Profit = 620; Margin = 47.7%
        self.assertEqual(metric["status"], "ok")
        self.assertEqual(metric["missing_cost_lines"], 0)
        self.assertEqual(metric["value"], 620.0)
        self.assertEqual(metric["margin_pct"], 47.7)
        self.assertAlmostEqual(sum(r["gross_profit"] for r in drill["rows"]), metric["value"], places=2)

        # Missing cost line -> MUST report pending_verification, NEVER inflate gross profit by 0 cost!
        items_missing = items + [
            {"parent": "SINV-10", "item_code": "SKU-3", "item_name": "无成本品", "stock_qty": 4,
             "base_net_amount": "400.00", "incoming_rate": 0},
        ]
        m_miss, d_miss = ed.compute_actual_gross_profit(
            invs, items_missing, dn_item_rates={"DNI-1": 40},
            sle_rates={("Sales Invoice", "SINV-11", "SKU-1"): 60},
            currency="CNY", month="2026-12",
        )
        self.assertEqual(m_miss["status"], "pending_verification")
        self.assertIsNone(m_miss["value"])
        self.assertIsNone(m_miss["margin_pct"])
        self.assertEqual(m_miss["missing_cost_lines"], 1)
        self.assertIn("待核实", m_miss["display"])
        self.assertEqual(d_miss["rows"][0]["cost_status"], "pending_verification")

        # Empty month -> pending_verification
        m_empty, _ = ed.compute_actual_gross_profit([], [], currency="CNY", month="2026-12")
        self.assertEqual(m_empty["status"], "pending_verification")
        self.assertIsNone(m_empty["value"])
        self.assertIn("待核实", m_empty["display"])

    def test_04_customer_sales_ranking_top5_and_secondary_invoices(self):
        invs = [
            {"name": f"SINV-{i}", "posting_date": f"2026-12-0{i}", "customer": f"C-{i}",
             "customer_name": f"客户{i}", "base_net_total": str(i * 100), "base_grand_total": str(i * 113), "is_return": 0}
            for i in range(1, 8)
        ]
        metric, drill = ed.compute_customer_sales_ranking(invs, currency="CNY", month="2026-12", filter_party="C-7")
        self.assertEqual(metric["count"], 7)
        self.assertEqual(metric["total"], 2800.0)
        self.assertEqual(len(metric["items"]), 5)
        self.assertEqual(metric["items"][0]["party"], "C-7")
        self.assertEqual(metric["items"][0]["rank"], 1)
        self.assertEqual(len(drill["rows"]), 7)
        self.assertAlmostEqual(sum(r["amount"] for r in drill["rows"]), metric["total"], places=2)
        self.assertIsNotNone(drill["secondary_table"])
        self.assertEqual(len(drill["secondary_table"]["rows"]), 1)
        self.assertEqual(drill["secondary_table"]["rows"][0]["docname"], "SINV-7")

    def test_05_salesperson_performance_sales_team_and_owner_fallback(self):
        invs = [
            {"name": "SINV-A", "posting_date": "2026-12-05", "customer": "C-1", "customer_name": "客户1",
             "owner": "u1@example.invalid", "base_net_total": "1000.00", "is_return": 0},
            {"name": "SINV-B", "posting_date": "2026-12-08", "customer": "C-2", "customer_name": "客户2",
             "owner": "u2@example.invalid", "base_net_total": "500.00", "is_return": 0},
        ]
        orders = [
            {"name": "SO-B", "transaction_date": "2026-12-06", "customer": "C-2", "customer_name": "客户2",
             "owner": "u2@example.invalid", "base_net_total": "2000.00"},
        ]
        team = [
            {"parent": "SINV-A", "parenttype": "Sales Invoice", "sales_person": "销售一组-王", "allocated_percentage": 60, "allocated_amount": 600},
            {"parent": "SINV-A", "parenttype": "Sales Invoice", "sales_person": "销售二组-李", "allocated_percentage": 40, "allocated_amount": 400},
        ]
        metric, drill = ed.compute_salesperson_performance(
            invs, orders, sales_team_rows=team,
            user_names={"u2@example.invalid": "陈业务"},
            currency="CNY", month="2026-12", filter_party="u2@example.invalid",
        )
        self.assertEqual(metric["count"], 3)
        self.assertEqual(metric["total"], 1500.0)
        self.assertEqual(metric["total_order"], 2000.0)
        self.assertEqual([i["salesperson_name"] for i in metric["items"]], ["销售一组-王", "陈业务", "销售二组-李"])
        self.assertEqual(metric["items"][1]["order_amount"], 2000.0)
        self.assertAlmostEqual(sum(r["invoice_amount"] for r in drill["rows"]), metric["total"], places=2)
        self.assertEqual(len(drill["secondary_table"]["rows"]), 2)


class InventoryMetricsTests(unittest.TestCase):
    def test_06_inventory_total_value_tax_inclusive_and_unpriced(self):
        bins = [
            {"warehouse": "WH-MAIN", "item_code": "SKU-1", "actual_qty": 10, "valuation_rate": 100, "stock_value": 1000},
            {"warehouse": "WH-MAIN", "item_code": "SKU-2", "actual_qty": 5, "valuation_rate": 0, "stock_value": 0},
            {"warehouse": "WH-EC", "item_code": "SKU-3", "actual_qty": 2, "valuation_rate": 50, "stock_value": 100},
            {"warehouse": "WH-EC", "item_code": "SKU-ZERO", "actual_qty": 0, "valuation_rate": 50, "stock_value": 0},
        ]
        items = {
            "SKU-1": {"name": "SKU-1", "item_name": "扳手", "custom_tax_inclusive_rate": 113, "custom_tax_price_set": 1},
            "SKU-2": {"name": "SKU-2", "item_name": "无价件", "custom_tax_inclusive_rate": 0, "custom_tax_price_set": 0},
            "SKU-3": {"name": "SKU-3", "item_name": "垫片", "custom_tax_inclusive_rate": 0, "custom_tax_price_set": 0},
        }
        metric, drill = ed.compute_inventory_total_value(
            bins, items, {"WH-MAIN": "主仓库", "WH-EC": "电商仓库"}, currency="CNY"
        )
        # SKU-1: 10*113 = 1130; SKU-3: 2 * (50*1.13=56.50) = 113; SKU-2: unset
        self.assertEqual(metric["value"], 1243.0)
        self.assertEqual(metric["cost_value"], 1100.0)
        self.assertEqual(metric["sku_count"], 3)
        self.assertEqual(metric["unpriced_count"], 1)
        self.assertAlmostEqual(
            sum(r["tax_inclusive_amount"] for r in drill["rows"] if r["tax_inclusive_amount"] is not None),
            metric["value"],
            places=2,
        )
        self.assertIsNotNone(drill["secondary_table"])

    def test_07_shortage_items_two_stage_own_lock_and_safety_stock(self):
        # Case A: V22-REQ-02 core invariant — own locked order MUST NOT be misclassified as shortage!
        bins = [{"warehouse": "WH-1", "item_code": "SKU-A", "actual_qty": 10}]
        reservations = [
            {"warehouse": "WH-1", "item_code": "SKU-A", "voucher_type": "Sales Order",
             "voucher_no": "SO-A", "voucher_detail_no": "SOI-A", "reserved_qty": 8, "delivered_qty": 0,
             "status": "Partially Reserved", "docstatus": 1},
        ]
        so_lines_only_a = [
            {"sales_order": "SO-A", "so_detail": "SOI-A", "warehouse": "WH-1", "item_code": "SKU-A",
             "item_name": "阀门", "stock_qty": 8, "delivered_qty": 0, "conversion_factor": 1},
        ]
        # Covered draft DN for SO-A should NOT double-deduct free available
        draft_out_covered = [
            {"warehouse": "WH-1", "item_code": "SKU-A", "stock_qty": 8,
             "against_sales_order": "SO-A", "so_detail": "SOI-A"},
        ]
        m_zero, d_zero = ed.compute_shortage_items(
            bins, reservations, draft_out_covered, so_lines_only_a, warehouse_names={"WH-1": "主仓库"}
        )
        self.assertEqual(m_zero["value"], 0)
        self.assertEqual(m_zero["total_shortage_qty"], 0.0)
        self.assertEqual(d_zero["rows"], [])

        # Case B: Add unreserved SO-B (demand 5) competing for free pool (2) -> shortage = 3
        so_lines_ab = so_lines_only_a + [
            {"sales_order": "SO-B", "so_detail": "SOI-B", "warehouse": "WH-1", "item_code": "SKU-A",
             "item_name": "阀门", "stock_qty": 5, "delivered_qty": 0, "conversion_factor": 1},
        ]
        # Also add an uncovered draft out (1) on SKU-A -> free drops to 1 -> shortage = 4!
        draft_out_mixed = draft_out_covered + [
            {"warehouse": "WH-1", "item_code": "SKU-A", "stock_qty": 1},
        ]
        # Plus a safety stock alert on SKU-S (actual 3, reorder level 10 -> gap 7)
        bins2 = bins + [{"warehouse": "WH-1", "item_code": "SKU-S", "actual_qty": 3}]
        reorders = [{"parent": "SKU-S", "warehouse": "WH-1", "warehouse_reorder_level": 10}]
        m_short, d_short = ed.compute_shortage_items(
            bins2, reservations, draft_out_mixed, so_lines_ab,
            open_po_lines=[{"warehouse": "WH-1", "item_code": "SKU-A", "stock_qty": 20, "received_qty": 5, "conversion_factor": 1}],
            item_reorders=reorders,
            items_by_code={"SKU-A": {"item_name": "阀门"}, "SKU-S": {"item_name": "安全阀"}},
            warehouse_names={"WH-1": "主仓库"},
        )
        # Real order shortage (4) and safety stock gap (7) are strictly separated!
        self.assertEqual(m_short["value"], 1)
        self.assertEqual(m_short["order_shortage_count"], 1)
        self.assertEqual(m_short["order_shortage_qty"], 4.0)
        self.assertEqual(m_short["total_shortage_qty"], 4.0)
        self.assertEqual(m_short["below_reorder_count"], 1)
        self.assertEqual(m_short["reorder_gap_qty"], 7.0)
        self.assertEqual(m_short["status"], "warn")
        self.assertEqual(len(d_short["rows"]), 1)
        self.assertEqual(d_short["rows"][0]["shortage_qty"], 4.0)
        self.assertEqual(d_short["rows"][0]["own_locked_qty"], 8.0)
        self.assertEqual(d_short["rows"][0]["free_available_qty"], 1.0)
        self.assertEqual(d_short["rows"][0]["pending_po_qty"], 15.0)
        self.assertEqual(d_short["rows"][0]["item_route_target"]["type"], "inventory")
        self.assertIsNotNone(d_short["secondary_table"])
        self.assertEqual(len(d_short["secondary_table"]["rows"]), 2)
        self.assertAlmostEqual(sum(r["shortage_qty"] for r in d_short["rows"]), m_short["order_shortage_qty"], places=2)

        _, d_safety = ed.compute_shortage_items(
            bins2, reservations, draft_out_mixed, so_lines_ab,
            item_reorders=reorders,
            items_by_code={"SKU-A": {"item_name": "阀门"}, "SKU-S": {"item_name": "安全阀"}},
            warehouse_names={"WH-1": "主仓库"},
            subtab="safety_stock",
        )
        self.assertEqual(len(d_safety["rows"]), 1)
        self.assertEqual(d_safety["rows"][0]["item_code"], "SKU-S")
        self.assertEqual(d_safety["rows"][0]["reorder_gap_qty"], 7.0)

    def test_08_slow_moving_items_excludes_young_stock_and_recent_sales(self):
        today = datetime.date(2026, 12, 26)
        bins = [
            {"warehouse": "WH-1", "item_code": "OLD-IDLE", "actual_qty": 10, "valuation_rate": 50, "stock_value": 500},
            {"warehouse": "WH-1", "item_code": "OLD-ACTIVE", "actual_qty": 10, "valuation_rate": 50, "stock_value": 500},
            {"warehouse": "WH-1", "item_code": "YOUNG-NEW", "actual_qty": 20, "valuation_rate": 100, "stock_value": 2000},
        ]
        sle_activity = {
            ("WH-1", "OLD-IDLE"): {"first_in_date": datetime.date(2026, 6, 1), "last_sales_out_date": datetime.date(2026, 8, 1)},
            ("WH-1", "OLD-ACTIVE"): {"first_in_date": datetime.date(2026, 6, 1), "last_sales_out_date": datetime.date(2026, 12, 10)},
            ("WH-1", "YOUNG-NEW"): {"first_in_date": datetime.date(2026, 12, 1), "last_sales_out_date": None},
        }
        items = {
            "OLD-IDLE": {"name": "OLD-IDLE", "item_name": "呆滞老件", "custom_tax_inclusive_rate": 100, "custom_tax_price_set": 1},
            "OLD-ACTIVE": {"name": "OLD-ACTIVE", "item_name": "畅销老件", "custom_tax_inclusive_rate": 100, "custom_tax_price_set": 1},
            "YOUNG-NEW": {"name": "YOUNG-NEW", "item_name": "新期初件", "custom_tax_inclusive_rate": 113, "custom_tax_price_set": 1},
        }
        metric, drill = ed.compute_slow_moving_items(
            bins, sle_activity, items, {"WH-1": "主仓库"}, today=today, slow_days=90, currency="CNY"
        )
        self.assertEqual(metric["value"], 1)
        self.assertEqual(metric["tied_value"], 1000.0)
        self.assertEqual(metric["young_stock_count"], 1)
        self.assertEqual([r["item_code"] for r in drill["rows"]], ["OLD-IDLE"])
        self.assertAlmostEqual(sum(r["tied_value"] for r in drill["rows"]), metric["tied_value"], places=2)

        _, young_drill = ed.compute_slow_moving_items(
            bins, sle_activity, items, {"WH-1": "主仓库"}, today=today, slow_days=90, currency="CNY", subtab="young_stock"
        )
        self.assertEqual([r["item_code"] for r in young_drill["rows"]], ["YOUNG-NEW"])

    def test_09_inventory_turnover_days_and_zero_cogs_honesty_redline(self):
        bins = [{"warehouse": "WH-1", "item_code": "SKU-1", "actual_qty": 140, "stock_value": 14000}]
        # Closing = 14000, net change = +4000 -> Opening = 10000 -> Avg = 12000; COGS = 18000 / 90d = 200/d -> 60.0 days
        window_sles = [
            {"voucher_type": "Purchase Receipt", "voucher_no": "PR-1", "posting_date": "2026-11-01",
             "warehouse": "WH-1", "item_code": "SKU-1", "actual_qty": 220, "stock_value_difference": 22000, "is_sales_cogs": False},
            {"voucher_type": "Delivery Note", "voucher_no": "DN-1", "posting_date": "2026-12-01",
             "warehouse": "WH-1", "item_code": "SKU-1", "actual_qty": -180, "stock_value_difference": -18000, "is_sales_cogs": True},
        ]
        metric, drill = ed.compute_inventory_turnover_days(
            bins, window_sles, slow_days=90, items_by_code={"SKU-1": {"item_name": "扳手"}},
            warehouse_names={"WH-1": "主仓库"}, currency="CNY",
        )
        self.assertEqual(metric["status"], "ok")
        self.assertEqual(metric["value"], 60.0)
        self.assertEqual(metric["display"], "60.0 天")
        self.assertEqual(metric["average_inventory_value"], 12000.0)
        self.assertEqual(metric["period_cogs"], 18000.0)
        self.assertAlmostEqual(sum(r["cogs_amount"] for r in drill["rows"]), metric["period_cogs"], places=2)

        # Zero COGS -> MUST NOT report 0 days!
        m_zero, _ = ed.compute_inventory_turnover_days(bins, [], slow_days=90, currency="CNY")
        self.assertIsNone(m_zero["value"])
        self.assertEqual(m_zero["status"], "pending_verification")
        self.assertEqual(m_zero["display"], "暂无动销（待核实）")

    def test_10_pending_delivery_orders_locks_and_overdue(self):
        orders = [
            {"name": "SO-1", "docstatus": 1, "status": "To Deliver and Bill", "per_delivered": 0,
             "customer": "C-1", "customer_name": "客户1", "transaction_date": "2026-12-01",
             "delivery_date": "2026-12-20", "base_net_total": 1000},
            {"name": "SO-2", "docstatus": 1, "status": "To Deliver", "per_delivered": 50,
             "customer": "C-2", "customer_name": "客户2", "transaction_date": "2026-12-22",
             "delivery_date": "2026-12-30", "base_net_total": 2000},
            {"name": "SO-CLOSED", "docstatus": 1, "status": "Closed", "per_delivered": 0, "base_net_total": 999},
        ]
        so_lines = [
            {"sales_order": "SO-1", "so_detail": "L-1", "warehouse": "WH-1", "item_code": "SKU-1",
             "stock_qty": 10, "delivered_qty": 0, "conversion_factor": 1, "base_net_amount": 1000},
            {"sales_order": "SO-2", "so_detail": "L-2", "warehouse": "WH-1", "item_code": "SKU-2",
             "stock_qty": 20, "delivered_qty": 10, "conversion_factor": 1, "base_net_amount": 2000},
        ]
        reservations = [
            {"voucher_type": "Sales Order", "voucher_no": "SO-1", "voucher_detail_no": "L-1",
             "reserved_qty": 10, "delivered_qty": 0, "status": "Reserved", "docstatus": 1},
        ]
        metric, drill = ed.compute_pending_delivery_orders(
            orders, so_lines, reservations, [{"against_sales_order": "SO-2"}],
            today=datetime.date(2026, 12, 26), currency="CNY",
        )
        self.assertEqual(metric["value"], 2)
        self.assertEqual(metric["pending_amount"], 2000.0)  # 1000 + (2000 * 10/20)
        self.assertEqual(metric["fully_locked_count"], 1)
        self.assertEqual(metric["overdue_count"], 1)
        self.assertAlmostEqual(sum(r["pending_amount"] for r in drill["rows"]), metric["pending_amount"], places=2)


class FinanceMetricsTests(unittest.TestCase):
    def test_11_accounts_receivable_multicurrency_and_credit_note(self):
        invs = [
            {"name": "SINV-1", "customer": "C-1", "customer_name": "客户1", "posting_date": "2026-12-01",
             "due_date": "2026-12-31", "currency": "CNY", "conversion_rate": 1,
             "base_grand_total": 1000, "outstanding_amount": 600, "is_return": 0},
            {"name": "SINV-RET", "customer": "C-1", "customer_name": "客户1", "posting_date": "2026-12-05",
             "due_date": "2026-12-05", "currency": "CNY", "conversion_rate": 1,
             "base_grand_total": -100, "outstanding_amount": -100, "is_return": 1},
            {"name": "SINV-USD", "customer": "C-2", "customer_name": "海外客户", "posting_date": "2026-12-10",
             "due_date": "2026-12-31", "currency": "USD", "party_account_currency": "USD", "conversion_rate": 7.2,
             "base_grand_total": 720, "outstanding_amount": 100, "is_return": 0},
        ]
        metric, drill = ed.compute_accounts_receivable(invs, currency="CNY")
        self.assertEqual(metric["value"], 1220.0)  # 600 - 100 + 720
        self.assertEqual(metric["currency"], "CNY")
        self.assertEqual(metric["count"], 3)
        self.assertEqual(metric["customer_count"], 2)
        self.assertAlmostEqual(sum(r["base_outstanding"] for r in drill["rows"]), metric["value"], places=2)
        self.assertTrue(all(r["currency"] == "CNY" for r in drill["rows"]))

    def test_12_accounts_payable_netting(self):
        invs = [
            {"name": "PINV-1", "supplier": "S-1", "supplier_name": "供应商甲", "posting_date": "2026-12-01",
             "due_date": "2026-12-30", "currency": "CNY", "conversion_rate": 1,
             "base_grand_total": 3000, "outstanding_amount": 2500, "is_return": 0},
            {"name": "PINV-RET", "supplier": "S-1", "supplier_name": "供应商甲", "posting_date": "2026-12-02",
             "due_date": "2026-12-02", "currency": "CNY", "conversion_rate": 1,
             "base_grand_total": -500, "outstanding_amount": -500, "is_return": 1},
        ]
        metric, drill = ed.compute_accounts_payable(invs, currency="CNY")
        self.assertEqual(metric["value"], 2000.0)
        self.assertEqual(metric["count"], 2)
        self.assertEqual(metric["supplier_count"], 1)
        self.assertAlmostEqual(sum(r["base_outstanding"] for r in drill["rows"]), metric["value"], places=2)

    def test_13_overdue_receivables_all_aging_buckets_and_payable_subtab(self):
        today = datetime.date(2026, 12, 26)
        ar = [
            {"name": "SINV-10D", "customer": "C-1", "customer_name": "客户1", "due_date": "2026-12-16",
             "outstanding_amount": 100, "conversion_rate": 1},
            {"name": "SINV-45D", "customer": "C-1", "customer_name": "客户1", "due_date": "2026-11-11",
             "outstanding_amount": 200, "conversion_rate": 1},
            {"name": "SINV-75D", "customer": "C-2", "customer_name": "客户2", "due_date": "2026-10-12",
             "outstanding_amount": 300, "conversion_rate": 1},
            {"name": "SINV-120D", "customer": "C-3", "customer_name": "客户3", "due_date": "2026-08-28",
             "outstanding_amount": 400, "conversion_rate": 1},
            # Not overdue & credit note excluded
            {"name": "SINV-FUTURE", "customer": "C-4", "customer_name": "客户4", "due_date": "2027-01-10",
             "outstanding_amount": 999, "conversion_rate": 1},
            {"name": "SINV-NEG", "customer": "C-4", "customer_name": "客户4", "due_date": "2026-10-01",
             "outstanding_amount": -50, "conversion_rate": 1},
        ]
        ap = [
            {"name": "PINV-OD", "supplier": "S-1", "supplier_name": "供应商1", "due_date": "2026-12-01",
             "outstanding_amount": 550, "conversion_rate": 1},
        ]
        metric, drill = ed.compute_overdue_receivables(ar, ap, today=today, currency="CNY")
        self.assertEqual(metric["value"], 1000.0)
        self.assertEqual(metric["count"], 4)
        self.assertEqual(metric["customer_count"], 3)
        self.assertEqual(metric["aging"], {"d1_30": 100.0, "d31_60": 200.0, "d61_90": 300.0, "d90_plus": 400.0})
        self.assertAlmostEqual(sum(r["base_outstanding"] for r in drill["rows"]), metric["value"], places=2)
        self.assertEqual(drill["rows"][0]["docname"], "SINV-120D")

        _, ap_drill = ed.compute_overdue_receivables(ar, ap, today=today, currency="CNY", subtab="payable")
        self.assertEqual(ap_drill["active_subtab"], "payable")
        self.assertEqual([r["docname"] for r in ap_drill["rows"]], ["PINV-OD"])

    def test_14_today_payments_receive_pay_net_and_subtabs(self):
        payments = [
            {"name": "PE-1", "posting_date": "2026-12-26", "payment_type": "Receive",
             "party": "C-1", "party_name": "客户1", "mode_of_payment": "银行转账", "base_received_amount": 1500},
            {"name": "PE-2", "posting_date": "2026-12-26", "payment_type": "Pay",
             "party": "S-1", "party_name": "供应商1", "mode_of_payment": "银行转账", "base_paid_amount": 600},
        ]
        refs = [{"parent": "PE-1", "reference_name": "SINV-1"}]
        metric, drill = ed.compute_today_payments(payments, payment_refs=refs, today="2026-12-26", currency="CNY")
        self.assertEqual(metric["received"], 1500.0)
        self.assertEqual(metric["paid"], 600.0)
        self.assertEqual(metric["net"], 900.0)
        self.assertEqual(metric["count"], 2)
        self.assertAlmostEqual(sum(r["signed_amount"] for r in drill["rows"]), metric["net"], places=2)
        _, rec_drill = ed.compute_today_payments(payments, payment_refs=refs, today="2026-12-26", subtab="receive")
        self.assertEqual([r["docname"] for r in rec_drill["rows"]], ["PE-1"])

    def test_15_month_collection_rate_and_zero_invoice_honesty_redline(self):
        payments = [
            {"name": "PE-10", "posting_date": "2026-12-15", "payment_type": "Receive",
             "party": "C-1", "party_name": "客户1", "base_received_amount": 12000},
            {"name": "PE-11", "posting_date": "2026-12-16", "payment_type": "Pay",
             "party": "S-1", "party_name": "供应商1", "base_paid_amount": 5000},
        ]
        invoices = [
            {"name": "SINV-10", "posting_date": "2026-12-05", "customer": "C-1", "customer_name": "客户1",
             "base_grand_total": 10000, "base_net_total": 8849.56, "outstanding_amount": 4000, "conversion_rate": 1},
        ]
        refs = [
            {"parent": "PE-10", "reference_doctype": "Sales Invoice", "reference_name": "SINV-10", "allocated_amount": 6000},
        ]
        metric, drill = ed.compute_month_collection_rate(
            payments, invoices, payment_refs=refs, month="2026-12", currency="CNY"
        )
        self.assertEqual(metric["value"], 120.0)
        self.assertEqual(metric["same_month_rate"], 60.0)
        self.assertEqual(metric["display"], "120.0%")
        self.assertEqual(len(drill["rows"]), 1)
        self.assertEqual(len(drill["secondary_table"]["rows"]), 1)

        # Without payment_refs -> MUST return same_month_rate=None (never fake via invoiced - outstanding)
        m_no_refs, _ = ed.compute_month_collection_rate(payments, invoices, month="2026-12", currency="CNY")
        self.assertEqual(m_no_refs["value"], 120.0)
        self.assertIsNone(m_no_refs["same_month_rate"])

        # Zero invoiced -> MUST NOT divide by zero or fake 0%/100%
        m_zero, _ = ed.compute_month_collection_rate(payments, [], payment_refs=refs, month="2026-12", currency="CNY")
        self.assertIsNone(m_zero["value"])
        self.assertIsNone(m_zero["same_month_rate"])
        self.assertEqual(m_zero["status"], "pending_verification")
        self.assertEqual(m_zero["display"], "暂无开票（待核实）")


class EndpointOrchestrationAndSecurityTests(unittest.TestCase):
    def setUp(self):
        self.site = MagicMock()
        self.site.throw = _mock_throw
        self.site.PermissionError = Forbidden
        self.site.ValidationError = InvalidInput
        self.site.session.user = "director@example.invalid"
        self.site.local.response = {}
        self.site.db.get_value.return_value = "System User"
        self.site.db.get_single_value.return_value = "Phase Zero Hardware Trading Demo"
        self.site.defaults.get_user_default.return_value = None
        self.site.has_permission.return_value = True
        self.site.get_roles.return_value = ["企业主管"]
        self.site.get_list.side_effect = lambda dt, **kw: (
            [
                {"name": "Phase Zero Hardware Trading Demo", "company_name": "Demo", "default_currency": "CNY"},
                {"name": "真实五金公司", "company_name": "真实五金公司", "default_currency": "CNY"},
            ]
            if dt == "Company"
            else []
        )
        self.patch_frappe = patch.object(ed, "frappe", self.site)
        self.patch_frappe.start()
        self.addCleanup(self.patch_frappe.stop)
        self.patch_now = patch.object(ed, "_now_and_today", return_value=(datetime.date(2026, 12, 26), "2026-12-26 10:00:00"))
        self.patch_now.start()
        self.addCleanup(self.patch_now.stop)

    def _sample_sales(self):
        return {
            "month_invoices": [
                {"name": "SINV-1", "posting_date": "2026-12-26", "customer": "C-1", "customer_name": "客户1",
                 "owner": "u1", "currency": "CNY", "net_total": 1000, "base_net_total": 1000,
                 "base_grand_total": 1130, "outstanding_amount": 1130, "conversion_rate": 1, "is_return": 0}
            ],
            "today_invoices": [
                {"name": "SINV-1", "posting_date": "2026-12-26", "customer": "C-1", "customer_name": "客户1",
                 "owner": "u1", "currency": "CNY", "net_total": 1000, "base_net_total": 1000,
                 "base_grand_total": 1130, "outstanding_amount": 1130, "conversion_rate": 1, "is_return": 0}
            ],
            "month_orders": [{"name": "SO-1", "transaction_date": "2026-12-26", "customer": "C-1", "customer_name": "客户1", "owner": "u1", "base_net_total": 2000}],
            "today_orders": [{"name": "SO-1", "transaction_date": "2026-12-26", "customer": "C-1", "customer_name": "客户1", "owner": "u1", "base_net_total": 2000}],
            "invoice_items": [{"parent": "SINV-1", "item_code": "SKU-1", "item_name": "扳手", "stock_qty": 10, "base_net_amount": 1000, "incoming_rate": 70}],
            "dn_item_rates": {},
            "sle_rates": {},
            "sales_team_rows": [],
            "user_names": {"u1": "李业务"},
        }

    def _sample_inventory(self):
        return {
            "warehouse_names": {"WH-1": "主仓库"},
            "bins": [{"warehouse": "WH-1", "item_code": "SKU-1", "actual_qty": 50, "valuation_rate": 70, "stock_value": 3500}],
            "items_by_code": {"SKU-1": {"name": "SKU-1", "item_name": "扳手", "custom_tax_inclusive_rate": 100, "custom_tax_price_set": 1}},
            "reservations": [],
            "draft_out": [],
            "open_orders": [
                {"name": "SO-1", "docstatus": 1, "status": "To Deliver", "per_delivered": 0,
                 "customer": "C-1", "customer_name": "客户1", "delivery_date": "2026-12-20", "base_net_total": 6000}
            ],
            "open_so_lines": [
                {"sales_order": "SO-1", "so_detail": "SOI-1", "warehouse": "WH-1", "item_code": "SKU-1",
                 "item_name": "扳手", "stock_qty": 60, "delivered_qty": 0, "conversion_factor": 1, "base_net_amount": 6000}
            ],
            "open_po_lines": [],
            "item_reorders": [],
            "sle_activity": {("WH-1", "SKU-1"): {"first_in_date": datetime.date(2026, 6, 1), "last_sales_out_date": None}},
            "window_sles": [
                {"voucher_type": "Delivery Note", "voucher_no": "DN-1", "posting_date": "2026-12-10",
                 "warehouse": "WH-1", "item_code": "SKU-1", "actual_qty": -10, "stock_value_difference": -700, "is_sales_cogs": True}
            ],
        }

    def _sample_finance(self):
        return {
            "open_sales_invoices": [
                {"name": "SINV-1", "customer": "C-1", "customer_name": "客户1", "posting_date": "2026-12-01",
                 "due_date": "2026-12-10", "currency": "CNY", "conversion_rate": 1,
                 "base_grand_total": 1130, "outstanding_amount": 1130, "is_return": 0}
            ],
            "open_purchase_invoices": [
                {"name": "PINV-1", "supplier": "SUP-1", "supplier_name": "供应商1", "posting_date": "2026-12-01",
                 "due_date": "2026-12-15", "currency": "CNY", "conversion_rate": 1,
                 "base_grand_total": 500, "outstanding_amount": 500, "is_return": 0}
            ],
            "month_payments": [
                {"name": "PE-1", "posting_date": "2026-12-26", "payment_type": "Receive",
                 "party": "C-1", "party_name": "客户1", "base_received_amount": 565}
            ],
            "today_payments": [
                {"name": "PE-1", "posting_date": "2026-12-26", "payment_type": "Receive",
                 "party": "C-1", "party_name": "客户1", "base_received_amount": 565}
            ],
            "payment_refs": [{"parent": "PE-1", "reference_name": "SINV-1"}],
            "month_invoices": [
                {"name": "SINV-1", "posting_date": "2026-12-26", "customer": "C-1", "customer_name": "客户1",
                 "base_grand_total": 1130, "base_net_total": 1000, "outstanding_amount": 1130, "conversion_rate": 1, "is_return": 0}
            ],
        }

    def test_director_gets_all_15_metrics_and_default_company_skips_synthetic(self):
        with patch.object(ed, "_load_sales_data", return_value=self._sample_sales()), \
                patch.object(ed, "_load_inventory_data", return_value=self._sample_inventory()), \
                patch.object(ed, "_load_finance_data", return_value=self._sample_finance()):
            res = ed.get_executive_dashboard()
        # Skipped synthetic Global Default and picked real company
        self.assertEqual(res["company"], "真实五金公司")
        self.assertEqual(res["month"], "2026-12")
        self.assertEqual(res["slow_days"], 90)
        self.assertTrue(all(res["sections"][sec]["accessible"] for sec in ("sales", "inventory", "finance")))
        returned_keys = {
            k
            for sec in ("sales", "inventory", "finance")
            for k in res["sections"][sec]["metrics"]
        }
        self.assertEqual(returned_keys, set(ed.METRIC_SECTIONS))
        for sec in ("sales", "inventory", "finance"):
            for k, m in res["sections"][sec]["metrics"].items():
                self.assertIn(m["status"], ("ok", "warn", "pending_verification"), f"unexpected status on {k}")
                self.assertEqual(m["currency"], "CNY", f"missing company currency on {k}")
        # Must be cleanly JSON-serializable
        json.dumps(res, ensure_ascii=False)

    def test_warehouse_manager_only_queries_inventory_and_is_blocked_from_sales_finance_drilldown(self):
        self.site.get_roles.return_value = ["仓库负责人"]
        with patch.object(ed, "_load_sales_data") as m_sales, \
                patch.object(ed, "_load_inventory_data", return_value=self._sample_inventory()) as m_inv, \
                patch.object(ed, "_load_finance_data") as m_fin:
            res = ed.get_executive_dashboard()
        self.assertEqual(res["access"]["scope"], "inventory_only")
        self.assertEqual(res["sections"]["sales"], {"accessible": False, "metrics": {}})
        self.assertEqual(res["sections"]["finance"], {"accessible": False, "metrics": {}})
        self.assertTrue(res["sections"]["inventory"]["accessible"])
        self.assertEqual(len(res["sections"]["inventory"]["metrics"]), 5)
        m_sales.assert_not_called()
        m_fin.assert_not_called()
        m_inv.assert_called_once()

        for forbidden_key in ("today_sales", "actual_gross_profit", "accounts_receivable", "month_collection_rate"):
            with self.assertRaises(Forbidden) as ctx:
                ed.get_dashboard_drilldown(forbidden_key)
            self.assertEqual(ctx.exception.http_status_code, 403)

        with patch.object(ed, "_load_inventory_data", return_value=self._sample_inventory()):
            inv_drill = ed.get_dashboard_drilldown("inventory_total_value")
        self.assertEqual(inv_drill["metric_key"], "inventory_total_value")
        self.assertEqual(inv_drill["total_rows"], 1)

    def test_clerk_gets_no_sections_zero_queries_and_403_on_all_15_drilldowns(self):
        self.site.get_roles.return_value = ["业务员"]
        with patch.object(ed, "_load_sales_data") as m_sales, \
                patch.object(ed, "_load_inventory_data") as m_inv, \
                patch.object(ed, "_load_finance_data") as m_fin:
            res = ed.get_executive_dashboard()
        self.assertFalse(res["access"]["enabled"])
        for sec in ("sales", "inventory", "finance"):
            self.assertEqual(res["sections"][sec], {"accessible": False, "metrics": {}})
        m_sales.assert_not_called()
        m_inv.assert_not_called()
        m_fin.assert_not_called()

        for key in ed.METRIC_SECTIONS:
            with self.assertRaises(Forbidden) as ctx:
                ed.get_dashboard_drilldown(key)
            self.assertEqual(ctx.exception.http_status_code, 403)

    def test_month_sales_filters_before_paging_and_recalculates_summary(self):
        sales = self._sample_sales()
        first = sales["month_invoices"][0]
        sales["month_invoices"] = [
            dict(first, name="A", base_net_total=45, outstanding_amount=5),
            dict(first, name="B", base_net_total=55, outstanding_amount=55),
            dict(first, name="C", base_net_total=200, outstanding_amount=0),
            dict(first, name="D", base_net_total=-50, outstanding_amount=-50, is_return=1),
            dict(first, name="E", customer="OTHER", base_net_total=999),
        ]
        with patch.object(ed, "_load_sales_data", return_value=sales):
            for tab, count, net in (("all", 4, "250.00"), ("normal", 3, "300.00"),
                                    ("return", 1, "-¥50.00"), ("unpaid", 2, "100.00")):
                drill = ed.get_dashboard_drilldown("month_sales", subtab=tab, filter_party="C-1", page_size=1)
                self.assertEqual({t["key"] for t in drill["subtabs"]}, {"all", "normal", "return", "unpaid"})
                self.assertEqual((drill["active_subtab"], drill["total_rows"]), (tab, count))
                self.assertIn(net, drill["summary_cards"][0]["value"])
                self.assertEqual(len(drill["rows"]), 1)
            last = ed.get_dashboard_drilldown("month_sales", subtab="unpaid", filter_party="C-1", page=2, page_size=1)
            self.assertEqual(last["rows"][0]["docname"], "A")
            self.assertEqual(last["summary_cards"], drill["summary_cards"])
            with self.assertRaises(InvalidInput):
                ed.get_dashboard_drilldown("month_sales", subtab="unknown")

    def test_all_15_drilldowns_contract_and_pagination(self):
        with patch.object(ed, "_load_sales_data", return_value=self._sample_sales()), \
                patch.object(ed, "_load_inventory_data", return_value=self._sample_inventory()), \
                patch.object(ed, "_load_finance_data", return_value=self._sample_finance()):
            for key in ed.METRIC_SECTIONS:
                with self.subTest(metric_key=key):
                    res = ed.get_dashboard_drilldown(key, page=1, page_size=10)
                    self.assertEqual(res["metric_key"], key)
                    self.assertTrue(res["title"])
                    self.assertTrue(res["columns"])
                    self.assertIsInstance(res["summary_cards"], list)
                    self.assertGreaterEqual(res["total_rows"], len(res["rows"]))
                    for row in res["rows"]:
                        self.assertIn("doctype", row)
                        self.assertIn("docname", row)
                        self.assertIn("route_target", row)
                        self.assertIn(row["route_target"]["type"], ("form", "inventory"))
                    json.dumps(res, ensure_ascii=False)

    def test_invalid_parameters_and_auth_guards(self):
        with self.assertRaises(InvalidInput) as ctx:
            ed.get_dashboard_drilldown("nonexistent_metric")
        self.assertEqual(ctx.exception.http_status_code, 422)

        with self.assertRaises(InvalidInput) as ctx:
            ed.get_executive_dashboard(month="2026-13")
        self.assertEqual(ctx.exception.http_status_code, 422)

        with self.assertRaises(InvalidInput) as ctx:
            ed.get_executive_dashboard(slow_days=45)
        self.assertEqual(ctx.exception.http_status_code, 422)

        with self.assertRaises(Forbidden) as ctx:
            ed.get_executive_dashboard(company="未授权公司")
        self.assertEqual(ctx.exception.http_status_code, 403)

        self.site.session.user = "Guest"
        with self.assertRaises(Forbidden) as ctx:
            ed.get_executive_dashboard()
        self.assertEqual(ctx.exception.http_status_code, 403)

        self.site.session.user = "web@example.invalid"
        self.site.db.get_value.return_value = "Website User"
        with self.assertRaises(Forbidden) as ctx:
            ed.get_executive_dashboard()
        self.assertEqual(ctx.exception.http_status_code, 403)


class _FakeExpr:
    def __init__(self, data):
        self.data = data

    def __and__(self, other):
        return _FakeExpr(("and", self, other))

    def __or__(self, other):
        return _FakeExpr(("or", self, other))


class _FakeCol:
    def __init__(self, name):
        self.name = name

    def as_(self, alias):
        return (self.name, alias)

    def __eq__(self, other):
        return _FakeExpr(("eq", self.name, other))

    def __ne__(self, other):
        return _FakeExpr(("ne", self.name, other))

    def __gt__(self, other):
        return _FakeExpr(("gt", self.name, other))

    def __ge__(self, other):
        return _FakeExpr(("ge", self.name, other))

    def __lt__(self, other):
        return _FakeExpr(("lt", self.name, other))

    def __le__(self, other):
        return _FakeExpr(("le", self.name, other))

    def isin(self, values):
        return _FakeExpr(("in", self.name, values))

    def __and__(self, other):
        return _FakeExpr(("and", self, other))

    def __or__(self, other):
        return _FakeExpr(("or", self, other))


class _FakeTable:
    def __init__(self, doctype):
        self.doctype = doctype

    def __getattr__(self, name):
        return _FakeCol(name)


class _FakeQuery:
    def __init__(self, doctype, rows_by_table):
        self.doctype = doctype
        self.rows_by_table = rows_by_table
        self._cond = None

    def select(self, *cols):
        return self

    def where(self, cond):
        self._cond = cond
        return self

    def orderby(self, *cols):
        return self

    def groupby(self, *cols):
        return self

    def run(self, as_dict=True):
        return [dict(r) for r in self.rows_by_table.get(self.doctype, ())]


class _FakeQB:
    def __init__(self, rows_by_table):
        self.rows_by_table = rows_by_table

    def get_query(self, doctype, **kwargs):
        assert kwargs["ignore_permissions"] is False
        if doctype == "Stock Ledger Entry":
            assert kwargs["group_by"] == "warehouse, item_code"
            assert {"MAX": "posting_date", "as": "last_sales_out_date"} in kwargs["fields"]
        return _FakeQuery(doctype, {})

    def DocType(self, doctype):
        return _FakeTable(doctype)

    def from_(self, table):
        return _FakeQuery(table.doctype, self.rows_by_table)


class AuditRemediationRegressionTests(unittest.TestCase):
    """Comprehensive regression suite covering audit items #3, #4, #11-#18."""

    def test_p0_03_turnover_blocks_sales_invoice_leak_and_loader_filters_bin_and_so(self):
        bins = [{"warehouse": "WH-1", "item_code": "SKU-1", "actual_qty": 100, "stock_value": 10000}]
        mixed_sles = [
            {"voucher_type": "Delivery Note", "voucher_no": "DN-1", "posting_date": "2026-12-10",
             "warehouse": "WH-1", "item_code": "SKU-1", "actual_qty": -10, "stock_value_difference": -1000, "is_sales_cogs": True},
            {"voucher_type": "Sales Invoice", "voucher_no": "SINV-SECRET-99", "posting_date": "2026-12-12",
             "warehouse": "WH-1", "item_code": "SKU-1", "actual_qty": -20, "stock_value_difference": -2000, "is_sales_cogs": True},
        ]
        # Warehouse manager without Sales Invoice read perm -> MUST NOT leak SINV docname or amount!
        metric, drill = ed.compute_inventory_turnover_days(
            bins, mixed_sles, slow_days=90,
            items_by_code={"SKU-1": {"item_name": "扳手"}},
            warehouse_names={"WH-1": "主仓库"},
            currency="CNY",
            allow_sales_invoice=False,
            allow_delivery_note=True,
        )
        self.assertEqual(metric["status"], "pending_verification")
        self.assertIsNone(metric["value"])
        self.assertEqual(metric["restricted_source_count"], 1)
        for key in ("opening_inventory_value", "average_inventory_value", "closing_inventory_value",
                    "period_cogs", "daily_cogs"):
            self.assertIsNone(metric[key])
        self.assertIsNone(drill["secondary_table"])
        self.assertNotIn("13,000", json.dumps(drill["summary_cards"]))
        serialized = json.dumps({"metric": metric, "drill": drill}, ensure_ascii=False)
        self.assertNotIn("SINV-SECRET-99", serialized)
        self.assertNotIn("Sales Invoice", serialized)
        self.assertEqual([r["docname"] for r in drill["rows"]], ["DN-1"])

        # Warehouse manager when all sales went through Delivery Note -> computes cleanly with DN only
        dn_only = [mixed_sles[0]]
        m_dn, d_dn = ed.compute_inventory_turnover_days(
            bins, dn_only, slow_days=90,
            items_by_code={"SKU-1": {"item_name": "扳手"}},
            warehouse_names={"WH-1": "主仓库"},
            currency="CNY",
            allow_sales_invoice=False,
            allow_delivery_note=True,
        )
        self.assertEqual(m_dn["restricted_source_count"], 0)
        self.assertIsNotNone(m_dn["value"])
        self.assertEqual([r["docname"] for r in d_dn["rows"]], ["DN-1"])

        # End-to-end _load_inventory_data RBAC check:
        # 1) Sales Invoice NEVER queried when has_permission("Sales Invoice", "read") is False
        # 2) Unauthorized Item in Bin is filtered out
        # 3) Sales Invoice SLE is scrubbed into restricted_sales_source
        # 4) Stock Entry (Material Issue) is NEVER marked is_sales_cogs
        # 5) Purchase Receipt draft_in is loaded for V22-REQ-04 deduction
        site = MagicMock()
        site.session.user = "wh@example.invalid"
        allowed_dts = {"Company", "Warehouse", "Item", "Bin", "Delivery Note", "Stock Ledger Entry",
                       "Sales Order", "Purchase Order", "Purchase Receipt", "Stock Entry", ed.SRE}
        site.has_permission.side_effect = lambda dt, perm="read": dt in allowed_dts and perm == "read"
        queried_doctypes = []

        def fake_get_list(dt, **kw):
            queried_doctypes.append(dt)
            if dt == "Stock Ledger Entry":
                if kw.get("group_by"):
                    self.assertEqual(kw["group_by"], "warehouse, item_code")
                    if {"MIN": "posting_date", "as": "first_in_date"} in kw["fields"]:
                        return [dict(warehouse="WH-1", item_code="SKU-ALLOWED", first_in_date="2025-01-01")]
                    return [dict(warehouse="WH-1", item_code="SKU-ALLOWED", stock_value_difference=-200)]
                if "name" in kw["filters"]:
                    self.assertEqual(kw["filters"]["name"], ["in", ["SLE-1"]])
                    return [dict(name="SLE-1", stock_value_difference=-100)]
                self.assertNotIn("stock_value_difference", kw["fields"])
                return site.qb.rows_by_table[dt][:2]
            if dt == "Warehouse":
                return [{"name": "WH-1", "warehouse_name": "主仓库", "company": "CO-1"}]
            if dt == "Item":
                # User can only read SKU-ALLOWED, NOT SKU-SECRET
                return [{"name": "SKU-ALLOWED", "item_name": "授权件", "stock_uom": "件",
                         "custom_tax_inclusive_rate": 100, "custom_tax_price_set": 1}]
            if dt == "Delivery Note":
                if kw.get("filters", {}).get("docstatus") == 0:
                    return []
                return [{"name": "DN-OK", "is_return": 0}]
            if dt == "Purchase Order":
                return [{"name": "PO-1"}]
            if dt == "Purchase Receipt":
                if kw.get("filters", {}).get("is_return") == 0:
                    return [{"name": "PR-DRAFT-1"}]
                return []
            if dt == "Sales Order":
                return [
                    {"name": "SO-AUTH", "docstatus": 1, "status": "To Deliver", "per_delivered": 0,
                     "customer": "C-1", "customer_name": "客户1", "delivery_date": "2026-12-30", "base_net_total": 1000},
                    {"name": "SO-UNAUTH-WH", "docstatus": 1, "status": "To Deliver", "per_delivered": 0,
                     "customer": "C-2", "customer_name": "客户2", "delivery_date": "2026-12-30", "base_net_total": 99999},
                ]
            return []

        site.get_list.side_effect = fake_get_list
        dn = MagicMock()
        dn.get.side_effect = dict(company="CO-1", docstatus=1,
                                  items=[dict(warehouse="WH-1", item_code="SKU-ALLOWED")]).get
        dn.has_permission.return_value = True
        site.get_doc.return_value = dn
        site.qb = _FakeQB({
            "Bin": [
                {"item_code": "SKU-ALLOWED", "warehouse": "WH-1", "actual_qty": 10, "valuation_rate": 50, "stock_value": 500},
                {"item_code": "SKU-SECRET", "warehouse": "WH-1", "actual_qty": 99, "valuation_rate": 100, "stock_value": 9900},
            ],
            "Sales Order Item": [
                {"so_detail": "SOI-1", "sales_order": "SO-AUTH", "item_code": "SKU-ALLOWED", "item_name": "授权件",
                 "warehouse": "WH-1", "stock_qty": 10, "delivered_qty": 0, "conversion_factor": 1, "base_net_amount": 1000},
                {"so_detail": "SOI-2", "sales_order": "SO-UNAUTH-WH", "item_code": "SKU-SECRET", "item_name": "保密件",
                 "warehouse": "WH-1", "stock_qty": 50, "delivered_qty": 0, "conversion_factor": 1, "base_net_amount": 99999},
            ],
            "Purchase Order Item": [
                {"purchase_order_item": "POI-1", "purchase_order": "PO-1", "parent": "PO-1",
                 "item_code": "SKU-ALLOWED", "warehouse": "WH-1", "stock_qty": 20, "received_qty": 0, "conversion_factor": 1},
            ],
            "Purchase Receipt Item": [
                {"parent": "PR-DRAFT-1", "item_code": "SKU-ALLOWED", "warehouse": "WH-1", "stock_qty": 6,
                 "purchase_order": "PO-1", "purchase_order_item": "POI-1"},
            ],
            "Item Reorder": [
                {"parent": "SKU-ALLOWED", "warehouse": "WH-1", "warehouse_reorder_level": 15, "warehouse_reorder_qty": 10},
                {"parent": "SKU-SECRET", "warehouse": "WH-1", "warehouse_reorder_level": 50, "warehouse_reorder_qty": 10},
            ],
            "Stock Ledger Entry": [
                {"name": "SLE-1", "item_code": "SKU-ALLOWED", "warehouse": "WH-1", "posting_date": "2026-12-10",
                 "voucher_type": "Delivery Note", "voucher_no": "DN-OK", "actual_qty": -2, "stock_value_difference": -100},
                {"name": "SLE-2", "item_code": "SKU-ALLOWED", "warehouse": "WH-1", "posting_date": "2026-12-11",
                 "voucher_type": "Sales Invoice", "voucher_no": "SINV-LEAK", "actual_qty": -3, "stock_value_difference": -150},
                {"name": "SLE-3", "item_code": "SKU-ALLOWED", "warehouse": "WH-1", "posting_date": "2026-12-12",
                 "voucher_type": "Stock Entry", "voucher_no": "STE-ISSUE", "actual_qty": -4, "stock_value_difference": -200},
            ],
        })
        with patch.object(ed, "frappe", site):
            inv_data = ed._load_inventory_data("CO-1", datetime.date(2026, 12, 26), 90)

        self.assertNotIn("Sales Invoice", queried_doctypes)
        self.assertEqual([b["item_code"] for b in inv_data["bins"]], ["SKU-ALLOWED"])
        self.assertEqual([o["name"] for o in inv_data["open_orders"]], ["SO-AUTH"])
        self.assertEqual([r["item_code"] for r in inv_data["item_reorders"]], ["SKU-ALLOWED"])
        self.assertEqual(len(inv_data["draft_in"]), 1)
        by_name = {s["name"]: s for s in inv_data["window_sles"] if s.get("name")}
        self.assertTrue(by_name["SLE-1"]["is_sales_cogs"])
        self.assertFalse(by_name["SLE-2"]["is_sales_cogs"])
        self.assertTrue(by_name["SLE-2"]["restricted_sales_source"])
        self.assertEqual(by_name["SLE-2"]["voucher_no"], "")
        self.assertNotEqual(by_name["SLE-2"]["voucher_type"], "Sales Invoice")
        self.assertNotIn("stock_value_difference", by_name["SLE-2"])
        self.assertFalse(inv_data["window_sles"][-1]["is_sales_cogs"])
        self.assertTrue(inv_data["sle_activity"]["WH-1", "SKU-ALLOWED"]["restricted_sales_source"])
        # Only a restricted invoice, no visible sale. Old stock cannot be classified as idle.
        activity = inv_data["sle_activity"]["WH-1", "SKU-ALLOWED"]
        activity.pop("last_sales_out_date", None)
        self.assertEqual(activity["first_in_date"], datetime.date(2025, 1, 1))
        slow, drill = ed.compute_slow_moving_items(
            inv_data["bins"], inv_data["sle_activity"], {}, {}, today="2026-12-26", subtab="unknown_age"
        )
        self.assertEqual((slow["count"], slow["status"]), (0, "pending_verification"))
        self.assertIn("动销待核实", drill["rows"][0]["status_label"])

    def test_whole_invoice_permissions_apply_to_sales_finance_dn_links_and_ledger_costs(self):
        site = MagicMock()
        site.has_permission.return_value = True
        site.permissions.get_user_permissions.return_value = {"Warehouse": [{"doc": "W"}]}
        site.qb = _FakeQB({"Payment Entry Reference": [
            dict(parent="PE", reference_doctype="Sales Invoice", reference_name="SI"),
            dict(parent="PE", reference_doctype="Sales Invoice", reference_name="MIXED"),
        ]})
        allowed = dict(warehouse="W", item_code="X", incoming_rate=0, stock_qty=1, base_net_amount=100)
        lines = {
            "SI": [dict(allowed, name="I1", delivery_note="DN", dn_detail="D1"),
                   dict(allowed, name="I2", delivery_note="PRIVATE", dn_detail="D2")],
            "MIXED": [allowed, dict(allowed, warehouse="PRIVATE-WH")],
            "HIDDEN-ITEM": [dict(allowed, item_code="PRIVATE-ITEM")],
            "EMPTY-WH": [dict(allowed, warehouse="")],
            "DENIED": [allowed],
            "DN": [dict(allowed, name="D1", parent="DN")],
            "PRIVATE": [dict(allowed, name="D2", parent="PRIVATE", incoming_rate=30)],
        }
        def get_doc(dt, name):
            doc = MagicMock()
            doc.get.side_effect = dict(company="CO", docstatus=1, items=lines[name]).get
            doc.has_permission.return_value = name not in ("DENIED", "PRIVATE")
            return doc

        ledger_queries = []
        def get_list(dt, **kw):
            if dt in ("Sales Invoice", "Purchase Invoice"):
                return [dict(name=name, posting_date="2026-12-01", set_warehouse="", base_net_total=200)
                        for name in ("SI", "MIXED", "HIDDEN-ITEM", "DENIED", "EMPTY-WH")]
            if dt == "Warehouse":
                return [{"name": "W"}]
            if dt == "Item":
                return [{"name": "X"}]
            if dt == "Payment Entry":
                return [dict(name="PE", posting_date="2026-12-26")]
            if dt == "Delivery Note":
                return [{"name": "DN"}, {"name": "PRIVATE"}]
            if dt == "Stock Ledger Entry":
                ledger_queries.append(kw["filters"])
                return []  # current user cannot read the linked SLE
            return []

        site.get_list.side_effect = get_list
        site.get_doc.side_effect = get_doc
        today = datetime.date(2026, 12, 26)
        with patch.object(ed, "frappe", site):
            sales = ed._load_sales_data("CO", today.replace(day=1), today.replace(day=31), today)
            finance = ed._load_finance_data("CO", today.replace(day=1), today.replace(day=31), today)
        for group in (sales["month_invoices"], finance["month_invoices"],
                      finance["open_sales_invoices"], finance["open_purchase_invoices"]):
            self.assertEqual([r["name"] for r in group], ["SI"])
        self.assertEqual({f["voucher_type"]: f["voucher_no"][1] for f in ledger_queries},
                         {"Sales Invoice": ["SI"], "Delivery Note": ["DN"]})
        self.assertEqual([r["reference_name"] for r in finance["payment_refs"]], ["SI"])
        self.assertEqual(sales["sle_rates"], {})
        metric, detail = ed.compute_actual_gross_profit(
            sales["month_invoices"], sales["invoice_items"], dn_item_rates=sales["dn_item_rates"],
            sle_rates=sales["sle_rates"],
        )
        self.assertEqual(metric["missing_cost_lines"], 2)
        self.assertNotIn("PRIVATE", json.dumps(detail))
        self.assertEqual([r["delivery_note_target"]["name"] for r in detail["rows"] if r["delivery_note_target"]],
                         ["DN"])

    def test_readable_sle_required_for_turnover_operands(self):
        metric, drill = ed.compute_inventory_turnover_days(
            [dict(item_code="X", warehouse="W", stock_value=100)],
            [dict(item_code="X", warehouse="W", voucher_type="Sales Invoice", voucher_no="HIDDEN",
                  is_sales_cogs=True, actual_qty=-1, stock_value_difference=-30)],
            allow_sales_invoice=False,
        )
        self.assertIsNone(metric["opening_inventory_value"])
        self.assertIsNone(metric["average_inventory_value"])
        self.assertIsNone(drill["secondary_table"])
        self.assertNotIn("130.00", json.dumps(drill))
        self.assertNotIn("115.00", json.dumps(drill))

    def test_parent_only_receipts_cannot_consume_another_po(self):
        row = dict(warehouse="W", item_code="X")
        pos = [dict(row, purchase_order="A", purchase_order_item="A1", stock_qty=2),
               dict(row, purchase_order="B", purchase_order_item="B1", stock_qty=10)]
        for drafts in ([dict(row, purchase_order="A", stock_qty=6)],
                       [dict(row, purchase_order="A", purchase_order_item="A1", stock_qty=2),
                        dict(row, purchase_order="A", stock_qty=4)]):
            _, detail = ed.compute_shortage_items(
                [], [], [], [dict(row, sales_order="SO", so_detail="L", stock_qty=20)],
                open_po_lines=pos, draft_in=drafts,
            )
            self.assertEqual(detail["rows"][0]["pending_po_qty"], 10)

    def test_foreign_warehouse_or_detail_cannot_supply_gross_profit_cost(self):
        item = dict(name="I2", parent="SI", warehouse="B", item_code="X", stock_qty=1,
                    base_net_amount=100, incoming_rate=0, delivery_note="DN", dn_detail="D2")
        for wh, line in (("A", "1"), ("A", "2"), ("B", "1"), ("B", "2")):
            dn = ed.build_dn_cost_map([dict(parent="DN", warehouse=wh, item_code="X",
                                            name="D" + line, incoming_rate=30)])
            for source, voucher, detail in (("Sales Invoice", "SI", "I"), ("Delivery Note", "DN", "D")):
                sle = dict(voucher_type=source, voucher_no=voucher, voucher_detail_no=detail + line,
                           item_code="X", warehouse=wh, actual_qty=-1, stock_value_difference=-30)
                for rates, rows in ((dn, []), ({}, [sle])):
                    m, d = ed.compute_actual_gross_profit([{"name": "SI"}], [item], dn_item_rates=rates, sle_rows=rows)
                    if (wh, line) == ("B", "2"):
                        self.assertEqual(m["value"], 70)
                    else:
                        self.assertEqual(m["status"], "pending_verification")
                        self.assertIsNone(d["rows"][0]["cost"])

    def test_cent_rounding_conserves_invoice_and_credit_amounts(self):
        team = [dict(parent="SI", parenttype="Sales Invoice", sales_person=sp, allocated_percentage=50)
                for sp in ("A", "B")]
        for value in (0.01, -0.01):
            m, _ = ed.compute_salesperson_performance([dict(name="SI", base_net_total=value)], sales_team_rows=team)
            self.assertEqual(m["total"], value)
            self.assertEqual({r["salesperson"]: r["amount"] for r in m["items"]}, {"A": value, "B": 0.0})

    def test_p0_03_pending_delivery_orders_excludes_zero_authorized_line_orders(self):
        orders = [
            {"name": "SO-VISIBLE", "docstatus": 1, "status": "To Deliver", "per_delivered": 0,
             "customer": "C-1", "customer_name": "客户1", "delivery_date": "2026-12-28", "base_net_total": 1000},
            {"name": "SO-FILTERED-OUT", "docstatus": 1, "status": "To Deliver", "per_delivered": 0,
             "customer": "C-2", "customer_name": "保密客户", "delivery_date": "2026-12-20", "base_net_total": 88888},
        ]
        # Only SO-VISIBLE has an authorized warehouse line; SO-FILTERED-OUT has 0 authorized lines!
        so_lines = [
            {"sales_order": "SO-VISIBLE", "so_detail": "L-1", "warehouse": "WH-1", "item_code": "SKU-1",
             "stock_qty": 10, "delivered_qty": 0, "conversion_factor": 1, "base_net_amount": 1000},
        ]
        metric, drill = ed.compute_pending_delivery_orders(
            orders, so_lines, [], [], today=datetime.date(2026, 12, 26), currency="CNY"
        )
        self.assertEqual(metric["value"], 1)
        self.assertEqual(metric["pending_amount"], 1000.0)
        self.assertEqual(metric["to_prepare_count"], 1)
        self.assertEqual([r["docname"] for r in drill["rows"]], ["SO-VISIBLE"])

    def test_p0_04_item_reorder_only_without_bin_or_so_never_raises_keyerror(self):
        reorders = [{"parent": "SKU-REORDER-ONLY", "warehouse": "WH-1", "warehouse_reorder_level": 12}]
        metric, drill = ed.compute_shortage_items(
            bins=[], reservations=[], draft_out=[], open_so_lines=[],
            item_reorders=reorders,
            items_by_code={"SKU-REORDER-ONLY": {"item_name": "仅安全线商品"}},
            warehouse_names={"WH-1": "主仓库"},
            subtab="safety_stock",
        )
        self.assertEqual(metric["order_shortage_count"], 0)
        self.assertEqual(metric["order_shortage_qty"], 0.0)
        self.assertEqual(metric["below_reorder_count"], 1)
        self.assertEqual(metric["reorder_gap_qty"], 12.0)
        self.assertEqual(metric["status"], "warn")
        self.assertEqual(len(drill["rows"]), 1)
        self.assertEqual(drill["rows"][0]["actual_qty"], 0.0)
        self.assertEqual(drill["rows"][0]["free_available_qty"], 0.0)
        self.assertEqual(drill["rows"][0]["reorder_gap_qty"], 12.0)

    def test_p1_11_shortage_same_order_draft_coverage_and_po_deducts_draft_pr(self):
        # Case 1: actual=10, SO-1=10, same-order draft DN=10 (no SRE lock) -> MUST NOT report shortage 10!
        bins = [{"warehouse": "WH-1", "item_code": "SKU-1", "actual_qty": 10}]
        so_lines = [
            {"sales_order": "SO-1", "so_detail": "SOI-1", "warehouse": "WH-1", "item_code": "SKU-1",
             "item_name": "阀门", "stock_qty": 10, "delivered_qty": 0, "conversion_factor": 1},
        ]
        draft_out = [
            {"warehouse": "WH-1", "item_code": "SKU-1", "stock_qty": 10,
             "against_sales_order": "SO-1", "so_detail": "SOI-1"},
        ]
        m_ok, d_ok = ed.compute_shortage_items(bins, [], draft_out, so_lines, warehouse_names={"WH-1": "主仓库"})
        self.assertEqual(m_ok["order_shortage_count"], 0)
        self.assertEqual(m_ok["order_shortage_qty"], 0.0)
        self.assertEqual(m_ok["status"], "ok")
        self.assertEqual(d_ok["rows"], [])

        # Case 2: actual=6, SO-1=10, same-order draft DN=10 -> real physical shortfall is 4; PO=20 minus PR draft=6 -> pending_po=14
        bins_low = [{"warehouse": "WH-1", "item_code": "SKU-1", "actual_qty": 6}]
        po_lines = [
            {"purchase_order_item": "POI-1", "purchase_order": "PO-1", "warehouse": "WH-1",
             "item_code": "SKU-1", "stock_qty": 20, "received_qty": 0, "conversion_factor": 1},
        ]
        draft_in = [
            {"parent": "PR-DRAFT-1", "warehouse": "WH-1", "item_code": "SKU-1", "stock_qty": 6,
             "purchase_order": "PO-1", "purchase_order_item": "POI-1"},
        ]
        m_low, d_low = ed.compute_shortage_items(
            bins_low, [], draft_out, so_lines, open_po_lines=po_lines, draft_in=draft_in,
            items_by_code={"SKU-1": {"item_name": "阀门"}}, warehouse_names={"WH-1": "主仓库"},
        )
        self.assertEqual(m_low["order_shortage_count"], 1)
        self.assertEqual(m_low["order_shortage_qty"], 4.0)
        self.assertEqual(d_low["rows"][0]["pending_po_qty"], 14.0)
        self.assertEqual(d_low["rows"][0]["draft_in_qty"], 6.0)
        self.assertEqual(d_low["rows"][0]["own_draft_covered_qty"], 10.0)

    def test_p1_12_gross_profit_sle_actual_cost_and_multiline_ambiguity(self):
        invs = [{"name": "SINV-1", "posting_date": "2026-12-10", "customer": "C-1", "customer_name": "客户1"}]
        # Exact voucher_detail_no disambiguates two same-item lines on the same DN & warehouse,
        # and uses abs(stock_value_difference)/abs(actual_qty) instead of valuation_rate (999)!
        items_exact = [
            {"name": "SII-1", "parent": "SINV-1", "item_code": "SKU-1", "item_name": "扳手", "warehouse": "WH-1",
             "stock_qty": 5, "base_net_amount": "500.00", "incoming_rate": 0, "delivery_note": "DN-1", "dn_detail": "DNI-1"},
            {"name": "SII-2", "parent": "SINV-1", "item_code": "SKU-1", "item_name": "扳手", "warehouse": "WH-1",
             "stock_qty": 3, "base_net_amount": "300.00", "incoming_rate": 0, "delivery_note": "DN-1", "dn_detail": "DNI-2"},
        ]
        sle_rows = [
            {"voucher_type": "Delivery Note", "voucher_no": "DN-1", "voucher_detail_no": "DNI-1", "warehouse": "WH-1",
             "item_code": "SKU-1", "actual_qty": -5, "stock_value_difference": -250, "valuation_rate": 999},
            {"voucher_type": "Delivery Note", "voucher_no": "DN-1", "voucher_detail_no": "DNI-2", "warehouse": "WH-1",
             "item_code": "SKU-1", "actual_qty": -3, "stock_value_difference": -180, "valuation_rate": 999},
        ]
        m_exact, d_exact = ed.compute_actual_gross_profit(
            invs, items_exact, sle_rows=sle_rows, currency="CNY", month="2026-12"
        )
        # Cost = 250 + 180 = 430; Revenue = 800; Profit = 370 (NOT 8 * 999!)
        self.assertEqual(m_exact["status"], "ok")
        self.assertEqual(m_exact["cost"], 430.0)
        self.assertEqual(m_exact["value"], 370.0)
        col_keys = [c["key"] for c in d_exact["columns"]]
        self.assertIn("margin_pct", col_keys)
        self.assertIn("delivery_note", col_keys)
        self.assertEqual(d_exact["rows"][0]["delivery_note_target"], {"type": "form", "doctype": "Delivery Note", "name": "DN-1"})

        # Ambiguous multi-line same item without voucher_detail_no/dn_detail -> MUST mark pending_verification!
        items_ambig = [
            {"name": "SII-1", "parent": "SINV-1", "item_code": "SKU-1", "item_name": "扳手", "warehouse": "WH-1",
             "stock_qty": 5, "base_net_amount": "500.00", "incoming_rate": 0, "delivery_note": "DN-1", "dn_detail": ""},
            {"name": "SII-2", "parent": "SINV-1", "item_code": "SKU-1", "item_name": "扳手", "warehouse": "WH-1",
             "stock_qty": 3, "base_net_amount": "300.00", "incoming_rate": 0, "delivery_note": "DN-1", "dn_detail": ""},
        ]
        m_ambig, _ = ed.compute_actual_gross_profit(
            invs, items_ambig, sle_rows=sle_rows, currency="CNY", month="2026-12"
        )
        self.assertEqual(m_ambig["status"], "pending_verification")
        self.assertIsNone(m_ambig["value"])
        self.assertEqual(m_ambig["missing_cost_lines"], 2)
        self.assertEqual(m_ambig["ambiguous_cost_lines"], 2)

    def test_p1_13_slow_moving_unknown_age_and_turnover_average_stock_and_zero_avg(self):
        today = datetime.date(2026, 12, 26)
        bins = [
            {"warehouse": "WH-1", "item_code": "NO-HISTORY", "actual_qty": 5, "valuation_rate": 20, "stock_value": 100},
            {"warehouse": "WH-1", "item_code": "NEW-IN", "actual_qty": 5, "valuation_rate": 20, "stock_value": 100},
        ]
        sle_activity = {
            ("WH-1", "NEW-IN"): {"first_in_date": datetime.date(2026, 12, 1), "last_sales_out_date": None},
        }
        m_slow, d_unk = ed.compute_slow_moving_items(
            bins, sle_activity, {}, {"WH-1": "主仓库"}, today=today, slow_days=90, currency="CNY", subtab="unknown_age"
        )
        self.assertEqual(m_slow["value"], 0)
        self.assertEqual(m_slow["young_stock_count"], 1)
        self.assertEqual(m_slow["unknown_age_count"], 1)
        self.assertEqual(m_slow["status"], "pending_verification")
        self.assertEqual([r["item_code"] for r in d_unk["rows"]], ["NO-HISTORY"])
        self.assertEqual(d_unk["rows"][0]["status_label"], "库龄未知")

        # Turnover: Stock Entry (Material Issue) MUST be ignored as sales COGS
        bins_t = [{"warehouse": "WH-1", "item_code": "SKU-1", "actual_qty": 10, "stock_value": 1000}]
        se_only = [
            {"voucher_type": "Stock Entry", "voucher_no": "STE-1", "posting_date": "2026-12-10",
             "warehouse": "WH-1", "item_code": "SKU-1", "actual_qty": -5, "stock_value_difference": -500, "is_sales_cogs": True},
        ]
        m_se, _ = ed.compute_inventory_turnover_days(bins_t, se_only, slow_days=90, currency="CNY")
        self.assertEqual(m_se["status"], "pending_verification")
        self.assertEqual(m_se["period_cogs"], 0.0)
        self.assertEqual(m_se["display"], "暂无动销（待核实）")

        # Turnover: positive sales COGS but average inventory == 0 -> distinct display!
        bins_zero = [{"warehouse": "WH-1", "item_code": "SKU-1", "actual_qty": 0, "stock_value": 0}]
        sles_zero_avg = [
            {"voucher_type": "Purchase Receipt", "voucher_no": "PR-1", "posting_date": "2026-12-01",
             "warehouse": "WH-1", "item_code": "SKU-1", "actual_qty": 10, "stock_value_difference": 1000, "is_sales_cogs": False},
            {"voucher_type": "Delivery Note", "voucher_no": "DN-1", "posting_date": "2026-12-05",
             "warehouse": "WH-1", "item_code": "SKU-1", "actual_qty": -10, "stock_value_difference": -1000, "is_sales_cogs": True},
        ]
        m_zavg, _ = ed.compute_inventory_turnover_days(bins_zero, sles_zero_avg, slow_days=90, currency="CNY")
        self.assertEqual(m_zavg["status"], "pending_verification")
        self.assertIsNone(m_zavg["value"])
        self.assertEqual(m_zavg["period_cogs"], 1000.0)
        self.assertEqual(m_zavg["display"], "待核实（平均库存为零）")

        # Turnover SKU contribution MUST use average stock value matching top-level formula (12000, 60.0d, NOT 14000 / 70.0d)
        bins_avg = [{"warehouse": "WH-1", "item_code": "SKU-1", "actual_qty": 140, "stock_value": 14000}]
        sles_avg = [
            {"voucher_type": "Purchase Receipt", "voucher_no": "PR-1", "posting_date": "2026-11-01",
             "warehouse": "WH-1", "item_code": "SKU-1", "actual_qty": 220, "stock_value_difference": 22000, "is_sales_cogs": False},
            {"voucher_type": "Delivery Note", "voucher_no": "DN-1", "posting_date": "2026-12-01",
             "warehouse": "WH-1", "item_code": "SKU-1", "actual_qty": -180, "stock_value_difference": -18000, "is_sales_cogs": True},
        ]
        m_avg, d_avg = ed.compute_inventory_turnover_days(bins_avg, sles_avg, slow_days=90, currency="CNY")
        sku_row = d_avg["secondary_table"]["rows"][0]
        self.assertEqual(sku_row["average_stock_value"], 12000.0)
        self.assertEqual(sku_row["turnover_days"], m_avg["value"])

    def test_p1_14_multicurrency_no_double_fx_and_currency_breakdown(self):
        # Foreign currency invoice posted to CNY party account: outstanding_amount=700 is ALREADY CNY!
        invs = [
            {"name": "SINV-USD-CNY", "customer": "C-1", "customer_name": "海外客户A", "posting_date": "2026-12-01",
             "due_date": "2026-12-10", "currency": "USD", "party_account_currency": "CNY", "conversion_rate": 7.0,
             "grand_total": 100, "base_grand_total": 700, "outstanding_amount": 700, "is_return": 0},
            {"name": "SINV-USD-USD", "customer": "C-2", "customer_name": "海外客户B", "posting_date": "2026-12-01",
             "due_date": "2026-12-10", "currency": "USD", "party_account_currency": "USD", "conversion_rate": 7.2,
             "grand_total": 100, "base_grand_total": 720, "outstanding_amount": 100, "is_return": 0},
        ]
        m_ar, d_ar = ed.compute_accounts_receivable(invs, currency="CNY")
        # 700 + 720 = 1420 (NEVER 700*7 + 720 = 5620!)
        self.assertEqual(m_ar["value"], 1420.0)
        self.assertEqual(m_ar["currency"], "CNY")
        self.assertEqual(m_ar["currency_breakdown"], [
            {"currency": "USD", "amount": 200.0, "base_amount": 1420.0, "doc_count": 2},
        ])
        self.assertTrue(all(r["currency"] == "CNY" for r in d_ar["rows"]))
        self.assertTrue(all(r["original_currency"] == "USD" for r in d_ar["rows"]))

        # Overdue receivables also avoids double-FX
        m_od, d_od = ed.compute_overdue_receivables(invs, [], today=datetime.date(2026, 12, 26), currency="CNY")
        self.assertEqual(m_od["value"], 1420.0)
        self.assertEqual(m_od["currency"], "CNY")
        self.assertTrue(all(r["currency"] == "CNY" for r in d_od["rows"]))

    def test_p1_15_collection_rate_unified_denominator_and_no_fake_same_month(self):
        # Invoice grand_total=113, net_total=100; outstanding=0 because 13 was offset by credit/prior entry,
        # while actual Receive PE this month allocated 100 to SINV-1.
        payments = [
            {"name": "PE-1", "posting_date": "2026-12-10", "payment_type": "Receive",
             "party": "C-1", "party_name": "客户1", "base_received_amount": 100},
        ]
        invoices = [
            {"name": "SINV-1", "posting_date": "2026-12-01", "customer": "C-1", "customer_name": "客户1",
             "currency": "CNY", "party_account_currency": "CNY", "conversion_rate": 1,
             "base_grand_total": 113, "base_net_total": 100, "outstanding_amount": 0, "is_return": 0},
        ]
        refs = [
            {"parent": "PE-1", "reference_doctype": "Sales Invoice", "reference_name": "SINV-1", "allocated_amount": 100},
        ]
        metric, drill = ed.compute_month_collection_rate(
            payments, invoices, payment_refs=refs, month="2026-12", currency="CNY"
        )
        self.assertEqual(metric["invoiced"], 113.0)
        self.assertEqual(metric["invoiced_net"], 100.0)
        self.assertEqual(metric["value"], 88.5)
        # Strictly from Payment Entry Reference allocated_amount (100/113=88.5%), NOT (113-0)/113=100%!
        self.assertEqual(metric["same_month_rate"], 88.5)
        self.assertAlmostEqual(
            sum(r["base_grand_total"] for r in drill["secondary_table"]["rows"]),
            metric["invoiced"],
            places=2,
        )

        # Low collection rate (40%) -> status="warn", pending_verification=False (NEVER "待核实"!)
        low_pe = [{"name": "PE-LOW", "posting_date": "2026-12-10", "payment_type": "Receive",
                   "party": "C-1", "party_name": "客户1", "base_received_amount": 45.2}]
        m_low, _ = ed.compute_month_collection_rate(low_pe, invoices, payment_refs=[], month="2026-12", currency="CNY")
        self.assertEqual(m_low["status"], "warn")
        self.assertFalse(m_low["pending_verification"])
        self.assertEqual(m_low["badge_text"], "回款偏低")
        self.assertEqual(m_low["same_month_rate"], 0.0)

    def test_collection_denominator_includes_tax_net_of_credit_notes(self):
        invoices = [
            dict(name="S", base_grand_total=226, base_net_total=200),
            dict(name="R", base_grand_total=-113, base_net_total=-100, is_return=1),
        ]
        metric, drill = ed.compute_month_collection_rate(
            [dict(name="PE", payment_type="Receive", base_received_amount=100)], invoices,
            payment_refs=[dict(parent="PE", reference_doctype="Sales Invoice", reference_name="S", allocated_amount=100)]
        )
        self.assertEqual((metric["invoiced"], metric["invoiced_net"]), (113, 100))
        self.assertEqual((metric["value"], metric["same_month_rate"]), (88.5, 88.5))
        self.assertEqual(sum(r["base_grand_total"] for r in drill["secondary_table"]["rows"]), 113)
        self.assertIn("含税开票应收净额", drill["formula_note"])

    def test_p1_16_ranking_zero_denominator_and_sales_team_pct_attribution(self):
        # Zero / negative net total -> share_pct MUST be None (never 0.0)
        invs_zero = [
            {"name": "SINV-1", "posting_date": "2026-12-01", "customer": "C-1", "customer_name": "客户1",
             "owner": "u1", "base_net_total": "100.00", "base_grand_total": "113.00", "is_return": 0},
            {"name": "SINV-2", "posting_date": "2026-12-02", "customer": "C-2", "customer_name": "客户2",
             "owner": "u2", "base_net_total": "-100.00", "base_grand_total": "-113.00", "is_return": 1},
        ]
        m_cust, _ = ed.compute_customer_sales_ranking(invs_zero, currency="CNY", month="2026-12")
        self.assertEqual(m_cust["total"], 0.0)
        self.assertTrue(all(i["share_pct"] is None for i in m_cust["items"]))

        m_sp0, _ = ed.compute_salesperson_performance(invs_zero, currency="CNY", month="2026-12")
        self.assertEqual(m_sp0["total"], 0.0)
        self.assertTrue(all(i["share_pct"] is None for i in m_sp0["items"]))

        # Sales Team: MUST use allocated_percentage/100 * base_net_total (ignore commission base allocated_amount),
        # and when allocated_percentage sums to 0 -> fall back to owner (NEVER split equally!)
        invs_team = [
            {"name": "SINV-PCT", "posting_date": "2026-12-05", "customer": "C-1", "customer_name": "客户1",
             "owner": "owner_a", "base_net_total": "1000.00", "is_return": 0},
            {"name": "SINV-ZERO-PCT", "posting_date": "2026-12-06", "customer": "C-2", "customer_name": "客户2",
             "owner": "owner_b", "base_net_total": "500.00", "is_return": 0},
        ]
        team_rows = [
            {"parent": "SINV-PCT", "parenttype": "Sales Invoice", "sales_person": "王销售",
             "allocated_percentage": 70, "allocated_amount": 9999},
            {"parent": "SINV-PCT", "parenttype": "Sales Invoice", "sales_person": "李销售",
             "allocated_percentage": 30, "allocated_amount": 8888},
            {"parent": "SINV-ZERO-PCT", "parenttype": "Sales Invoice", "sales_person": "零比例甲",
             "allocated_percentage": 0, "allocated_amount": 250},
            {"parent": "SINV-ZERO-PCT", "parenttype": "Sales Invoice", "sales_person": "零比例乙",
             "allocated_percentage": 0, "allocated_amount": 250},
        ]
        m_sp, d_sp = ed.compute_salesperson_performance(
            invs_team, sales_team_rows=team_rows, user_names={"owner_b": "赵制单"}, currency="CNY", month="2026-12"
        )
        by_name = {i["salesperson_name"]: i["invoice_amount"] for i in m_sp["items"]}
        self.assertEqual(by_name, {"王销售": 700.0, "赵制单": 500.0, "李销售": 300.0})
        self.assertNotIn("零比例甲", by_name)
        self.assertEqual(m_sp["fallback_owner_count"], 1)
        self.assertIn("回退", d_sp["subtitle"])

    def test_p2_17_and_18_detail_fields_three_state_status_and_secondary_pagination(self):
        # month_sales MoM % + status filter note
        curr_invs = [{"name": "SINV-C", "posting_date": "2026-12-10", "customer": "C-1", "customer_name": "客户1",
                      "owner": "u1", "currency": "CNY", "net_total": 1500, "base_net_total": 1500,
                      "base_grand_total": 1695, "is_return": 0, "status": "Paid"}]
        prev_invs = [{"name": "SINV-P", "posting_date": "2026-11-10", "customer": "C-1", "customer_name": "客户1",
                      "owner": "u1", "currency": "CNY", "net_total": 1000, "base_net_total": 1000,
                      "base_grand_total": 1130, "is_return": 0, "status": "Paid"}]
        m_ms, d_ms = ed.compute_month_sales(curr_invs, prev_month_invoices=prev_invs, currency="CNY", month="2026-12")
        self.assertEqual(m_ms["mom_pct"], 50.0)
        self.assertEqual(m_ms["prev_month_total"], 1000.0)
        self.assertIn("docstatus=1", m_ms["status_filter_note"])
        self.assertIn("status", [c["key"] for c in d_ms["columns"]])

        # overdue_receivables excludes 0-day due today and exposes all 4 aging buckets in summary_cards
        today = datetime.date(2026, 12, 26)
        od_invs = [
            {"name": "SINV-TODAY", "customer": "C-0", "customer_name": "当天到期", "due_date": "2026-12-26",
             "outstanding_amount": 999, "party_account_currency": "CNY", "conversion_rate": 1},
            {"name": "SINV-1D", "customer": "C-1", "customer_name": "逾期1天", "due_date": "2026-12-25",
             "outstanding_amount": 100, "party_account_currency": "CNY", "conversion_rate": 1},
        ]
        m_od, d_od = ed.compute_overdue_receivables(od_invs, [], today=today, currency="CNY")
        self.assertEqual(m_od["value"], 100.0)
        self.assertEqual(m_od["status"], "warn")
        self.assertFalse(m_od["pending_verification"])
        card_labels = [c["label"] for c in d_od["summary_cards"]]
        self.assertEqual(card_labels, ["逾期总额", "1–30天", "31–60天", "61–90天", "90天以上"])

        # accounts_payable red-letter deduction breakdown
        ap_invs = [
            {"name": "PINV-1", "supplier": "S-1", "supplier_name": "供应商1", "posting_date": "2026-12-01",
             "due_date": "2026-12-30", "currency": "CNY", "party_account_currency": "CNY", "conversion_rate": 1,
             "base_grand_total": 3000, "outstanding_amount": 2500, "is_return": 0},
            {"name": "PINV-RET", "supplier": "S-1", "supplier_name": "供应商1", "posting_date": "2026-12-02",
             "due_date": "2026-12-02", "currency": "CNY", "party_account_currency": "CNY", "conversion_rate": 1,
             "base_grand_total": -500, "outstanding_amount": -500, "is_return": 1},
        ]
        m_ap, d_ap = ed.compute_accounts_payable(ap_invs, currency="CNY")
        self.assertEqual(m_ap["value"], 2000.0)
        self.assertEqual(m_ap["gross_outstanding"], 2500.0)
        self.assertEqual(m_ap["return_deduction"], 500.0)
        self.assertEqual(m_ap["return_count"], 1)
        self.assertIn("invoice_type", [c["key"] for c in d_ap["columns"]])

        # Slow turnover (> 90d) is status="warn", NOT "pending_verification"
        bins_slow = [{"warehouse": "WH-1", "item_code": "SKU-1", "actual_qty": 100, "stock_value": 10000}]
        sles_slow = [
            {"voucher_type": "Delivery Note", "voucher_no": "DN-1", "posting_date": "2026-12-10",
             "warehouse": "WH-1", "item_code": "SKU-1", "actual_qty": -1, "stock_value_difference": -100, "is_sales_cogs": True},
        ]
        m_turn, _ = ed.compute_inventory_turnover_days(bins_slow, sles_slow, slow_days=90, currency="CNY")
        self.assertEqual(m_turn["status"], "warn")
        self.assertFalse(m_turn["pending_verification"])
        self.assertEqual(m_turn["badge_text"], "周转偏慢")

        # P2 #18 secondary_table pagination on get_dashboard_drilldown
        site = MagicMock()
        site.throw = _mock_throw
        site.PermissionError = Forbidden
        site.ValidationError = InvalidInput
        site.session.user = "director@example.invalid"
        site.local.response = {}
        site.db.get_value.return_value = "System User"
        site.db.get_single_value.return_value = "CO-1"
        site.defaults.get_user_default.return_value = "CO-1"
        site.has_permission.return_value = True
        site.get_roles.return_value = ["企业主管"]
        site.get_list.side_effect = lambda dt, **kw: (
            [{"name": "CO-1", "company_name": "CO-1", "default_currency": "CNY"}] if dt == "Company" else []
        )
        many_ar = [
            {"name": f"SINV-{i}", "customer": f"C-{i}", "customer_name": f"客户{i}", "posting_date": "2026-12-01",
             "due_date": "2026-12-30", "currency": "CNY", "party_account_currency": "CNY", "conversion_rate": 1,
             "base_grand_total": i * 100, "outstanding_amount": i * 100, "is_return": 0}
            for i in range(1, 6)
        ]
        with patch.object(ed, "frappe", site), \
                patch.object(ed, "_now_and_today", return_value=(today, "2026-12-26 10:00:00")), \
                patch.object(ed, "_load_finance_data", return_value={
                    "open_sales_invoices": many_ar,
                    "open_purchase_invoices": [],
                    "month_payments": [],
                    "today_payments": [],
                    "payment_refs": [],
                    "month_invoices": [],
                }):
            res = ed.get_dashboard_drilldown(
                "accounts_receivable", page=1, page_size=10, secondary_page=2, secondary_page_size=2
            )
        sec = res["secondary_table"]
        self.assertEqual(sec["page"], 2)
        self.assertEqual(sec["page_size"], 2)
        self.assertEqual(sec["total_rows"], 5)
        self.assertEqual(len(sec["rows"]), 2)


if __name__ == "__main__":
    unittest.main()
