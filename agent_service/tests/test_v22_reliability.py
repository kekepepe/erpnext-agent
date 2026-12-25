"""v2.2 reliability checks using isolated synthetic records and ERP-shaped snapshots."""

from unittest.mock import MagicMock

import pytest

from agent_service.app.agent.tools_b import calculate_shortage, table
from agent_service.app.erp.erpnext import ErpNextBusinessApiAdapter
from agent_service.app.workflows import alert_engine, order_flow, quotation_flow
from agent_service.app.workflows.approval_engine import build_approval_analysis
from agent_service.tests.test_agent_batchB import ADMIN, BUYER, SALES, client, data, session, toolbox


def shortage(lines, warehouse="", free="2", legacy="0", source="erpnext"):
    demand = table("backorders", "订单", lines, source, "测试", resultRef="d")
    stock = table("stock", "库存", [dict(sku="X", stockUom="件", warehouse=warehouse or "W",
                                       actualQty="10", reservedStockQty="8", freeAvailableQty=free,
                                       actualAvailableQty=legacy)], source, "测试", resultRef="s")
    return calculate_shortage(demand, stock, warehouse)


A = dict(rowId="a", salesOrderId="A", sku="X", uom="件", warehouse="W", demandQty="8", ownLockedQty="8")
B = dict(A, rowId="b", salesOrderId="B", demandQty="5", ownLockedQty="0")


@pytest.mark.parametrize("lines,warehouse,expected", [
    ([A], "", ["8", "8", "0", "2", "10", "8", "0", "2"]),
    ([B], "", ["5", "0", "5", "2", "2", "2", "3", "0"]),
    ([A, B], "", ["13", "8", "5", "2", "10", "10", "3", "0"]),
    ([dict(A, ownLockedQty="10"), B], "", ["13", "8", "5", "2", "10", "10", "3", "0"]),
    ([dict(A, ownLockedQty="5")], "", ["8", "5", "3", "2", "7", "7", "1", "0"]),
    ([A], "W2", ["8", "0", "8", "2", "2", "2", "6", "0"]),
])
def test_lock_credit_and_single_free_pool(lines, warehouse, expected):
    row, = shortage(lines, warehouse)["rows"]
    assert [row[k] for k in ("demandQty", "ownLockedQty", "unreservedDemandQty", "freeAvailableQty",
                             "availableQty", "fulfillableQty", "shortageQty", "remainingFreeAfterFill")] == expected


def test_unknown_live_ownership_and_old_sites(monkeypatch):
    old = A.copy()
    del old["ownLockedQty"]
    adapter = ErpNextBusinessApiAdapter("http://erp.invalid", "", "")
    monkeypatch.setattr(adapter, "_session_query", lambda *args: {"rows": [old.copy()], "complete": True})
    snapshot = adapter.get_backorders(operator="sales", role="sales_clerk")
    assert not snapshot["complete"]
    assert all(snapshot["rows"][0][k] is None for k in ("salesOrderLineId", "ownLockedQty", "unreservedDemandQty"))
    for line in (old, snapshot["rows"][0]):
        result = shortage([line])
        assert not result["rows"] and not result["complete"]
        assert result["pendingRows"][0]["reason"] == "本单锁仓归属待核实，未估算缺口"
    assert shortage([A], free=None, legacy=None)["pendingRows"]
    assert shortage([old], free=None, legacy="3", source="synthetic")["rows"][0]["shortageQty"] == "5"


def test_tools_pass_through_lock_fields_and_zero_restock(client, monkeypatch):
    erp = client.app.state.erp
    old_demand, old_stock = erp.get_backorders, erp.get_stock

    def demand(**kwargs):
        snap = old_demand(**kwargs)
        snap["rows"][0].update(demandQty="8", ownLockedQty="8", unreservedDemandQty="0")
        return snap

    def stock(**kwargs):
        snap = old_stock(**kwargs)
        snap["rows"][0].update(actualQty="10", reservedStockQty="8", freeAvailableQty="2", actualAvailableQty="0")
        return snap

    monkeypatch.setattr(erp, "get_backorders", demand)
    monkeypatch.setattr(erp, "get_stock", stock)
    with toolbox(client, session(client, ADMIN), ADMIN) as box:
        d = box.invoke("get_backorders", {"salesOrderId": "SO-A-001"})["data"]
        s = box.invoke("get_stock", {"warehouses": ["一号仓"]})["data"]
        assert d["rows"][0]["salesOrderLineId"] and d["rows"][0]["ownLockedQty"] == "8"
        result = box.invoke("calculate_shortage", {"demandRef": d["resultRef"], "stockRef": s["resultRef"]})["data"]
        assert result["rows"][0]["shortageQty"] == "0"
        suggestions = box.invoke("suggest_restock", {"shortageRef": result["resultRef"]})["data"]
        assert suggestions["rows"][0]["suggestedQty"] == "0"


