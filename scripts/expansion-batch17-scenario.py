"""One synthetic B2B order, with native document and report readbacks."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from importlib import import_module
import json
from threading import Barrier
import time
from uuid import uuid4

from phase0_api import ERPNextAPI

fulfillment = import_module("validate-expansion-fulfillment")
reports = import_module("validate-expansion-reports")
realtime = import_module("validate-expansion-realtime")
bridge, intake, commerce = fulfillment.bridge, fulfillment.intake, fulfillment.commerce
ROOT, B2B = commerce.ROOT, intake.B2B


def operator(base, user="Administrator"):
    api = ERPNextAPI(base)
    api.login(user, "admin" if user == "Administrator" else "p0-local-only")
    return api


def remove(api, doctype, name):
    api.request("DELETE", api.resource_path(doctype, name))


def channel_order(api, body, key):
    return commerce.expect(api, "POST", f"/channels/{B2B}/orders", 200, payload=body, key=key)["data"]


def native_rows(api, names):
    return {
        doctype: sorted(api.list_docs(doctype, fields, [["voucher_no", "in", names]], 200),
                        key=lambda row: row["name"])
        for doctype, fields in {
            "Stock Ledger Entry": ["name", "voucher_no", "item_code", "warehouse", "actual_qty", "is_cancelled"],
            "GL Entry": ["name", "voucher_no", "account", "debit", "credit", "is_cancelled"],
        }.items()
    }


class Rehearsal:
    def __init__(self, base):
        self.base = base
        self.admin = operator(base)
        self.stock = operator(base, "p0.stock@example.invalid")
        self.manager = operator(base, bridge.MANAGER)
        self.cases = {}
        self.docs = []
        self.user = None
        self.files = []
        self.order = None
        self.external = f"B17-{uuid4().hex}"
        self.scope = {"company": commerce.FIXTURE["company_id"], "warehouse": bridge.MAIN}
        self.query = {"metric": "warehouse.movements", "filters": {**self.scope, "item": bridge.ITEM},
                      "limit": 200}
        self.sub = {"metric": self.query["metric"], "scope": self.scope}
        self.boundary = fulfillment.boundary(self.admin)

    def feed(self, body, status=200):
        return realtime.request(self.stock, realtime.FEED, body, status=status, headers={"Origin": self.base})

    def workflow(self, doc, action, expected):
        assert doc["company"] == self.scope["company"]
        actor = self.manager if doc["doctype"] == "Sales Order" else self.admin
        result = actor.call("frappe.model.workflow.apply_workflow", {"doc": doc, "action": action})
        assert result["docstatus"] == expected, result
        return result

    def submit(self, draft):
        self.docs.append((draft["doctype"], draft["name"]))
        return self.workflow(draft, "Approve", 1)

    def delivery(self, source, qty, *, is_return=False):
        method = ("erpnext.stock.doctype.delivery_note.delivery_note.make_sales_return" if is_return else
                  "erpnext.selling.doctype.sales_order.sales_order.make_delivery_note")
        mapped = self.admin.call(method, {"source_name": source["name"]})
        mapped.pop("name", None)
        line, = mapped["items"]
        line.update(qty=qty, stock_qty=qty * line["conversion_factor"])
        return self.submit(self.manager.insert("Delivery Note", mapped))

    def coordinates(self):
        return self.order, self.docs

    def rehearse(self):
        buyer_name = next(iter(commerce.FIXTURE["customer_accounts"]))
        password = f"{uuid4().hex}b17!"
        self.user = self.admin.insert("User", {"email": buyer_name, "first_name": "Batch 17 Synthetic Buyer",
                                               "user_type": "Website User", "enabled": 1,
                                               "send_welcome_email": 0, "new_password": password})["name"]
        buyer = commerce.login_website(self.base, self.user, password)
        intake.website_token(buyer)
        template = deepcopy(intake.ORDERS[B2B])

        def order_body(external, quantity):
            body = deepcopy(template)
            amount = str(Decimal(body["lines"][0]["unit_price"]) * quantity)
            body.update(external_order_no=external, source_reference=external, total_amount=amount)
            body["lines"][0].update(quantity=str(quantity), line_amount=amount)
            return body

        catalog = commerce.get(buyer, intake.CATALOG)
        body = order_body(self.external, 3)
        receipt = channel_order(buyer, body, self.external)
        assert receipt["issues"] == [] and receipt["initial_state"] == "pending_review", receipt
        assert channel_order(buyer, body, self.external) == receipt
        assert channel_order(buyer, body, self.external + "-replay") == receipt
        self.order = f"/orders/{receipt['order_id']}"
        assert commerce.get(buyer, self.order)["order_state"] == "pending_review"
        self.cases["B2B receipt and replay"] = {"receipt": receipt, "price": catalog["price"],
                                              "same_key": True, "new_delivery_key": True}

        # Both simultaneous applications ask for the entire currently available channel quantity.
        # This preview treats the snapshot as advisory and leaves both requests for human review.
        stock = catalog["availability"]
        max_packs = int(Decimal(stock["max_quantity"]))
        assert max_packs >= 3, stock
        before = fulfillment.boundary(self.admin)
        barrier = Barrier(2)

        def last_stock(index):
            external = f"{self.external}-race-{index}"
            barrier.wait(15)
            return channel_order(buyer, order_body(external, max_packs), external)

        with ThreadPoolExecutor(max_workers=2) as pool:
            competing = list(pool.map(last_stock, range(2)))
        assert len({row["order_id"] for row in competing}) == 2
        assert all(row["initial_state"] == "pending_review" and not row["issues"] for row in competing), competing
        after_race = fulfillment.boundary(self.admin)
        assert after_race == before
        oversize = commerce.get(buyer, f"{intake.CATALOG}?quantity={max_packs + 1}")
        assert oversize["availability"]["status"] == "out_of_stock" and not oversize["orderable"]
        for index, row in enumerate(competing):
            commerce.expect(self.admin, "POST", f"/orders/{row['order_id']}/review", 200,
                            key=f"{self.external}-reject-{index}",
                            payload={"expected_version": 1, "state": "rejected"})
        self.cases["concurrent requests for remaining channel availability"] = {
            "available_packs": max_packs, "requested_packs_each": max_packs,
            "initial_states": [row["initial_state"] for row in competing],
            "review_outcome": "rejected (test cleanup)", "reservation": "none",
            "single_request_above_capacity": oversize["availability"]["status"],
            "native_count_deltas": {key: after_race["counts"][key] - value for key, value in before["counts"].items()},
            "production_gap": "Two requests may compete for the same stock. Native reservation at confirmation was outside this preview.",
        }

        def post(suffix, expected, key, **fields):
            return commerce.expect(self.admin, "POST", f"{self.order}/{suffix}", 200,
                                   key=f"{self.external}-{key}",
                                   payload={"expected_version": expected, **fields})["data"]

        reviewed = commerce.expect(self.manager, "POST", f"{self.order}/review", 200, key=f"{self.external}-review",
                                   payload={"expected_version": 1, "state": "confirmed"})["data"]
        assert commerce.get(buyer, self.order)["order_state"] == "confirmed"
        linked = post("sales-draft", reviewed["version"], "link")
        self.docs.append(("Sales Order", linked["sales_order_id"]))
        assert post("sales-draft", reviewed["version"], "link") == linked
        draft = bridge.verify_draft(self.admin, linked["sales_order_id"], self.external, "Administrator", 3)
        before_submit = fulfillment.boundary(self.admin)
        assert before_submit["bin"] == self.boundary["bin"]
        draft_deltas = {key: before_submit["counts"][key] - count for key, count in self.boundary["counts"].items()}
        assert draft_deltas == {key: int(key == "Sales Order") for key in draft_deltas}, draft_deltas
        self.cases["operator review and native draft"] = {"native_name": draft["name"], "docstatus": 0,
                                                         "counts_delta": draft_deltas, "native_replay": True}

        cursor = self.feed(self.sub)["cursor"]
        baseline_report = reports.http_report(self.stock, self.query)
        self.sales = self.submit(draft)
        for private in (0, 1):
            file = self.admin.insert("File", {"file_name": f"{self.external}-{private}.txt",
                "content": f"Batch 17 synthetic attachment visibility={private}",
                "is_private": private, "attached_to_doctype": "Sales Order", "attached_to_name": draft["name"]})
            self.files.append(file["name"])
        self.cases["operator review and native draft"]["native_workflow"] = self.sales["workflow_state"]
        first = self.delivery(self.sales, 2)
        # No feed request while the first delivery posts. Reconnect from the pre-delivery cursor.
        committed_at = time.monotonic()
        signal = self.feed({**self.sub, "after": cursor, "wait_ms": 0})
        assert signal["state"] == "refresh", signal
        chart = reports.http_report(self.stock, self.query)
        latency = round(time.monotonic() - committed_at, 3)
        assert latency <= 5, latency
        quantities = [Decimal(row["qty"]) for row in chart["rows"] if row["voucher_no"] == first["name"]]
        assert quantities == [Decimal("-100")], quantities
        assert chart["snapshot"]["snapshot_id"] != baseline_report["snapshot"]["snapshot_id"]
        self.cases["resume from disconnected cursor and refresh chart data"] = {
            "delivery": first["name"], "quantity_change_piece": "-100", "signal": signal["state"],
            "post_response_to_report_seconds": latency, "samples": 1, "browser_paint": "verified separately with the same delivery voucher",
        }

        after_first = fulfillment.boundary(self.admin)
        partial = post("fulfillment", reviewed["version"], "partial")
        assert fulfillment.boundary(self.admin) == after_first
        detail = commerce.get(self.admin, f"{self.order}/fulfillment")["snapshot"]
        assert (detail["fulfillment_state"], detail["payment_state"]) == ("partially_shipped", "unpaid")
        second = self.delivery(self.sales, 1)
        returned = self.delivery(first, -1, is_return=True)
        names = {"first": first, "second": second, "return": returned}
        native_before_mock = fulfillment.boundary(self.admin)

        def mock(kind, offset):
            content = fulfillment.MOCK_DATA
            for placeholder, doc in names.items():
                content = content.replace(f"@{placeholder}", doc["name"])
            return {**json.loads(content)[kind], "channel_id": B2B, "external_order_no": self.external,
                    "source_revision": 1, "observed_at": (datetime.now(timezone.utc) +
                                                           timedelta(seconds=offset)).isoformat()}

        diff = post("fulfillment", partial["version"], "differences", mock=mock("differences", 0))
        detail = commerce.get(self.admin, f"{self.order}/fulfillment")["snapshot"]
        differences = sorted(row["code"] for row in detail["differences"])
        assert "PAYMENT_AMOUNT_MISMATCH" in differences and "REFUND_AMOUNT_MISMATCH" in differences
        row, = [row for row in commerce.get(self.admin, "/reconciliation")["orders"]
                if row["order_id"] == receipt["order_id"]]
        assert row["differences"] == detail["differences"]
        settled = post("fulfillment", diff["version"], "settle", mock=mock("settled", 5))
        version = settled["version"]
        for state in ("requested", "approved", "closed"):
            version = post("aftersales", version, state, state=state, reason_code="PARTIAL_RETURN_CHECK")["version"]
        detail = commerce.get(self.admin, f"{self.order}/fulfillment")
        snapshot = detail["snapshot"]
        assert detail["aftersales_state"] == "closed"
        assert (snapshot["fulfillment_state"], snapshot["payment_state"], snapshot["reconciliation_state"]) == (
            "shipped", "partially_refunded", "settled")
        assert snapshot["differences"] == []
        assert (snapshot["lines"][0]["shipped"], snapshot["lines"][0]["returned"]) == ("150", "50")
        native_after_mock = fulfillment.boundary(self.admin)
        assert native_before_mock == native_after_mock
        self.cases["native fulfillment, simulated settlement, manual aftersales"] = {
            "native_docs": dict(zip(names, (first["name"], second["name"], returned["name"]))),
            "posted_stock_pieces": {first["name"]: "-100", second["name"]: "-50", returned["name"]: "50"},
            "payment_and_refund": "simulated only", "initial_differences": differences,
            "reconciled_differences": snapshot["differences"], "after_sales": detail["aftersales_state"],
            "native_count_deltas": {key: native_after_mock["counts"][key] - value
                                    for key, value in native_before_mock["counts"].items()},
        }

        final = reports.http_report(self.stock, self.query)
        old = {"metric": self.query["metric"], "snapshot_id": final["snapshot"]["snapshot_id"]}
        exported = reports.http_report(self.stock, {**old, "operation": "export"})["rows"]
        expected_rows = self.cases["native fulfillment, simulated settlement, manual aftersales"]["posted_stock_pieces"]
        assert {row["voucher_no"]: Decimal(row["qty"]) for row in exported if row["voucher_no"] in expected_rows} == {
            name: Decimal(qty) for name, qty in expected_rows.items()
        }
        grant = self.admin.insert("User Permission", {
            "user": "p0.stock@example.invalid", "allow": "Warehouse", "for_value": bridge.SECONDARY,
            "apply_to_all_doctypes": 1, "hide_descendants": 1,
        })["name"]
        try:
            for operation in ("summary", "drill", "export"):
                denied = reports.http_report(self.stock, {**old, "operation": operation}, 403)
                assert denied["status"] == "no_permission" and denied["rows"] == []
            self.feed({**self.sub, "after": signal["cursor"], "wait_ms": 0}, 403)
        finally:
            remove(self.admin, "User Permission", grant)
        rebuilt = reports.http_report(self.stock, self.query)
        assert rebuilt["rows"] == final["rows"] and rebuilt["value"] == final["value"]
        assert rebuilt["snapshot"]["snapshot_id"] != final["snapshot"]["snapshot_id"]
        self.cases["cached scope revoked and fresh projection rebuilt"] = {
            "denied_http": 403, "surfaces": ["summary", "drill", "export", "realtime_cursor"],
            "rebuild_differences": [], "row_count": len(rebuilt["rows"]),
        }

    def cleanup(self):
        for name in self.files:
            remove(self.admin, "File", name)
        for doctype, name in reversed(list(dict.fromkeys(self.docs))):
            doc = self.admin.get_doc(doctype, name)
            if doc["docstatus"] == 1:
                self.workflow(doc, "Reject", 2)
            elif doc["docstatus"] == 0:
                remove(self.admin, doctype, name)
        projection = None
        if "native fulfillment, simulated settlement, manual aftersales" in self.cases:
            route = f"{self.order}/fulfillment"
            previous = commerce.get(self.admin, route)
            commerce.expect(self.admin, "POST", route, 200, key=f"{self.external}-cleanup",
                            payload={"expected_version": previous["version"]})
            projection = commerce.get(self.admin, route)["snapshot"]["fulfillment_state"]
            assert projection == "cancelled"
        if self.user:
            remove(self.admin, "User", self.user)
        after = fulfillment.boundary(self.admin)
        assert after["bin"] == self.boundary["bin"], (after["bin"], self.boundary["bin"])
        return {"bin_restored": True, "temporary_attachments_removed": len(self.files), "temporary_buyer_removed": bool(self.user),
                "document_count_deltas": {key: value - self.boundary["counts"][key]
                                          for key, value in after["counts"].items()},
                "projected_state_after_cleanup": projection, "synthetic_order_audit_retained": bool(self.order)}


def readback(base, order, docs, query):
    admin, stock = operator(base), operator(base, "p0.stock@example.invalid")
    summary = reports.http_report(stock, query)
    native = []
    for doctype, name in dict.fromkeys(map(tuple, docs)):
        doc = admin.get_doc(doctype, name)
        native.append({key: doc.get(key) for key in
                       ("doctype", "name", "docstatus", "workflow_state", "modified_by", "customer", "company", "po_no", "return_against", "grand_total")})
    names = [doc["name"] for doc in native]
    sales_name = next(doc["name"] for doc in native if doc["doctype"] == "Sales Order")
    files = sorted(admin.list_docs("File", ["name", "file_url", "is_private"], [
        ["attached_to_doctype", "=", "Sales Order"], ["attached_to_name", "=", sales_name],
    ]), key=lambda row: row["is_private"])
    assert [file["is_private"] for file in files] == [0, 1]
    for file in files:
        private = file["is_private"]
        assert file["file_url"].startswith("/private/files/" if private else "/files/")
        with admin.opener.open(base + file["file_url"], timeout=30) as response:
            assert response.read().decode() == f"Batch 17 synthetic attachment visibility={private}"
    return {"native_documents": native, "native_attachments": files, "boundary": fulfillment.boundary(admin),
            "native_ledgers": native_rows(admin, names), "order": commerce.get(admin, order),
            "fulfillment": commerce.get(admin, f"{order}/fulfillment"),
            "chart_rows": [row for row in summary["rows"] if row["voucher_no"] in names],
            "chart_value": summary["value"]}
