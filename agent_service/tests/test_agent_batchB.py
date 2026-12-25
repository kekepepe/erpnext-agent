"""v2.1 Batch B acceptance tests. No remote site, model or production credentials."""

import json
import threading
from contextlib import contextmanager
from decimal import Decimal
from io import BytesIO

import openpyxl
import pdfplumber
import pytest
from fastapi.testclient import TestClient

from agent_service.app.agent.registry import B_INPUTS
from agent_service.app.agent.sessions import Sessions, now_iso
from agent_service.app.agent.tools_a import Toolbox
from agent_service.app.auth import reset_current_actor_context, set_current_actor_context
from agent_service.app.config import Settings
from agent_service.app.erp.erpnext import ErpNextBusinessApiAdapter
from agent_service.app.erp.port import ErpAdapterError
from agent_service.app.main import create_app

ROOT = "/api/v2/agent"
SALES = {"X-Operator": "sales", "X-Role": "sales_clerk"}
ADMIN = {"X-Operator": "owner", "X-Role": "director"}
BUYER = {"X-Operator": "buyer", "X-Role": "purchase_clerk"}
OTHER = {**SALES, "X-Operator": "another"}
B1 = "核对客户 A 未发货品和一号仓可用库存，导出缺口"
EXAMPLE = "核对客户 A 的欠货和已发批次，查一号仓能补多少，导出缺口"


@pytest.fixture
def client(tmp_path):
    cfg = Settings(tmp_path, tmp_path / "data.db", tmp_path / "exports", tmp_path / ".key",
                   "synthetic", "http://erp.invalid", "", "", "", ("*",))
    cfg.export_dir.mkdir()
    return TestClient(create_app(settings=cfg), headers=SALES)


def data(response):
    assert response.status_code == 200, response.text
    return response.json()["data"]


def session(client, headers=SALES):
    return ROOT + "/sessions/" + data(client.post(ROOT + "/sessions", json={}, headers=headers))["sessionId"]


def ask(client, url, message=B1):
    return data(client.post(url + "/runs?wait=1", json={"message": message}))


def policy(client, **values):
    return data(client.put(ROOT + "/permissions/policy/sales_clerk", headers=ADMIN, json=values))


@contextmanager
def toolbox(client, url, headers=SALES):
    state = client.app.state
    actor = state.auth_resolver.resolve(x_operator=headers["X-Operator"], x_role=headers["X-Role"],
                                        x_warehouses=headers.get("X-Warehouses"))
    token = set_current_actor_context(actor)
    try:
        store = Sessions(state.store, state.erp, state.auth_resolver, state.settings.erpnext_base_url)
        yield Toolbox(store, store.get(url.split("/")[-1]), "offline", B1)
    finally:
        reset_current_actor_context(token)


def starts(run):
    return [e for e in run["events"] if e["type"] == "tool_started"]


def verify_book(client, run):
    result = run["workingResult"]
    artifact, = run["exports"]
    assert artifact["resultRef"] == result["resultRef"] and artifact["coverage"] == result["coverage"]
    response = client.get(artifact["downloadUrl"])
    assert response.status_code == 200 and "attachment" in response.headers["content-disposition"]
    sheet = openpyxl.load_workbook(BytesIO(response.content), data_only=False).active
    assert sheet["A1"].value == result["title"]
    assert result["sourceLabel"] in sheet["A2"].value
    assert result["coverage"] in sheet["A3"].value
    assert result["asOf"] in sheet["A4"].value
    assert [c.value for c in sheet[5]] == [c["label"] for c in result["columns"]]
    assert sheet.max_row - 5 == len(result["rows"]) == artifact["rowCount"]
    assert "costPrice" not in str(list(sheet.values)) and "minimumSale" not in str(list(sheet.values))
    for cells, row in zip(sheet.iter_rows(min_row=6), result["rows"], strict=True):
        for cell, col in zip(cells, result["columns"], strict=True):
            v = row[col["key"]]
            assert str(cell.value) == ("、".join(v) if isinstance(v, list) else str(v))
            if col["key"] in {"demandQty", "shortageQty", "fulfillableQty"}:
                assert cell.data_type == "n"
            assert cell.data_type != "f"