def test_alerts_deduct_only_uncovered_demand_from_free_stock():
    store = MagicMock()
    store.list_order_records.return_value = [
        dict(erpOrderId="SO", orderType="sales_order", payload=dict(lines=[
            dict(productId="X", quantity="8", ownLockedQty="8"),
            dict(productId="X", quantity="5", ownLockedQty="0")]))]
    store.get_order_approval_package.return_value = {"stage": "confirmed"}
    store.query_backorders.return_value = [dict(productId="X", salesOrderId="SO", backorderQty="13")]
    assert alert_engine._compute_inventory_commitments(store, {"X"})[0]["X"] == 5
    assert alert_engine._compute_inventory_commitments(store)[0]["X"] == 13
    store.list_order_records.return_value[0]["payload"]["lines"][0]["ownLockedQty"] = None
    assert alert_engine._compute_inventory_commitments(store, {"X"})[0]["X"] is None


LINE = dict(productId="X", uom="件", rate="10", quantity="3")
FULL = dict(LINE, minimumSaleRate="9", costPrice="6", stockQty="3")


@pytest.mark.parametrize("kind", ["quotation", "sales_order", "purchase_order"])
def test_native_shape_and_no_false_approval(kind):
    doc = {"lines": [LINE], "grandTotal": "30"}
    doc.update({"customerId": "C"} if kind == "quotation" else {"orderType": kind})
    analysis = build_approval_analysis(doc)
    advice = analysis["advisory"]
    assert analysis["approvalMode"] == 1 and analysis["pendingVerification"]
    assert advice["recommendation"] == "PENDING_VERIFICATION"
    assert advice["estimatedMarginPct"] is None and advice["missingEvidence"]
    codes = {c["code"] for c in advice["checks"] if c["level"] == "warn"}
    assert not any(text in str(analysis) for text in ("全部商品现货充足", "高于最低售价红线", "建议直接确认发出", "零破价风险"))
    if kind == "purchase_order":
        assert {"PURCHASE_PRICE_PENDING", "PURCHASE_DELIVERY_PENDING"} <= codes
        assert "最低售价" not in str(analysis) and "opt_safe_discount" not in str(analysis)
    else:
        assert codes == {"MIN_SALE_PENDING", "MARGIN_PENDING", "STOCK_PENDING"}
        assert all("第1行" in c["detail"] for c in advice["checks"])
        assert all(o["estimatedMarginPct"] is None for o in analysis["decisionOptions"])
        assert "未启用底价钳位保护" in analysis["decisionOptions"][1]["riskNote"]
        assert analysis["decisionOptions"][0]["lineOverrides"][0]["lineNo"] == 1


def test_evidence_rules_priorities_and_options():
    def analyze(*lines, **kwargs):
        return build_approval_analysis(dict(lines=lines, grandTotal="30"), **kwargs)

    for mode in (1, 2, 3):
        good = analyze(FULL, requested_mode=mode)
        assert good["approvalMode"] == mode and not good["pendingVerification"]
        assert good["advisory"]["recommendation"] == "APPROVE"
        assert good["advisory"]["estimatedMarginPct"] == "40.0"
    short = analyze(dict(FULL, stockQty="2"))
    assert short["advisory"]["recommendation"] == "REVIEW"
    assert short["decisionOptions"][-1]["id"] == "opt_instock_cap"
    assert short["decisionOptions"][-1]["lineOverrides"][0]["quantity"] == "2"
    cut = analyze(dict(FULL, rate="7"))
    assert cut["advisory"]["recommendation"] == "REJECT"
    assert cut["decisionOptions"][-1]["id"] == "opt_floor_fix"
    assert cut["decisionOptions"][-1]["lineOverrides"][0]["rate"] == "9.00"
    mixed = analyze(dict(FULL, rate="7"), LINE)
    assert mixed["advisory"]["recommendation"] == "REJECT" and mixed["pendingVerification"]
    assert mixed["advisory"]["estimatedMarginPct"] is None
    assert analyze(dict(FULL, stockQty="0", costPrice=0))["advisory"]["recommendation"] == "PENDING_VERIFICATION"
    checked = analyze(dict(LINE, stockChecked=True, minSaleChecked=True, costPrice="6"))
    assert not checked["pendingVerification"] and "未启用底价钳位保护" in str(checked)
    po = build_approval_analysis(dict(lines=[dict(LINE, referencePurchaseRate="10")],
                                     deliveryDate="2026-12-30"), doc_type="purchase_order")
    assert po["advisory"]["recommendation"] == "APPROVE" and not po["decisionOptions"]


