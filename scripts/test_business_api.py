"""Offline unit tests for the W6 Business API v1 adapter."""

import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
APP_ROOT = ROOT / "apps" / "hardware_erp"


def load_business_api():
    fake_frappe = types.ModuleType("frappe")
    fake_frappe.ValidationError = type("ValidationError", (Exception,), {})
    fake_frappe.PermissionError = type("PermissionError", (Exception,), {})
    fake_frappe.whitelist = lambda *a, **kw: (lambda fn: fn)
    fake_frappe.session = types.SimpleNamespace(user="Guest", data=types.SimpleNamespace(csrf_token="tok-1"))
    fake_frappe.db = types.SimpleNamespace(get_value=MagicMock(return_value="System User"))
    fake_frappe.conf = {}
    fake_frappe.get_request_header = MagicMock(return_value=None)

    fake_model = types.ModuleType("frappe.model")
    fake_workflow = types.ModuleType("frappe.model.workflow")
    fake_workflow.get_workflow = MagicMock()
    fake_workflow.is_transition_condition_satisfied = MagicMock()

    modules = {
        "frappe": fake_frappe,
        "frappe.model": fake_model,
        "frappe.model.workflow": fake_workflow,
    }
    if str(APP_ROOT) not in sys.path:
        sys.path.insert(0, str(APP_ROOT))
    with patch.dict(sys.modules, modules):
        spec = importlib.util.spec_from_file_location(
            "business_api_test_target", APP_ROOT / "hardware_erp" / "business_api.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module, fake_frappe


api, _STUB_FRAPPE = load_business_api()


class BusinessApiUnitTests(unittest.TestCase):
    def test_parse_route_handles_valid_and_invalid_paths(self):
        self.assertEqual(api.parse_route("whoami"), ("whoami", None))
        self.assertEqual(api.parse_route("entry-options"), ("entry_options", None))
        self.assertEqual(api.parse_route("/entry-options/"), ("entry_options", None))
        self.assertEqual(api.parse_route("source-orders"), ("source_orders", None))
        self.assertEqual(api.parse_route("view-presets"), ("view_presets", None))
        self.assertEqual(api.parse_route("drafts"), ("drafts", None))
        self.assertEqual(api.parse_route("drafts/MAT-PRE-2026-00001"), ("draft", "MAT-PRE-2026-00001"))
        self.assertIsNone(api.parse_route("drafts/a/b"))
        self.assertIsNone(api.parse_route("unknown"))
        self.assertIsNone(api.parse_route(""))

    def test_format_quantity_normalizes_decimal_strings(self):
        self.assertEqual(api.format_quantity(12.0), "12")
        self.assertEqual(api.format_quantity("12.500000"), "12.5")
        self.assertEqual(api.format_quantity("0.125"), "0.125")
        self.assertEqual(api.format_quantity(100), "100")

    def test_canonical_digest_is_key_order_independent(self):
        a = {"kind": "purchase_receipt", "lines": [{"quantity": "2", "productId": "X"}]}
        b = {"lines": [{"productId": "X", "quantity": "2"}], "kind": "purchase_receipt"}
        self.assertEqual(api.canonical_digest(a), api.canonical_digest(b))

    def test_validate_payload_shape_accepts_valid_create_and_update(self):
        body = {
            "kind": "purchase_receipt",
            "companyId": "R1合成发布验证公司",
            "partnerId": "R1合成供应商",
            "postingDate": "2026-11-24",
            "lines": [{
                "productId": "R1-DEMO-SCREW",
                "warehouseId": "R1测试主仓 - R1D",
                "quantity": "12.5",
                "sourceOrderId": "PUR-ORD-2026-00001",
                "sourceOrderItemId": "row-001",
            }],
        }
        api.validate_payload_shape(body, updating=False)
        api.validate_payload_shape({**body, "revision": 1}, updating=True)

        # Providing only sourceOrderId without sourceOrderItemId must fail 422
        partial_link = {
            **body,
            "lines": [{
                "productId": "R1-DEMO-SCREW",
                "warehouseId": "R1测试主仓 - R1D",
                "quantity": "1",
                "sourceOrderId": "PUR-ORD-2026-00001",
            }],
        }
        with self.assertRaises(api.ApiError) as ctx:
            api.validate_payload_shape(partial_link, updating=False)
        self.assertEqual(ctx.exception.status, 422)
        self.assertEqual([i["path"] for i in ctx.exception.error["issues"]], ["lines.0.sourceOrderItemId"])

    def test_validate_payload_shape_rejects_extra_fields_and_bad_quantities(self):
        bad = {
            "kind": "sales_delivery",
            "companyId": "C1",
            "partnerId": "P1",
            "postingDate": "2026-02-30",
            "status": "submitted",
            "lines": [
                {"productId": "I1", "warehouseId": "W1", "quantity": "0", "rate": 10},
                {"productId": "", "warehouseId": "W1", "quantity": "1234567890"},
            ],
        }
        with self.assertRaises(api.ApiError) as ctx:
            api.validate_payload_shape(bad, updating=True)
        self.assertEqual(ctx.exception.status, 422)
        paths = {item["path"] for item in ctx.exception.error["issues"]}
        self.assertEqual(
            paths,
            {"status", "postingDate", "revision", "lines.0.rate", "lines.0.quantity", "lines.1.productId", "lines.1.quantity"},
        )

    def test_serialize_draft_maps_purchase_and_sales_fields(self):
        row = types.SimpleNamespace(
            item_code="R1-DEMO-SCREW",
            warehouse="R1测试主仓 - R1D",
            qty=5.0,
            purchase_order="PUR-ORD-2026-00001",
            purchase_order_item="row-001",
            get=lambda k, d=None: getattr(row, k, d),
        )
        pr = types.SimpleNamespace(
            name="MAT-PRE-2026-00001",
            company="R1合成发布验证公司",
            supplier="R1合成供应商",
            posting_date="2026-11-24",
            custom_w6_revision=2,
            items=[row],
            get=lambda k, d=None: getattr(pr, k, d),
        )
        result = api.serialize_draft(pr, "purchase_receipt")
        self.assertEqual(
            result,
            {
                "id": "MAT-PRE-2026-00001",
                "kind": "purchase_receipt",
                "companyId": "R1合成发布验证公司",
                "partnerId": "R1合成供应商",
                "postingDate": "2026-11-24",
                "lines": [{
                    "productId": "R1-DEMO-SCREW",
                    "warehouseId": "R1测试主仓 - R1D",
                    "quantity": "5",
                    "sourceOrderId": "PUR-ORD-2026-00001",
                    "sourceOrderItemId": "row-001",
                }],
                "revision": 2,
                "status": "draft",
            },
        )

    def test_whoami_role_priority_csrf_and_native_scopes(self):
        user = "employee@example.invalid"
        fake = types.SimpleNamespace(
            session=types.SimpleNamespace(user=user, data=types.SimpleNamespace(csrf_token="session-only")),
            db=types.SimpleNamespace(get_value=lambda dt, name, key: "System User" if key == "user_type" else "张三"),
            get_roles=lambda name: ["Employee"], get_request_header=lambda key: "whoami",
            request=types.SimpleNamespace(method="GET"),
        )
        modules = {"frappe": fake, "hardware_erp.approval": types.SimpleNamespace(ApprovalBoundaryError=ValueError)}
        with patch.dict(sys.modules, modules), patch.object(api, "_json_response", lambda status, body: body), \
                patch.object(api, "_user_restricted_values", side_effect=lambda op, dt: {"B", "A"} if dt == "Warehouse" else None):
            data = api.dispatch()["data"]
            self.assertEqual(data["primaryRole"], "unmapped")
            self.assertEqual(data["csrfToken"], "session-only")
            self.assertEqual(data["scopes"], {"companies": None, "warehouses": ["A", "B"]})
            fake.get_roles = lambda name: ["R1库存经办", "R1销售经办", "R1采购经理"]
            fake.session.data = None
            data = api.dispatch()["data"]
            self.assertEqual(data["primaryRole"], "purchase_manager")
            self.assertEqual(data["csrfToken"], "")
            fake.sessions = types.SimpleNamespace(get_csrf_token=lambda: "lazy-generated-csrf")
            data = api.dispatch()["data"]
            self.assertEqual(data["csrfToken"], "lazy-generated-csrf")

    def test_require_auth_rejects_guest_website_user_and_missing_csrf(self):
        fake_frappe = types.SimpleNamespace(
            session=types.SimpleNamespace(user="Guest", data=types.SimpleNamespace(csrf_token="tok-1")),
            db=types.SimpleNamespace(get_value=MagicMock(return_value="System User")),
            conf={},
            get_request_header=MagicMock(return_value=None),
        )
        with patch.object(api, "frappe", fake_frappe), patch.dict(sys.modules, {"frappe": fake_frappe}):
            with self.assertRaises(api.ApiError) as ctx:
                api._require_auth(is_write=False)
            self.assertEqual(ctx.exception.status, 401)

            fake_frappe.session.user = "web@example.invalid"
            fake_frappe.db.get_value.return_value = "Website User"
            with self.assertRaises(api.ApiError) as ctx:
                api._require_auth(is_write=False)
            self.assertEqual(ctx.exception.status, 403)

            fake_frappe.db.get_value.return_value = "System User"
            self.assertEqual(api._require_auth(is_write=False), "web@example.invalid")
            with self.assertRaises(api.ApiError) as ctx:
                api._require_auth(is_write=True)
            self.assertEqual(ctx.exception.status, 403)

            fake_frappe.get_request_header.return_value = "tok-1"
            self.assertEqual(api._require_auth(is_write=True), "web@example.invalid")

    def test_quotation_route_and_payload_validation(self):
        self.assertEqual(api.parse_route("quotation-options"), ("quotation_options", None))
        self.assertEqual(api.parse_route("quotations"), ("quotations", None))
        self.assertEqual(api.parse_route("quotations/SAL-QTN-2026-00001"), ("quotation", "SAL-QTN-2026-00001"))
        self.assertIsNone(api.parse_route("quotations/a/b"))

        valid = {
            "companyId": "R1合成发布验证公司",
            "customerId": "CUST-A",
            "transactionDate": "2026-12-15",
            "validTill": "2026-12-30",
            "lines": [{"productId": "HW-BOLT-M8", "quantity": "10", "rate": "12.5"}],
        }
        api.validate_quotation_payload(valid)

        invalid = {
            "companyId": "",
            "customerId": "CUST-A",
            "transactionDate": "2026-02-31",
            "lines": [{"productId": "HW-BOLT-M8", "quantity": "0", "rate": "-5"}],
        }
        with self.assertRaises(api.ApiError) as ctx:
            api.validate_quotation_payload(invalid)
        self.assertEqual(ctx.exception.status, 422)
        paths = {item["path"] for item in ctx.exception.error["issues"]}
        self.assertEqual(paths, {"companyId", "transactionDate", "lines.0.quantity", "lines.0.rate"})


class CrossBusinessReadTests(unittest.TestCase):
    def setUp(self):
        self.tables = {}
        self.docs = {}
        self.user = "sales"
        self.visible = {"Company": {"C1"}, "Warehouse": {"W1"}}
        self.calls = []
        self.allowed = True
        self.sre_allowed = True

    def query(self, route, **args):
        def get_list(dt, filters, fields, order_by, limit_start, limit_page_length):
            self.calls.append((dt, filters, limit_start))
            return self.tables.get(dt, [])[limit_start:limit_start + limit_page_length]

        fake = types.SimpleNamespace(
            session=types.SimpleNamespace(user=self.user), whitelist=lambda **kw: lambda fn: fn,
            db=types.SimpleNamespace(get_value=lambda *a: "System User"),
            get_request_header=lambda name: route if name == "X-Business-API-Route" else "",
            request=types.SimpleNamespace(method="GET", args=args),
            has_permission=lambda dt, *a, **kw: self.allowed and (dt != "Stock Reservation Entry" or self.sre_allowed),
            get_list=get_list, get_doc=lambda dt, name: self.docs[name], PermissionError=PermissionError,
            ValidationError=ValueError,
        )
        modules = {"frappe": fake, "hardware_erp.approval": types.SimpleNamespace(ApprovalBoundaryError=PermissionError)}
        with patch.dict(sys.modules, modules), patch.object(api, "_json_response", lambda status, body: (status, body)), \
                patch.object(api, "_user_restricted_values", side_effect=lambda op, dt: self.visible.get(dt)):
            return api.dispatch()

    def test_pages_and_permissions(self):
        self.visible.pop("Warehouse")
        self.tables["Sales Order"] = [{"name": f"SO-{i}", "company": "C1", "customer": "C-A",
                                       "transaction_date": "2026-12-20"} for i in range(103)]
        status, payload = self.query("documents", docType="sales_order", partnerId="C-A",
                                     page="2", pageSize="250", dateFrom="2026-12-01")
        self.assertEqual(status, 200)
        page = payload["data"]
        self.assertEqual((page["total"], page["pageSize"], len(page["items"])), (103, 100, 3))
        self.assertFalse(page["hasMore"] or page["complete"])
        self.assertEqual(self.calls[1][2], 100)
        self.assertEqual(self.calls[0][1]["customer"], "C-A")
        self.assertTrue(self.query("documents", docType="sales_order")[1]["data"]["hasMore"])
        self.assertEqual(self.query("documents", docType="sales_order", page=0)[0], 422)
        self.assertEqual(self.query("documents", docType="User")[0], 422)
        self.assertEqual(self.query("stock", companyId="C2")[0], 403)
        self.assertEqual(self.query("stock/other")[0], 404)
        self.allowed = False
        for route in ("stock", "shipments", "backorders", "documents"):
            self.assertEqual(self.query(route, docType="quotation")[0], 403)
        self.user = "Guest"
        self.assertEqual(self.query("backorders")[0], 401)

    def test_bin_unknown_and_forbidden_warehouse(self):
        self.tables["Warehouse"] = [{"name": "W1", "company": "C1"}, {"name": "W2", "company": "C2"}]
        self.tables["Bin"] = [dict(item_code="SKU", warehouse="W1", actual_qty="30.5", reserved_qty="5",
                                   ordered_qty="7", stock_uom="件", valuation_rate=999),
                              dict(item_code="SKU2", warehouse="W1", actual_qty=2),
                              dict(item_code="SKU", warehouse="W2", actual_qty=8)]
        rows = self.query("stock", warehouses="W1,W2", skus="SKU,SKU2")[1]["data"]["rows"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["actualAvailableQty"], "25.5")
        self.assertEqual(rows[0]["projectedAvailableQty"], "32.5")
        self.assertNotIn("valuation_rate", rows[0])
        for col in ("reservedQty", "inTransitQty", "actualAvailableQty", "projectedAvailableQty"):
            self.assertIsNone(rows[1][col])
        self.assertEqual(self.query("stock", warehouses="W2")[1]["data"]["rows"], [])

    def test_stock_control_prefers_free_over_bin_reservations(self):
        from hardware_erp import inventory_control as control

        self.tables["Warehouse"] = [dict(name="W1", company="C1")]
        self.tables["Bin"] = [dict(item_code="SKU", warehouse="W1", actual_qty=10, reserved_qty=10, ordered_qty=20)]
        self.tables["Item"] = [dict(name="SKU", custom_impa_code="T-1", custom_trade_short_name="测试",
                                    custom_tax_inclusive_rate="113")]
        events = control._empty()
        events["reservations"] = [dict(voucher_no="SO-1", voucher_detail_no="L1", reserved_qty=7)]
        events["draft_out"] = [dict(against_sales_order="SO-1", so_detail="L1", stock_qty=4), dict(stock_qty=2)]
        events["sales_orders"] = [dict(against_sales_order="SO-1", so_detail="L1", remaining_qty=10)]
        events["draft_in"] = [dict(purchase_order_item="PO-1", stock_qty=8)]
        events["purchase_orders"] = [dict(purchase_order_item="PO-1", remaining_qty=20)]
        with patch.object(control, "_collect", return_value={("W1", "SKU"): events}):
            row, = self.query("stock")[1]["data"]["rows"]
        # projected_available_qty = 10 - 7 - 2 - 3 + 8 + 12 = 18 (includes pending_so_qty=3 and draft_in=8)
        self.assertEqual((row["actualAvailableQty"], row["projectedAvailableQty"]), ("1", "18"))
        self.assertIn("自由可发", row["basis"])
        self.assertEqual((row["impaCode"], row["shortName"], row["taxInclusiveRate"], row["amount"]),
                         ("T-1", "测试", "113", "1130"))
        self.assertEqual((row["reservedStockQty"], row["unsettledOutQty"], row["pendingSoQty"],
                          row["unsettledInQty"], row["pendingPoQty"],
                          row["coveredDraftOutQty"], row["uncoveredDraftOutQty"],
                          row["freeAvailableQty"]), ("7", "6", "3", "8", "12", "4", "2", "1"))
        self.assertNotIn("valuation_rate", row)

        # Unlinked draft_in (+5) is also reflected in projectedAvailableQty (never overwritten by free + Bin.ordered_qty)
        events["draft_in"].append(dict(stock_qty=5))
        with patch.object(control, "_collect", return_value={("W1", "SKU"): events}):
            row2, = self.query("stock")[1]["data"]["rows"]
        self.assertEqual(row2["projectedAvailableQty"], "23")

    def test_backorders_sre_net_per_line_and_no_permission(self):
        self.tables["Sales Order"] = [dict(name="SO", company="C1", customer="C", docstatus=1,
                                            transaction_date="2026-12-20")]
        self.docs["SO"] = dict(items=[dict(name=k, warehouse="W1", item_code="SKU", qty=10, delivered_qty=2)
                                      for k in ("L1", "L2")])
        self.tables["Stock Reservation Entry"] = [
            dict(voucher_no="SO", voucher_detail_no=k, reserved_qty=q, delivered_qty=d)
            for k, q, d in (("L1", 6, 1), ("L1", 3, 0), ("L1", 1, 2), ("L2", 2, 1), ("L3", 10, 0))]
        data = self.query("backorders")[1]["data"]
        self.assertTrue(data["complete"])
        self.assertEqual([(r["salesOrderLineId"], r["ownLockedQty"], r["unreservedDemandQty"])
                          for r in data["rows"]], [("L1", "8", "0"), ("L2", "1", "7")])
        self.assertEqual(self.calls[-1][1], dict(voucher_type="Sales Order", voucher_no=["in", ["SO"]],
                                                 docstatus=1, status=["in", ["Reserved", "Partially Reserved", "Partially Delivered"]]))
        self.sre_allowed = False
        self.calls.clear()
        data = self.query("backorders")[1]["data"]
        self.assertFalse(data["complete"])
        self.assertFalse(any(c[0] == "Stock Reservation Entry" for c in self.calls))
        for row in data["rows"]:
            self.assertIsNone(row["ownLockedQty"])
            self.assertIsNone(row["unreservedDemandQty"])

    def test_submitted_lines_only_and_warehouse_filter(self):
        header = dict(name="SO-1", company="C1", customer="C-A", docstatus=1, transaction_date="2026-12-20",
                      posting_date="2026-12-21")
        self.tables["Sales Order"] = self.tables["Delivery Note"] = [header, {**header, "docstatus": 0}]
        item = dict(item_code="SKU", name="ROW-1", qty="10", delivered_qty="3", warehouse="W1",
                    against_sales_order="SO-1", uom="件")
        self.docs["SO-1"] = {"items": [item, {**item, "warehouse": "W2"}]}
        row, = self.query("backorders", customerId="C-A")[1]["data"]["rows"]
        self.assertEqual(row["backorderQty"], "7")
        row, = self.query("shipments", salesOrderId="SO-1")[1]["data"]["rows"]
        self.assertEqual(row["shippedQty"], "10")
        self.assertFalse(self.query("documents", docType="sales_order")[1]["data"]["items"])

    def test_v22_req06_serialize_quotation_states_and_documents_filter(self):
        class _Doc(dict):
            __getattr__ = dict.get

        def make_qtn(docstatus, status, valid_till):
            row = _Doc(idx=1, name="QI-1", item_code="SKU-1", item_name="扳手", qty=2, rate=10, amount=20, uom="把")
            return _Doc(
                name="SAL-QTN-1", company="C1", party_name="CUST-1", modified="v1",
                docstatus=docstatus, status=status, transaction_date="2026-12-20",
                valid_till=valid_till, currency="CNY", grand_total=20, items=[row],
            )

        q_draft = api.serialize_quotation(make_qtn(0, "Draft", "2099-12-31"))
        self.assertEqual((q_draft["status"], q_draft["erpStatus"], q_draft["isCancelled"], q_draft["isExpired"], q_draft["isEffective"]),
                         ("draft", "Draft", False, False, False))

        q_sub = api.serialize_quotation(make_qtn(1, "Open", "2099-12-31"))
        self.assertEqual((q_sub["status"], q_sub["erpStatus"], q_sub["isCancelled"], q_sub["isExpired"], q_sub["isEffective"]),
                         ("submitted", "Open", False, False, True))

        q_can = api.serialize_quotation(make_qtn(2, "Cancelled", "2099-12-31"))
        self.assertEqual((q_can["status"], q_can["erpStatus"], q_can["isCancelled"], q_can["isExpired"], q_can["isEffective"]),
                         ("cancelled", "Cancelled", True, False, False))

        q_exp = api.serialize_quotation(make_qtn(1, "Open", "2020-01-01"))
        self.assertEqual((q_exp["status"], q_exp["isCancelled"], q_exp["isExpired"], q_exp["isEffective"]),
                         ("submitted", False, True, False))

        q_lost = api.serialize_quotation(make_qtn(1, "Lost", "2099-12-31"))
        self.assertFalse(q_lost["isEffective"])

        # documents query excludes docstatus=2 by default, includes when includeCancelled=true or status=cancelled
        self.visible.pop("Warehouse", None)
        self.tables["Quotation"] = [
            {"name": "Q-DRAFT", "company": "C1", "party_name": "C-A", "transaction_date": "2026-12-20",
             "valid_till": "2099-12-31", "status": "Draft", "docstatus": 0, "currency": "CNY", "grand_total": 100},
            {"name": "Q-SUB", "company": "C1", "party_name": "C-A", "transaction_date": "2026-12-21",
             "valid_till": "2099-12-31", "status": "Open", "docstatus": 1, "currency": "CNY", "grand_total": 200},
            {"name": "Q-CAN", "company": "C1", "party_name": "C-A", "transaction_date": "2026-12-22",
             "valid_till": "2099-12-31", "status": "Cancelled", "docstatus": 2, "currency": "CNY", "grand_total": 300},
            {"name": "Q-EXP", "company": "C1", "party_name": "C-A", "transaction_date": "2026-12-10",
             "valid_till": "2020-01-01", "status": "Open", "docstatus": 1, "currency": "CNY", "grand_total": 400},
        ]
        self.calls.clear()
        default_items = self.query("documents", docType="quotation")[1]["data"]["items"]
        self.assertEqual(self.calls[0][1]["docstatus"], ["!=", 2])
        self.assertEqual([i["docId"] for i in default_items], ["Q-DRAFT", "Q-SUB", "Q-EXP"])
        by_id = {i["docId"]: i for i in default_items}
        self.assertTrue(by_id["Q-SUB"]["isEffective"])
        self.assertTrue(by_id["Q-EXP"]["isExpired"])
        self.assertFalse(by_id["Q-EXP"]["isEffective"])

        all_items = self.query("documents", docType="quotation", includeCancelled="true")[1]["data"]["items"]
        self.assertEqual([i["docId"] for i in all_items], ["Q-DRAFT", "Q-SUB", "Q-CAN", "Q-EXP"])
        can_item = next(i for i in all_items if i["docId"] == "Q-CAN")
        self.assertEqual((can_item["docstatus"], can_item["status"], can_item["isCancelled"], can_item["isEffective"]),
                         (2, "cancelled", True, False))

        only_can = self.query("documents", docType="quotation", status="cancelled")[1]["data"]["items"]
        self.assertEqual([i["docId"] for i in only_can], ["Q-CAN"])

        # Audit #9: string falsey values for includeCancelled must strictly parse as False
        for falsy in ("false", "False", "0", "no", ""):
            res = self.query("documents", docType="quotation", includeCancelled=falsy)[1]["data"]["items"]
            self.assertNotIn("Q-CAN", [i["docId"] for i in res], falsy)

        # Audit #9: _quotation_status_meta uses frappe.utils.getdate() site date over UTC date.today()
        from datetime import date as _date
        fake_utils = types.SimpleNamespace(getdate=lambda: _date(2026, 12, 27))
        with patch.dict(sys.modules, {"frappe.utils": fake_utils}):
            meta_expired = api._quotation_status_meta(1, "Open", "2026-12-26")
            meta_valid = api._quotation_status_meta(1, "Open", "2026-12-27")
        self.assertTrue(meta_expired["isExpired"] and not meta_expired["isEffective"])
        self.assertFalse(meta_valid["isExpired"])
        self.assertTrue(meta_valid["isEffective"])


class TradeDraftTests(unittest.TestCase):
    """Exercise dispatch with native-like draft objects, no site or posting."""

    class Doc(dict):
        __getattr__ = dict.get

        def has_permission(self, kind):
            return kind != "write" or self.get("can_write", True)

        def insert(self):
            self.update(name="DOC-1", docstatus=0, modified="r1")

        def save(self):
            self.update(modified="r2")

        def reload(self):
            self["grand_total"] = 0
            for item in self["items"]:
                item["amount"] = item["rate"] * item["qty"]
                self["grand_total"] += item["amount"]

    def setUp(self):
        self.saved, self.receipts = {}, {}
        self.body = {"companyId": "C", "partnerId": "P", "customerId": "P", "orderType": "sales_order",
                     "lines": [{"productId": "SKU", "uom": "件", "quantity": "10", "rate": "2", "warehouseId": "W"}]}
        self.fake = MagicMock()
        self.fake.session.user = "sales"
        self.fake.session.data.csrf_token = "csrf"
        self.fake.conf = {"ignore_csrf": True}
        self.fake.db.get_value.return_value = "System User"
        self.fake.db.exists.side_effect = lambda dt, name: (dt, name) in self.saved
        self.fake.db.sql.return_value = [(1,)]
        self.fake.get_doc.side_effect = self.doc
        self.fake.has_permission.return_value = True
        self.fake.get_list.return_value = [{"name": "W"}]
        self.fake.ValidationError = ValueError
        self.fake.PermissionError = PermissionError

    def doc(self, value, name=None, **kwargs):
        if name:
            return self.saved[(value, name)]
        doc = self.Doc(value)
        doc["items"] = [self.Doc(r) for r in value["items"]]
        self.saved[(value["doctype"], "DOC-1")] = doc
        return doc

    def remember(self, op, action, target, key, digest, status, result):
        import json
        self.receipts[(op, action, target, key)] = {
            "request_digest": digest, "response_status": status, "response_json": json.dumps(result)}

    def dispatch(self, method, route, key="new", token="csrf"):
        fake = self.fake
        fake.request.method = method
        fake.request.args = {"orderType": self.body["orderType"]}
        fake.get_request_header.side_effect = {
            "X-Business-API-Route": route, "X-Frappe-CSRF-Token": token, "Idempotency-Key": key}.get
        modules = {"frappe": fake, "hardware_erp.approval": types.SimpleNamespace(ApprovalBoundaryError=PermissionError)}
        with patch.dict(sys.modules, modules), patch.object(api, "frappe", fake), \
                patch.object(api, "_record_audit"), patch.object(api, "_read_json_body", return_value=self.body), \
                patch.object(api, "_json_response", lambda code, data: (code, data)), \
                patch.object(api, "_insert_idempotency", self.remember), \
                patch.object(api, "_lookup_idempotency", lambda *args: self.receipts.get(args)), \
                patch.object(api, "_user_restricted_values", lambda user, dt: {"W"} if dt == "Warehouse" else {"C"}):
            return api.dispatch()

    def test_order_options_authorized_only(self):
        def rows(dt, filters, fields):
            if dt == "Warehouse":
                return [{"name": "W", "company": "C"}, {"name": "W2", "company": "C"}]
            return [{"name": "C"}, {"name": "C2"}] if dt == "Company" else [{"name": dt}]
        from hardware_erp import inventory_control as control
        with patch.object(api, "_read_pages", rows), patch.object(control, "_collect", return_value={
            ("W", "Item"): control._empty(),
        }):
            for kind, party in (("sales_order", "Customer"), ("purchase_order", "Supplier")):
                self.body["orderType"] = kind
                status, result = self.dispatch("GET", "order-options")
                self.assertEqual(status, 200)
                opts = result["data"]
                self.assertEqual([r["id"] for r in opts["companies"]], ["C"])
                self.assertEqual([r["id"] for r in opts["warehouses"]], ["W"])
                self.assertEqual(opts["partners"][0]["id"], party)
                self.assertTrue(opts["defaults"]["deliveryDate"])
        self.fake.has_permission.return_value = False
        self.assertEqual(self.dispatch("GET", "order-options")[0], 403)

    def test_trade_drafts_idempotency_permissions_and_version(self):
        for route, kind, dt in (("orders", "sales_order", "Sales Order"), ("orders", "purchase_order", "Purchase Order"),
                                ("quotations", "quotation", "Quotation")):
            with self.subTest(kind=kind):
                self.saved.clear()
                self.body["orderType"] = kind
                self.body.pop("revision", None)
                self.body["lines"][0]["quantity"] = "10"
                created = self.dispatch("POST", route)
                self.assertEqual(created[0], 201)
                self.assertEqual(created, self.dispatch("POST", route))
                self.assertEqual(self.dispatch("GET", route)[1]["data"]["id"], "DOC-1")
                path = route+"/DOC-1"
                draft = self.dispatch("GET", path)[1]["data"]
                self.assertEqual(draft["grandTotal"], "20")
                self.assertEqual(draft["lines"][0]["lineNo"], 1)
                self.assertIn("lineId", draft["lines"][0])
                self.assertFalse({"costPrice", "minimumSaleRate", "stockQty"} & draft["lines"][0].keys())
                self.assertEqual((draft["docstatus"], draft["version"], draft["status"]), (0, "r1", "draft"))
                self.body["lines"][0]["quantity"] = "12"
                self.assertEqual(self.dispatch("POST", route)[0], 409)
                self.body["revision"] = "r1"
                doc = self.saved[dt, "DOC-1"]
                doc["can_write"] = False
                self.assertEqual(self.dispatch("PUT", path, "edit")[0], 403)
                doc["can_write"] = True
                edited = self.dispatch("PUT", path, "edit")
                self.assertEqual(edited[0], 200)
                self.assertEqual(edited[1]["data"]["grandTotal"], "24")
                self.assertEqual(edited, self.dispatch("PUT", path, "edit"))
                self.assertEqual(self.dispatch("PUT", path, "edit2")[1]["error"]["code"], "STALE_REVISION")
                doc["docstatus"] = 1
                self.assertEqual(self.dispatch("PUT", path, "edit2")[1]["error"]["code"], "DRAFT_NOT_EDITABLE")

    def test_no_csrf_no_key_no_scope_no_shipped_reduction(self):
        self.assertEqual(self.dispatch("POST", "orders", token="")[0], 403)
        self.assertEqual(self.dispatch("POST", "orders", key="")[0], 400)
        self.body["companyId"] = "DENIED"
        self.assertEqual(self.dispatch("POST", "orders")[0], 403)
        self.body["companyId"] = "C"
        self.body["lines"][0]["warehouseId"] = "DENIED"
        self.assertEqual(self.dispatch("POST", "orders")[0], 403)
        self.assertFalse(self.saved)
        self.body["lines"][0]["warehouseId"] = "W"
        self.assertEqual(self.dispatch("POST", "orders")[0], 201)
        self.saved["Sales Order", "DOC-1"]["items"][0]["delivered_qty"] = 6
        self.body["revision"] = "r1"
        self.body["lines"][0]["quantity"] = "5"
        for lines in (self.body["lines"], []):
            self.body["lines"] = lines
            code, body = self.dispatch("PUT", "orders/DOC-1")
            self.assertEqual((code, body["error"]["code"]), (422, "AMENDMENT_SHIPPED_LOCKED"))


class AnalyticsQueryTests(unittest.TestCase):
    def setUp(self):
        from contextlib import ExitStack

        stack = ExitStack()
        self.addCleanup(stack.close)
        self.fake = MagicMock()
        self.fake.session.user = "authorized"
        self.fake.request.method = "POST"
        self.fake.get_request_header.return_value = "analytics-query"
        self.fake.db.get_value.return_value = "System User"
        self.fake.has_permission.return_value = True
        self.fake.PermissionError = PermissionError
        self.fake.ValidationError = ValueError
        self.report = MagicMock()
        self.scope = {"Company": {"C"}}
        modules = {"frappe": self.fake, "frappe.desk.query_report": self.report,
                   "hardware_erp.approval": types.SimpleNamespace(ApprovalBoundaryError=PermissionError)}
        stack.enter_context(patch.dict(sys.modules, modules))
        stack.enter_context(patch.object(api, "frappe", self.fake))
        stack.enter_context(patch.object(api, "_user_restricted_values", lambda op, dt: self.scope.get(dt)))
        stack.enter_context(patch.object(api, "_json_response", lambda code, data: (code, data)))
        self.audit = stack.enter_context(patch.object(api, "_record_audit"))

    def query(self, **args):
        with patch.object(api, "_read_json_body", return_value=args):
            code, body = api.dispatch()
        self.assertEqual(self.audit.call_args.args[4], code)
        return code, body.get("data", body.get("error"))

    def test_read_only_status_projection_and_truncation(self):
        self.assertEqual(api.parse_route("analytics-query"), ("analytics_query", None))
        self.fake.get_list.return_value = [{"name": "S", "company": "C", "grand_total": 10.2,
                                            "mobile_no": "private", "valuation_rate": "private"}] * 501
        for state, expected in [("submitted", "1"), (0, "0"), (1, "1"), (2, "2"), ("all", "all")]:
            code, data = self.query(doctype="Sales Invoice", docstatus=state, includeReturns=False,
                                    dateFrom="2026-12-01", dateTo="2026-12-23", partnerId="P", limit=999)
            self.assertEqual(code, 200)
            self.assertEqual(data["source"], "erpnext")
            self.assertEqual(data["docstatusBasis"], expected)
            self.assertFalse(data["complete"])
            self.assertEqual(len(data["rows"]), 500)
            self.assertEqual(data["rows"][0]["grandTotal"], "10.2")
            self.assertNotIn("private", str(data))
            query = self.fake.get_list.call_args.kwargs
            self.assertEqual(query["limit_page_length"], 501)
            self.assertEqual(str(query["filters"].get("docstatus", "all")), expected)
            self.assertEqual(query["filters"]["customer"], "P")
            self.assertEqual(query["filters"]["is_return"], 0)
            self.assertEqual(query["filters"]["posting_date"], ["between", ["2026-12-01", "2026-12-23"]])
            self.assertNotIn("valuation_rate", query["fields"])
        self.fake.db.sql.assert_not_called()
        self.fake.get_doc.assert_not_called()

    def test_cr012_invoice_returns_default_and_explicit_filters(self):
        for dt, party in (("Purchase Invoice", "supplier"), ("Sales Invoice", "customer")):
            invoices = [
                {"name": "INV", "company": "C", party: "P", "docstatus": 1, "is_return": 0,
                 "currency": "CNY", "grand_total": 100.25},
                {"name": "RET", "company": "C", party: "P", "docstatus": 1, "is_return": 1,
                 "currency": "CNY", "grand_total": -25.25},
            ]
            for options, flag, label in (({}, None, "含退货"), ({"isReturn": True}, 1, "仅退货"),
                                         ({"includeReturns": False}, 0, "不含退货")):
                with self.subTest(doctype=dt, options=options):
                    selected = [r for r in invoices if flag is None or r["is_return"] == flag]
                    self.fake.get_list.return_value = selected
                    code, data = self.query(doctype=dt, partnerId="P", **options)
                    self.assertEqual(code, 200)
                    call = self.fake.get_list.call_args
                    self.assertEqual(call.args, (dt,))
                    filters = {"company": ["in", ["C"]], party: "P", "docstatus": 1}
                    if flag is not None:
                        filters["is_return"] = flag
                    self.assertEqual(call.kwargs["filters"], filters)
                    self.assertTrue(set(invoices[0]) <= set(call.kwargs["fields"]))
                    self.assertEqual(data["coverage"].split(" · ")[-1], label)
                    self.assertEqual([(r["docId"], r["partnerId"], r["isReturn"], r["grandTotal"])
                                      for r in data["rows"]],
                                     [(r["name"], "P", r["is_return"], str(r["grand_total"])) for r in selected])

    def test_cr012_return_invoice_respects_warehouse_and_document_read_access(self):
        self.scope["Warehouse"] = {"W"}
        self.fake.get_list.return_value = [{"name": "RET", "company": "C", "is_return": 1}]
        for dt in ("Purchase Invoice", "Sales Invoice"):
            with self.subTest(doctype=dt):
                self.fake.get_doc.return_value = {"items": [{"warehouse": "W"}]}
                self.assertEqual(self.query(doctype=dt)[1]["rows"],
                                 [{"docId": "RET", "companyId": "C", "isReturn": 1}])
                self.fake.get_doc.assert_called_with(dt, "RET")
                self.fake.get_doc.return_value["items"].append({"warehouse": "X"})
                self.assertEqual(self.query(doctype=dt)[1]["rows"], [])
                self.fake.get_doc.return_value["items"].pop()
                with patch.object(self.fake, "has_permission", side_effect=lambda dt, perm, doc=None: doc is None):
                    self.assertEqual(self.query(doctype=dt)[1]["rows"], [])
                with patch.object(self.fake, "has_permission", return_value=False):
                    self.assertEqual(self.query(doctype=dt, isReturn=True)[0], 403)

    def test_deny_outside_scope_and_invalid_filters(self):
        self.scope["Warehouse"] = {"W"}
        for dt in ("User", "Sessions", "Has Role", "File", "DocType"):
            self.assertEqual(self.query(doctype=dt)[0], 403)
        for args in ({"warehouse": "W2"}, {"companyId": "C2"}, {"mode": "report", "reportName": "Users"}):
            self.assertEqual(self.query(doctype="Sales Order", **args)[0], 403)
        self.assertEqual(self.query(doctype="Sales Order", partnerId=["like", "%"])[0], 422)
        self.assertEqual(self.query(doctype="Sales Order", dateFrom="2026-02-31")[0], 422)
        self.fake.has_permission.return_value = False
        self.assertEqual(self.query(doctype="Quotation")[0], 403)
        self.assertEqual(self.query(mode="report", reportName="Stock Balance")[0], 403)
        self.report.run.assert_not_called()
        self.fake.get_list.assert_not_called()

    def test_native_report_projection_and_operator(self):
        self.report.run.return_value = {"result": [{"item_code": "A", "bal_qty": 8, "incoming_rate": "private",
                                                     "phone": "private", "valuation_rate": "private"},
                                                   {"item_code": "Total", "bal_qty": 8}], "add_total_row": True}
        code, data = self.query(mode="report", reportName="Stock Balance")
        self.assertEqual(code, 200)
        self.assertEqual(data["rows"], [{"sku": "A", "balanceQty": 8}])
        self.assertEqual(data["docstatusBasis"], "native")
        self.assertEqual(self.report.run.call_args.kwargs["user"], "authorized")
        self.assertEqual(self.report.run.call_args.kwargs["filters"]["company"], "C")
        self.assertEqual(self.report.run.call_args.args[0], "Stock Balance")
        self.assertTrue(self.report.run.call_args.kwargs["ignore_prepared_report"])
        self.assertFalse(self.report.run.call_args.kwargs["are_default_filters"])

    def test_analytics_distinguishes_base_net_from_tax_inclusive_total(self):
        self.fake.get_list.return_value = [{"name": "C", "default_currency": "CNY"}]
        self.report.run.return_value = {"result": [{"entity": "A", "total": 100, "purchase_rate": "private"}]}
        code, data = self.query(mode="report", reportName="Sales Analytics")
        self.assertEqual(code, 200)
        self.assertEqual(data["rows"], [{"partnerId": "A", "baseNetTotal": 100, "currency": "CNY"}])
        self.assertIn("未税净额", data["coverage"])

    def test_restricted_warehouses_do_not_disclose_mixed_totals(self):
        self.scope["Warehouse"] = {"W"}
        self.fake.get_list.return_value = [{"name": "SO", "company": "C", "grand_total": "25"}]
        self.fake.get_doc.return_value = {"items": [{"warehouse": "W"}, {"warehouse": "X"}]}
        self.assertEqual(self.query(doctype="Sales Order")[1]["rows"], [])

    def test_audit8_analytics_query_quotation_validity_fields(self):
        self.fake.get_list.return_value = [
            {"name": "Q-OK", "company": "C", "party_name": "P", "transaction_date": "2026-12-20",
             "valid_till": "2099-12-31", "status": "Open", "docstatus": 1, "currency": "CNY", "grand_total": 100},
            {"name": "Q-EXP", "company": "C", "party_name": "P", "transaction_date": "2020-01-01",
             "valid_till": "2020-01-10", "status": "Open", "docstatus": 1, "currency": "CNY", "grand_total": 200},
            {"name": "Q-CAN", "company": "C", "party_name": "P", "transaction_date": "2026-12-21",
             "valid_till": "2099-12-31", "status": "Cancelled", "docstatus": 2, "currency": "CNY", "grand_total": 300},
            {"name": "Q-LOST", "company": "C", "party_name": "P", "transaction_date": "2026-12-21",
             "valid_till": "2099-12-31", "status": "Lost", "docstatus": 1, "currency": "CNY", "grand_total": 400},
        ]
        code, data = self.query(doctype="Quotation", docstatus="all")
        self.assertEqual(code, 200)
        self.assertIn("valid_till", self.fake.get_list.call_args.kwargs["fields"])
        by_id = {r["docId"]: r for r in data["rows"]}
        self.assertEqual((by_id["Q-OK"]["validTill"], by_id["Q-OK"]["isCancelled"],
                          by_id["Q-OK"]["isExpired"], by_id["Q-OK"]["isEffective"]),
                         ("2099-12-31", False, False, True))
        self.assertEqual((by_id["Q-EXP"]["isCancelled"], by_id["Q-EXP"]["isExpired"], by_id["Q-EXP"]["isEffective"]),
                         (False, True, False))
        self.assertIn("已过期", by_id["Q-EXP"]["warning"])
        self.assertEqual((by_id["Q-CAN"]["isCancelled"], by_id["Q-CAN"]["isEffective"], by_id["Q-CAN"]["status"]),
                         (True, False, "cancelled"))
        self.assertIn("已撤销", by_id["Q-CAN"]["warning"])
        self.assertFalse(by_id["Q-LOST"]["isEffective"])
        self.assertIn("失单", by_id["Q-LOST"]["warning"])


class ConnectorCredentialsTests(unittest.TestCase):
    def setUp(self):
        self.f = MagicMock()
        self.f.request.method = "POST"
        self.f.request.args = {}
        self.f.request.get_data.return_value = b"{}"
        self.f.session.user = "employee"
        self.f.session.sid = "session"
        self.f.request.cookies = {"sid": "session"}
        self.f.session.data = {"csrf_token": "csrf"}
        self.headers = {"X-Business-API-Route": "connector-credentials", "X-Frappe-CSRF-Token": "csrf"}
        self.f.get_request_header.side_effect = self.headers.get
        self.f.db.get_value.return_value = "System User"
        self.f.ValidationError = ValueError
        self.f.PermissionError = PermissionError
        self.user = self.f.get_doc.return_value
        self.user.api_key = None
        self.user.get_password.return_value = None
        self.audit = MagicMock()
        self.modules = {"frappe": self.f, "hardware_erp.approval": types.SimpleNamespace(ApprovalBoundaryError=PermissionError)}

    def dispatch(self, payload=None):
        with patch.dict(sys.modules, self.modules), patch.object(api, "frappe", self.f), \
                patch.object(api, "_json_response", lambda code, data: (code, data)), \
                patch.object(api, "_read_json_body", return_value=payload or {}), patch.object(api, "_record_audit", self.audit):
            return api.dispatch()

    def test_personal_issue_reuse_and_rotation(self):
        self.assertEqual(api.parse_route("connector-credentials"), ("connector_credentials", None))
        code, result = self.dispatch()
        self.assertEqual(code, 200)
        self.assertEqual(result["data"]["user"], "employee")
        self.f.get_doc.assert_called_once_with("User", "employee")
        self.audit.assert_called_with("employee", "issue_connector_credentials", "User", "employee", 200, "OK")
        secret = result["data"]["apiSecret"]
        self.user.get_password.return_value = secret
        self.assertEqual(result, self.dispatch()[1])
        self.f.request.method = "DELETE"
        self.assertEqual(self.dispatch(), (200, {"data": {"user": "employee", "revoked": True}}))
        self.assertNotEqual(secret, self.user.api_secret)

    def test_guest_csrf_and_delegation(self):
        self.assertEqual(self.dispatch({"user": "someone"})[0], 400)
        del self.headers["X-Frappe-CSRF-Token"]
        self.assertEqual(self.dispatch()[0], 403)
        self.f.session.user = "Guest"
        self.assertEqual(self.dispatch()[0], 401)
        self.f.get_doc.assert_not_called()

    def test_token_only_valid_for_business(self):
        self.f.request.cookies = {}
        self.headers["Authorization"] = "token key:secret"
        del self.headers["X-Frappe-CSRF-Token"]
        self.assertEqual(self.dispatch()[0], 403)
        with patch.dict(sys.modules, self.modules), patch.object(api, "frappe", self.f):
            self.assertEqual(api._require_auth(True, require_token=True), "employee")
            self.f.request.cookies = {"sid": "session"}
            with self.assertRaises(api.ApiError):
                api._require_auth(True, require_token=True)
        self.assertEqual(self.dispatch()[0], 403)
        self.f.get_doc.assert_not_called()


if __name__ == "__main__":
    unittest.main()