@pytest.mark.parametrize("model", [False, True])
def test_b1_parallel_shared_inventory_and_strict_followup(client, model, monkeypatch):
    state = client.app.state
    barrier = threading.Barrier(2)
    seen = []
    for key in ("get_stock", "get_shipments"):
        method = getattr(state.erp, key)

        def sync(original=method, **kwargs):
            barrier.wait(timeout=3)
            return original(**kwargs)

        monkeypatch.setattr(state.erp, key, sync)
    if model:
        data(client.post("/api/v1/models/providers", json={
            "name": "fixture", "providerType": "deepseek", "protocol": "openai",
            "baseUrl": "https://api.deepseek.com/v1", "modelId": "deepseek-chat",
            "apiKey": "sk-offline-fixture-123", "isActive": True}))

        def model_reply(**params):
            names = [tool["toolId"] for tool in params["tools"]]
            seen.extend(names)
            return {"toolCalls": [{"id": name, "name": name, "arguments": {}} for name in names]}

        monkeypatch.setattr(state.gateway, "complete_with_tools", model_reply)
    url = session(client)
    first = ask(client, url, EXAMPLE if model else B1)
    assert first["status"] == "completed" and first["timing"]["toolCallCount"] == 5
    calls = starts(first)
    names = [e["payload"]["toolId"] for e in calls]
    assert names[0] == "get_backorders"
    assert set(names[1:3]) == {"get_stock", "get_shipments"}
    assert names[3:] == ["calculate_shortage", "export_file"]
    assert calls[1]["parallelGroupId"] and calls[1]["parallelGroupId"] == calls[2]["parallelGroupId"]
    if model:
        assert set(seen) == set(names) and first["executionMode"] == "llm"
    result = first["workingResult"]
    assert result["kind"] == "shortage" and result["complete"] and result["summary"]["shortageCount"] == 3
    assert first["events"][-1]["payload"]["exports"] == first["exports"]
    assert all(r["warehouse"] == "一号仓" for r in result["rows"])
    bolt = next(r for r in result["rows"] if r["sku"] == "HW-BOLT-M8X30")
    assert len(bolt["sourceOrderIds"]) == len(bolt["sourceRowIds"]) == 2
    assert [bolt[k] for k in ("demandQty", "availableQty", "fulfillableQty", "shortageQty")] == ["80", "70", "70", "10"]
    assert data(client.get(url + "/results/" + result["resultRef"])) == result
    verify_book(client, first)
    second = ask(client, url, "只保留缺口超过 10 件的")
    assert [e["payload"]["toolId"] for e in starts(second)] == ["filter_rows", "export_file"]
    assert second["workingResult"]["references"] == [result["resultRef"]]
    assert [r["shortageQty"] for r in second["workingResult"]["rows"]] == ["25"]
    assert second["workingResult"]["rows"][0] == result["rows"][1]
    assert len(data(client.get(url))["exports"]) == 2
    verify_book(client, second)
    assert not state.erp._orders and not state.erp._quotations and not state.store.list_sku_aliases()


def test_stock_unavailable_delivers_demand_without_invented_shortage(client, monkeypatch):
    monkeypatch.setattr(client.app.state.erp, "get_stock", lambda **kw: {"status": "unavailable"})
    run = ask(client, session(client))
    assert run["status"] == "partial" and run["events"][-1]["type"] == "run_partial"
    assert "库存" in run["reply"] and "不可用" in run["reply"] and "一号仓" in run["reply"]
    assert run["workingResult"]["kind"] == "backorders" and len(run["workingResult"]["rows"]) == 5
    assert not run["exports"] and "shortageQty" not in str(run["workingResult"])
    assert all(r["toolId"] != "calculate_shortage" for r in run["results"])