@pytest.mark.parametrize("kind", ["quotation", "sales_order", "purchase_order", "alert"])
def test_analysis_failure_after_durable_save_and_audit(client, monkeypatch, kind):
    quote = kind == "quotation"
    alert = kind == "alert"
    headers = BUYER if kind in ("purchase_order", "alert") else SALES
    store = client.app.state.store
    module = quotation_flow if quote else alert_engine if alert else order_flow
    lookup = store.get_quotation_record if quote else store.get_order_record
    observed = []

    def fail(doc, **kwargs):
        record = lookup(doc["id"])
        logs = [r for r in store.list_audit_logs() if r["targetId"] == doc["id"]]
        observed.append((record["payload"]["draftSaveResult"]["saved"], len(logs)))
        raise KeyError("lineNo")

    def broken_export(*args):
        raise RuntimeError("renderer unavailable")

    monkeypatch.setattr(module, "build_approval_analysis", fail)
    monkeypatch.setattr(module, "_render_all_templates" if quote else "_render_order_templates", broken_export)
    body = {"message": "100件 M8x30内六角螺栓"}
    if alert:
        alerts = data(client.post("/api/v1/alerts/scan", headers=headers, json={}))["alerts"]
        row = next(a for a in alerts if a["category"] == "low_stock")
        path, body = f"/api/v1/alerts/{row['id']}/draft-po", {}
    elif quote:
        path = "/api/v1/chat/quotation"
        body["customerId"] = "CUST-A"
    else:
        path = "/api/v1/orders/chat"
        body.update(orderType=kind, partnerId="CUST-A" if kind == "sales_order" else "SUP-01")
    result = data(client.post(path, headers=headers, json=body))
    doc_id = result["draftSaveResult"]["erpDocId"]

    def verify(response):
        receipt = response["draftSaveResult"]
        assert receipt["saved"] and receipt["readBackVerified"] and receipt["erpDocId"] == doc_id
        assert receipt["docType"] == ("purchase_order" if alert else kind)
        assert lookup(doc_id)["payload"]["aiAnalysisResult"]["status"] == "failed"
        assert response["approvalPackage"]["advisory"]["recommendation"] == "PENDING_VERIFICATION"
        ai = response["aiAnalysisResult"]
        assert ai["status"] == "failed" and ai["pendingVerification"] and ai["errorCode"] == "ANALYSIS_FAILED"
        assert ai["exportErrorCode"] == "EXPORT_FAILED" and "请勿重复创建" in ai["message"]

    verify(result)
    assert observed == [(True, 1)]
    if not alert:
        route = "quotations" if quote else "orders"
        edit = {"revision": 1, "lines": [dict(LINE, productId="HW-BOLT-M8X30", rate="1.00")]}
        verify(data(client.put(f"/api/v1/{route}/{doc_id}", headers=headers, json=edit)))
        assert observed == [(True, 1), (True, 2)]
        verify(data(client.get(f"/api/v1/{route}/{doc_id}", headers=headers)))


@pytest.mark.parametrize("protocol", ["rest", "mcp"])
def test_connector_tables_keep_reservation_fields(client, protocol):
    from agent_service.tests.test_agent_connector import call, issue, rpc

    _, headers = issue(client, allowedWarehouses=["一号仓"])

    def invoke(name, sid=None, **arguments):
        if protocol == "rest":
            return data(call(client, headers, name, sid, **arguments))
        if sid:
            arguments["sessionId"] = sid
        response = rpc(client, headers, "tools/call", name=name, arguments=arguments).json()["result"]
        assert not response["isError"]
        return response["structuredContent"]

    d = invoke("get_backorders", salesOrderId="SO-A-001")
    sid = d["sessionId"]
    line, = d["data"]["rows"]
    assert line["salesOrderLineId"] == line["rowId"] and line["ownLockedQty"] == "0"
    assert line["unreservedDemandQty"] == line["demandQty"]
    s = invoke("get_stock", sid, skus=[line["sku"]])
    assert s["data"]["rows"][0]["freeAvailableQty"] == "70"
    result = invoke("calculate_shortage", sid, demandRef=d["resultRef"], stockRef=s["resultRef"])
    row, = result["data"]["rows"]
    assert row["remainingFreeAfterFill"] == "20" and row["shortageQty"] == "0"