def test_missing_bin_is_pending_and_both_warehouses_reconcile(client, monkeypatch):
    erp = client.app.state.erp
    old = erp.get_stock
    rows = old(operator="sales", role="sales_clerk")["rows"]
    for product in erp._products:
        bins = [r for r in rows if r["sku"] == product["id"]]
        assert {r["warehouse"] for r in bins} == {"一号仓", "二号仓"}
        assert sum(Decimal(r["actualQty"]) for r in bins) == Decimal(product["stockQty"])
        for r in bins:
            assert Decimal(r["actualAvailableQty"]) == Decimal(r["actualQty"]) - Decimal(r["reservedQty"])
            assert Decimal(r["projectedAvailableQty"]) == Decimal(r["actualAvailableQty"]) + Decimal(r["inTransitQty"])

    def incomplete(**kwargs):
        snap = old(**kwargs)
        snap["rows"][0]["freeAvailableQty"] = None
        snap["rows"][0]["actualAvailableQty"] = None
        return snap

    monkeypatch.setattr(erp, "get_stock", incomplete)
    run = ask(client, session(client))
    assert run["status"] == "partial"
    row, = run["workingResult"]["pendingRows"]
    assert row["sku"] == "HW-BOLT-M8X30" and "shortageQty" not in row
    assert all(r["sku"] != row["sku"] for r in run["workingResult"]["rows"])


def test_access_download_pdf_revoke_and_ref_projection(client):
    url = session(client)
    run = ask(client, url)
    artifact, = run["exports"]
    link = artifact["downloadUrl"]
    ref = artifact["resultRef"]
    path = url + "/results/" + ref
    assert client.get(path, headers=OTHER).status_code == client.get(link, headers=OTHER).status_code == 403
    assert client.get(link, headers=ADMIN).status_code == 403
    assert client.get(session(client) + "/results/" + ref).status_code == 403
    pdf = ask(client, url, "导出 PDF")["exports"][0]
    content = client.get(pdf["downloadUrl"])
    assert content.headers["content-type"] == "application/pdf"
    with pdfplumber.open(BytesIO(content.content)) as book:
        assert "HW-NUT-M8" in book.pages[0].extract_text()
    record = client.app.state.store.result_export(artifact["exportId"])
    scope = record["scope"]
    assert scope["ownerOperator"] == "sales" and scope["sessionId"] == run["sessionId"]
    assert scope["resultRef"] == ref and "policyVersion" in scope
    policy(client, canExport=False)
    assert client.get(link).status_code == client.get(pdf["downloadUrl"]).status_code == 403
    assert client.post(url + "/runs", json={"message": "导出缺口超过 10 件的"}).status_code == 403
    policy(client, blockedFields=["productName"])
    projected = data(client.get(path))
    assert "productName" not in str(projected) and not projected["exports"]


def test_scopes_pagination_and_forbidden_sales_documents(client):
    buyer = session(client, BUYER)
    assert client.post(buyer + "/runs", headers=BUYER, json={"message": "查询报价单"}).status_code == 403
    restricted = {**SALES, "X-Warehouses": "W1"}
    # Actual warehouse restrictions are also exercised through the administrator policy.
    assert client.post(session(client, restricted) + "/runs", headers=restricted, json={"message": B1}).status_code == 403
    policy(client, allowedWarehouses=["一号仓"], blockedFields=["productName"])
    url = session(client)
    with toolbox(client, url) as box:
        rows = box.invoke("get_stock", {"warehouses": ["一号仓", "二号仓"]})["data"]["rows"]
        assert rows and all(r["warehouse"] == "一号仓" for r in rows)
        assert all(key not in str(rows) for key in ("costPrice", "minimumSale", "productName"))
        for name in B_INPUTS:
            with pytest.raises(ErpAdapterError) as err:
                box.authorize(name, {"unrecognized": True})
            assert err.value.status_code == (403 if name == "run_analysis_sandbox" else 422)
        for i in range(107):
            box.repo.erp._quotations[str(i)] = {"id": f"Q-{i:03}", "companyId": box.session["companyId"],
                "customerId": "CUST-A", "status": "draft", "lines": [{"warehouse": "一号仓"}],
                "grandTotal": "10", "currency": "CNY", "transactionDate": "2026-12-20", "costPrice": "hidden"}
        first = box.invoke("search_documents", {"docType": "quotation", "pageSize": 100})["data"]
        second = box.invoke("search_documents", {"docType": "quotation", "pageSize": 100, "page": 2})["data"]
        assert first["total"] == 107 and first["hasMore"] and not first["complete"]
        assert len(second["rows"]) == 7 and not second["hasMore"] and not second["complete"]
        assert "costPrice" not in str(first)
    assert client.post(url + "/runs", json={"message": "查二号仓库存"}).status_code == 403


def test_filter_operations_group_units_and_duplicate_keys(client):
    with toolbox(client, session(client)) as box:
        demand = box.invoke("get_backorders", {})["data"]
        ref = demand["resultRef"]
        for op, value, count in [("gt", "30", 2), ("gte", 30, 4), ("lt", "30", 1), ("lte", 30, 3),
                                 ("eq", "30.0", 2), ("ne", "30", 3), ("in", [20, 30], 3)]:
            filtered = box.invoke("filter_rows", {"resultRef": ref, "field": "demandQty", "op": op,
                                                 "value": value, "sortBy": "demandQty", "sortDir": "desc"})["data"]
            assert len(filtered["rows"]) == count
            amounts = [Decimal(r["demandQty"]) for r in filtered["rows"]]
            assert amounts == sorted(amounts, reverse=True)
        bolts = box.invoke("filter_rows", {"resultRef": ref, "field": "sku", "op": "contains", "value": "BOLT"})
        assert len(bolts["data"]["rows"]) == 2
        summary = box.invoke("summarize_rows", {"resultRef": ref, "metrics": ["demandQty"]})["data"]
        assert {r["uom"]: r["demandQty"] for r in summary["totals"]} == {"件": "205", "支": "20", "把": "30"}
        for expression in ("costPrice", "quantity*rate", "__dict__"):
            with pytest.raises(ErpAdapterError):
                box.invoke("summarize_rows", {"resultRef": ref, "metrics": [expression]})
        diff = box.invoke("compare_rows", {"leftRef": ref, "rightRef": bolts["resultRef"], "keys": ["sku"]})["data"]
        assert len(diff["unmatchedRows"]) == 4 and not diff["modified"] and len(diff["removed"]) == 3
        assert all(r["sku"] == "HW-BOLT-M8X30" for r in diff["unmatchedRows"])
        assert box.invoke("lookup_tracking", {"trackingNo": "absent"})["status"] == "empty"


def test_alerts_read_only_and_sensitive_cells(client):
    store = client.app.state.store
    store.upsert_alert_by_fingerprint(alert_id="A1", fingerprint="fixture", category="order_sla",
        severity="warning", title="已超期", message="restricted", target_role="sales_clerk", entity_type="order",
        entity_id="=1+1", payload={"costPrice": "private"}, now_iso=now_iso())
    before = store.list_alerts()
    run = ask(client, session(client), "读取已有预警并导出")
    assert store.list_alerts() == before
    assert len(run["workingResult"]["rows"]) == 1
    assert "private" not in json.dumps(run)
    verify_book(client, run)


def test_erp_session_only_no_fallback(client, monkeypatch):
    erp = ErpNextBusinessApiAdapter("http://erp.invalid", "shared", "secret")
    with pytest.raises(ErpAdapterError) as err:
        erp.get_stock(**{"operator": "sales", "role": "sales_clerk"})
    assert err.value.status_code == 401
    actor = client.app.state.auth_resolver.resolve(x_operator="sales", x_role="sales_clerk")
    actor.update(authMode="erpnext_session", _cookieHeader="sid=mock-session")
    token = set_current_actor_context(actor)
    paths = []

    def read(method, path):
        assert method == "GET" and erp._headers()["Cookie"] == "sid=mock-session"
        assert "Authorization" not in erp._headers()
        paths.append(path)
        return {"rows": [], "items": []}

    try:
        monkeypatch.setattr(erp, "_request", read)
        for method in (erp.search_documents, erp.get_stock, erp.get_backorders, erp.get_shipments):
            method(operator="sales", role="sales_clerk", companyId="C1")
        assert paths == [k + "?companyId=C1" for k in ("documents", "stock", "backorders", "shipments")]
        monkeypatch.setattr(erp, "_request", lambda *args: {})
        with pytest.raises(ErpAdapterError) as err:
            erp.get_stock(operator="sales", role="sales_clerk")
        assert err.value.status_code == 502
    finally:
        reset_current_actor_context(token)