def test_real_price_quote_evidence_and_missing_cost_survive_export_failure(client, monkeypatch):
    erp = client.app.state.erp
    create, options, resolve = erp.create_quotation_draft, erp.get_quotation_options, erp.resolve_price_quote

    def minimal(**kwargs):
        doc = create(**kwargs)
        doc["lines"] = [{k: line[k] for k in LINE} for line in doc["lines"]]
        return doc

    def catalog(**kwargs):
        result = options(**kwargs)
        for product in result["products"]:
            for k in ("costPrice", "minimumSale", "stockQty"):
                product.pop(k, None)
            product["freeAvailableQty"] = "200"
        return result

    def quote(**kwargs):
        result = resolve(**kwargs)
        result["minimumSale"] = result.pop("minimumSaleCheck")
        return result

    monkeypatch.setattr(erp, "get_quotation_options", catalog)
    monkeypatch.setattr(erp, "resolve_price_quote", quote)
    monkeypatch.setattr(erp, "create_quotation_draft", minimal)
    monkeypatch.setattr(quotation_flow, "_render_all_templates", MagicMock(side_effect=OSError))
    result = data(client.post("/api/v1/chat/quotation", headers=SALES,
                              json={"customerId": "CUST-A", "message": "100件 M8x30内六角螺栓"}))
    assert result["draftSaveResult"]["saved"] and result["quotation"]["lines"][0]["lineNo"] == 1
    assert result["aiAnalysisResult"]["status"] == "pending_verification"
    assert result["aiAnalysisResult"]["exportErrorCode"] == "EXPORT_FAILED"
    assert {c["code"] for c in result["advisory"]["checks"]} == {"MIN_SALE_OK", "STOCK_OK", "MARGIN_PENDING"}
    assert "stockQty" not in result["quotation"]["lines"][0]


@pytest.mark.parametrize("kind", ["sales_order", "purchase_order"])
def test_missing_partner_display_name_still_saves_and_records_receipt(client, monkeypatch, kind):
    erp = client.app.state.erp
    create = erp.create_order_draft

    def native(**kwargs):
        doc = create(**kwargs)
        doc["partnerName"] = None
        doc["lines"] = [{k: line[k] for k in LINE} for line in doc["lines"]]
        return doc

    monkeypatch.setattr(erp, "create_order_draft", native)
    sales = kind == "sales_order"
    partner = "CUST-A" if sales else "SUP-01"
    result = data(client.post("/api/v1/orders/chat", headers=SALES if sales else BUYER,
                              json={"partnerId": partner, "orderType": kind, "message": "100件 M8x30内六角螺栓"}))
    assert result["order"]["partnerName"] == partner
    assert result["draftSaveResult"]["erpDocId"] == result["erpOrderId"]
    assert result["order"]["lines"][0]["lineNo"] == 1
    assert result["aiAnalysisResult"]["status"] == "pending_verification"
    assert ("MARGIN_PENDING" if sales else "PURCHASE_PRICE_PENDING") in {
        check["code"] for check in result["advisory"]["checks"]
    }
    assert result["aiAnalysisResult"]["analysis"]["advisory"] == result["advisory"]


def test_complete_evidence_both_receipts_and_idempotency(client):
    def save():
        return data(client.post("/api/v1/chat/quotation", headers={**SALES, "Idempotency-Key": "v22-repeat"},
                                json={"customerId": "CUST-A", "message": "100件 M8x30内六角螺栓"}))

    first, replay = save(), save()
    assert first["draftSaveResult"] == replay["draftSaveResult"]
    assert first["aiAnalysisResult"]["status"] == "completed"
    assert first["aiAnalysisResult"]["missingEvidence"] == []
    assert first["advisory"]["recommendation"] == "APPROVE"
    assert len(client.app.state.store.list_quotation_records()) == 1