def test_ledger_only_matching_company_batch_and_tracking_without_writes(client):
    store = client.app.state.store
    oid = "SAL-ORD-TEST"
    store.save_order_record({"id": oid, "erpOrderId": oid, "orderType": "sales_order", "partnerId": "CUST-A",
        "partnerName": "客户A", "createdBy": "sales", "status": "approved",
        "payload": {"companyId": client.app.state.erp.default_company_id,
                    "lines": [{"productId": "HW-NUT-M8", "warehouse": "一号仓"}]}})
    store.upsert_backorder({"id": "BO-X", "salesOrderId": oid, "customerId": "CUST-A", "customerName": "客户A",
        "orderDate": "2026-12-20", "productId": "HW-NUT-M8", "productName": "螺母",
        "orderedQty": "25", "shippedQty": "5", "backorderQty": "20"})
    store.save_shipment({"id": "SHP-X", "salesOrderId": oid, "shipDate": "2026-12-21", "operator": "sales",
        "items": [{"productId": "HW-NUT-M8", "shipQty": "5", "warehouse": "一号仓"}],
        "packingListXlsxPath": "/not-a-public-path"})
    store.add_parcel({"id": "PK-X", "salesOrderId": oid, "shipmentId": "SHP-X",
                      "trackingNo": "TRACK-01", "carrierName": "演练快递"})
    before = store.list_parcels()
    with toolbox(client, session(client)) as box:
        demand = box.invoke("get_backorders", {"salesOrderId": oid})
        assert demand["source"] == "assistant_ledger" and demand["data"]["rows"][0]["demandQty"] == "20"
        batch = box.invoke("get_shipments", {"salesOrderId": oid})
        assert "/not-a-public-path" not in str(batch)
        row, = batch["data"]["rows"]
        assert row["packingListRef"] == "SHP-X" and row["trackingNo"] == ["TRACK-01"] and row["shippedQty"] == "5"
        for params in ({"trackingNo": "TRACK-01"}, {"salesOrderId": oid}):
            result = box.invoke("lookup_tracking", params)
            assert result["data"]["rows"][0]["shipmentId"] == "SHP-X"
    assert before == store.list_parcels()


def test_cross_turn_summary_compare_and_currency_groups(client):
    url = session(client)
    ask(client, url)
    ask(client, url, "只保留缺口超过 10 件的")
    compared = ask(client, url, "对比上两份表")
    assert compared["workingResult"]["kind"] == "comparison"
    assert len(compared["workingResult"]["removed"]) == 3
    ask(client, url, "查一号仓库存")
    summarized = ask(client, url, "按仓汇总")
    assert summarized["workingResult"]["kind"] == "summary"
    assert len(summarized["workingResult"]["totals"]) == 3
    with toolbox(client, url) as box:
        for i, currency in enumerate(("CNY", "USD", "USD")):
            box.repo.erp._quotations[str(i)] = {"id": f"Q-{i}", "companyId": box.session["companyId"],
                "customerId": "CUST-A", "status": "draft", "grandTotal": "12.50", "currency": currency}
        docs = box.invoke("search_documents", {"docType": "quotation"})
        totals = box.invoke("summarize_rows", {"resultRef": docs["resultRef"], "metrics": ["grandTotal"]})
        assert {r["currency"]: r["grandTotal"] for r in totals["data"]["totals"]} == {"CNY": "12.5", "USD": "25"}


def test_analytics_session_cookie_and_csrf(client, monkeypatch):
    adapter = ErpNextBusinessApiAdapter("http://erp.invalid", "unused", "unused")
    with pytest.raises(ErpAdapterError) as err:
        adapter.query_analytics(operator="sales", role="sales_clerk", payload={})
    assert err.value.status_code == 401
    actor = client.app.state.auth_resolver.resolve(x_operator="sales", x_role="sales_clerk")
    actor.update(authMode="erpnext_session", _cookieHeader="sid=fixture", _csrfToken="fixture-token")
    token = set_current_actor_context(actor)

    def read(method, path, *, payload):
        assert (method, path, payload) == ("POST", "analytics-query", {"doctype": "Sales Invoice"})
        headers = adapter._headers(method=method)
        assert headers["Cookie"] == "sid=fixture" and headers["X-Frappe-CSRF-Token"] == "fixture-token"
        assert "Authorization" not in headers
        return {"source": "erpnext", "rows": []}

    try:
        monkeypatch.setattr(adapter, "_request", read)
        adapter.query_analytics(operator="sales", role="sales_clerk", payload={"doctype": "Sales Invoice"})
    finally:
        reset_current_actor_context(token)


def test_analytics_scope_and_sandbox_opt_in(client):
    policy(client, allowedWarehouses=["一号仓"], blockedFields=["productName"])
    url = session(client)
    with toolbox(client, url) as box:
        for query in ({"doctype": "User"}, {"doctype": "Sessions"}, {"doctype": "Purchase Order"},
                      {"mode": "report", "reportName": "Users"}, {"doctype": "Bin", "warehouse": "二号仓"}):
            with pytest.raises(ErpAdapterError) as err:
                box.invoke("query_erp_report", query)
            assert err.value.status_code == 403
        result = box.invoke("query_erp_report", {"mode": "report", "reportName": "Stock Balance", "limit": 1})
        data = result["data"]
        assert data["kind"] == "analytics" and data["source"] == "synthetic" and not data["complete"]
        assert len(data["rows"]) == 1 and data["rows"][0]["warehouse"] == "一号仓"
        args = {"resultRefs": [data["resultRef"]], "code": "result=[{'masked':'productName' not in rows[0]}]"}
        with pytest.raises(ErpAdapterError) as err:
            box.invoke("run_analysis_sandbox", args)
        assert err.value.status_code == 403
    policy(client, toolOverrides={"run_analysis_sandbox": True})
    with toolbox(client, url) as box:
        calc = box.invoke("run_analysis_sandbox", args)["data"]
        assert calc["rows"][0]["masked"] and not calc["complete"] and calc["warnings"]
        assert calc["inputSources"][0]["asOf"] == data["asOf"]
    with toolbox(client, session(client)) as other:
        with pytest.raises(ErpAdapterError) as err:
            other.invoke("run_analysis_sandbox", args)
        assert err.value.status_code == 403
    policy(client, toolOverrides={"run_analysis_sandbox": False})
    with pytest.raises(ErpAdapterError) as err:
        with toolbox(client, url) as box:
            box.invoke("run_analysis_sandbox", args)
    assert err.value.status_code == 403


@pytest.mark.parametrize("doctype", ["Purchase Invoice", "Sales Invoice"])
def test_cr012_invoice_summary_nets_submitted_returns_once(client, doctype):
    with toolbox(client, session(client, ADMIN), ADMIN) as box:
        erp = box.repo.erp
        for name, status, amount in (("INV", 1, "100.25"), ("RET", 1, "-25.25"), ("DRAFT", 0, "-10.00")):
            erp._orders[name] = dict(orderType=doctype.lower().replace(" ", "_"), companyId=erp.default_company_id,
                                     id=name, docstatus=status, grandTotal=amount, currency="CNY", isReturn=name != "INV")
        invoices = box.invoke("query_erp_report", {"doctype": doctype})
        assert {r["docId"]: r["isReturn"] for r in invoices["data"]["rows"]} == {"INV": False, "RET": True}
        summary = box.invoke("summarize_rows", {"resultRef": invoices["resultRef"], "metrics": ["grandTotal"]})
        total, = summary["data"]["totals"]
        assert (total["currency"], total["count"], total["grandTotal"]) == ("CNY", 2, "75")
        ordinary = box.invoke("query_erp_report", {"doctype": doctype, "includeReturns": False})
        assert [r["docId"] for r in ordinary["data"]["rows"]] == ["INV"]


def test_two_period_sandbox_and_excel(client):
    client.headers.update(ADMIN)
    url = session(client, ADMIN)
    with toolbox(client, url, ADMIN) as box:
        erp = box.repo.erp
        for i, (year, value) in enumerate([(2025, "100.00"), (2026, "150.00"), (2026, "-15.00")]):
            erp._orders[str(i)] = dict(orderType="sales_invoice", companyId=erp.default_company_id, id=str(i),
                                       partnerId="CUST-A", docstatus=1, transactionDate=f"{year}-05-01",
                                       grandTotal=value, currency="CNY", isReturn=value.startswith("-"))
        refs = [box.invoke("query_erp_report", {"doctype": "Sales Invoice", "dateFrom": f"{year}-01-01",
                "dateTo": f"{year}-12-31"})["resultRef"] for year in (2025, 2026)]
        out = box.invoke("run_analysis_sandbox", {"resultRefs": refs, "code": """
prior = sum(Decimal(row['grandTotal']) for row in rows)
sales = sum(Decimal(row['grandTotal']) for row in datasets['ds2'] if not row['isReturn'])
refunds = -sum(Decimal(row['grandTotal']) for row in datasets['ds2'] if row['isReturn'])
net = sales - refunds
result = {'title':'两年对比','rows':[{'同比':(net-prior)/prior,'退货率':refunds/sales}],
          'summary':{'净销售':net}}
"""})["data"]
        assert out["kind"] == "sandbox_analysis" and out["references"] == refs and out["resultRef"] not in refs
        assert out["rows"][0]["同比"] == "0.35" and out["rows"][0]["退货率"] == "0.1"
        assert out["summary"]["净销售"] == "135.00" and out["source"] == "merged"
        box.invoke("export_file", {"resultRef": out["resultRef"], "format": "xlsx"})
        verify_book(client, {"workingResult": box.working_result, "exports": box.exports})


@pytest.mark.parametrize("code", [
    "import os", "import socket", "import subprocess", "import sqlite3", "from os import environ",
    "open('/etc/passwd')", "rows.__class__.__subclasses__()", "getattr(rows, 'get')", "globals()",
    "result = [{'val':float('nan')}]", "result=[{'val':Decimal('Infinity')}]", "result = [{}]*501",
    "rows[0]['a']=1; result=[]", "datasets.clear(); result=[]", "result = [{'nested':{}}]",
])
def test_sandbox_rejects_unsafe_code_and_results(code):
    from agent_service.app.agent.sandbox_calc import analyze
    with pytest.raises(ValueError):
        analyze(code, {"fixture": [{"a": 2}]})


def test_sandbox_hard_deadline():
    from agent_service.app.agent.sandbox_calc import analyze
    import time

    start = time.monotonic()
    with pytest.raises(ValueError, match="3 秒"):
        analyze("while True: pass", {"fixture": []})
    assert time.monotonic() - start < 3.5


def test_inventory_control_stock_contract(client, monkeypatch):
    from agent_service.app.agent.tools_b import LABELS, NUMERIC, STOCK, hidden_columns

    controls = {"reservedStockQty", "unsettledOutQty", "unsettledInQty", "freeAvailableQty"}
    assert controls <= STOCK and controls | {"taxInclusiveRate", "amount"} <= NUMERIC
    assert LABELS["shortName"] == "简名" and LABELS["impaCode"] == "IMPA码"
    assert controls | {"amount"} <= hidden_columns({"actualQty"})
    assert {"taxInclusiveRate", "amount"} <= hidden_columns({"salesPrice"})
    rows = client.app.state.erp.get_stock(operator="sales", role="sales_clerk")["rows"]
    for row in rows:
        assert row["impaCode"] and row["shortName"]
        assert Decimal(row["freeAvailableQty"]) == max(0, Decimal(row["actualQty"]) - Decimal(row["reservedStockQty"]))
        assert Decimal(row["amount"]) == Decimal(row["actualQty"]) * Decimal(row["taxInclusiveRate"])
    live = ErpNextBusinessApiAdapter("http://erp.invalid", "", "")
    monkeypatch.setattr(live, "_session_query", lambda *args: {"rows": [dict(rows[0]), {"sku": "old"}]})
    current, older = live.get_stock(operator="sales", role="sales_clerk")["rows"]
    assert current == rows[0]
    assert all(older[key] is None for key in controls)
