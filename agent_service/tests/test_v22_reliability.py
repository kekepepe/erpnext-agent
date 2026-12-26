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


def test_v22_req04_stock_split_fields_contract(client, monkeypatch):
    from agent_service.app.agent.tools_b import LABELS, NUMERIC, STOCK, hidden_columns

    new_fields = {"pendingSoQty", "pendingPoQty", "coveredDraftOutQty", "uncoveredDraftOutQty"}
    assert new_fields <= STOCK and new_fields <= NUMERIC
    assert LABELS["pendingSoQty"] == "销售待发货" and LABELS["pendingPoQty"] == "采购在途"
    assert new_fields <= hidden_columns({"actualQty"})
    rows = client.app.state.erp.get_stock(operator="sales", role="sales_clerk")["rows"]
    assert all(k in rows[0] for k in new_fields)
    live = ErpNextBusinessApiAdapter("http://erp.invalid", "", "")
    monkeypatch.setattr(live, "_session_query", lambda *args: {"rows": [{"sku": "legacy"}]})
    older = live.get_stock(operator="sales", role="sales_clerk")["rows"][0]
    assert all(older[k] is None for k in new_fields)


def test_v22_req06_cancelled_and_expired_quotation_guards(client, monkeypatch):
    from agent_service.app.agent import tools_c
    from agent_service.app.auth import reset_current_actor_context, set_current_actor_context
    from agent_service.app.erp.port import ErpAdapterError

    erp = client.app.state.erp
    with toolbox(client, session(client, SALES), SALES) as box:
        cid = box.session["companyId"]
        erp._quotations["Q-ACTIVE"] = {
            "id": "Q-ACTIVE", "companyId": cid, "customerId": "CUST-A", "docstatus": 1,
            "status": "submitted", "validTill": "2099-12-31", "grandTotal": "100.00",
            "currency": "CNY", "transactionDate": "2026-12-20", "lines": [{"warehouse": "一号仓"}],
        }
        erp._quotations["Q-CANCELLED"] = {
            "id": "Q-CANCELLED", "companyId": cid, "customerId": "CUST-A", "docstatus": 2,
            "status": "submitted", "validTill": "2099-12-31", "grandTotal": "200.00",
            "currency": "CNY", "transactionDate": "2026-12-21", "lines": [{"warehouse": "一号仓"}],
        }
        erp._quotations["Q-EXPIRED"] = {
            "id": "Q-EXPIRED", "companyId": cid, "customerId": "CUST-A", "docstatus": 1,
            "status": "submitted", "validTill": "2020-01-01", "grandTotal": "300.00",
            "currency": "CNY", "transactionDate": "2020-01-01", "lines": [{"warehouse": "一号仓"}],
        }

        # Default search_documents excludes cancelled quotations, flags expired ones
        res_default = box.invoke("search_documents", {"docType": "quotation"})
        ids_default = [r["docId"] for r in res_default["data"]["rows"]]
        assert "Q-CANCELLED" not in ids_default
        assert set(ids_default) >= {"Q-ACTIVE", "Q-EXPIRED"}
        exp_row = next(r for r in res_default["data"]["rows"] if r["docId"] == "Q-EXPIRED")
        assert exp_row["isExpired"] is True and exp_row["isEffective"] is False
        assert "已过期" in exp_row["warning"]
        assert any("已过期" in w for w in res_default["warnings"])

        # Explicit includeCancelled=True returns cancelled with status="cancelled" and warning
        res_all = box.invoke("search_documents", {"docType": "quotation", "includeCancelled": True})
        can_row = next(r for r in res_all["data"]["rows"] if r["docId"] == "Q-CANCELLED")
        assert can_row["status"] == "cancelled" and can_row["docstatus"] == 2
        assert can_row["isCancelled"] is True and can_row["isEffective"] is False
        assert "已撤销" in can_row["warning"]
        assert any("已撤销" in w for w in res_all["warnings"])

        # get_quotation normalizes cancelled/expired status and warnings
        q_can = erp.get_quotation(operator="sales", role="sales_clerk", quotation_id="Q-CANCELLED")
        assert q_can["status"] == "cancelled" and q_can["isCancelled"] is True and "已撤销" in q_can["warning"]
        q_exp = erp.get_quotation(operator="sales", role="sales_clerk", quotation_id="Q-EXPIRED")
        assert q_exp["isExpired"] is True and q_exp["isEffective"] is False and "已过期" in q_exp["warning"]

        # tools_c.validate blocks updating a cancelled quotation with clear Chinese message
        with pytest.raises(ErpAdapterError) as err:
            tools_c.validate(box.repo, {
                "docType": "quotation", "action": "update", "targetDocId": "Q-CANCELLED",
                "targetVersion": 1, "partnerId": "CUST-A", "companyId": cid,
                "transactionDate": "2026-12-20", "validTill": "2026-12-30",
                "lines": [{"lineNo": 1, "productId": "HW-BOLT-M8X30", "quantity": "1", "uom": "件",
                           "rate": "1.00", "amount": "1.00"}],
            })
        assert err.value.code == "DRAFT_NOT_EDITABLE" and "已撤销" in err.value.message

    # quotation_flow.get_quotation_detail_flow syncs status="cancelled" on readback
    created = data(client.post("/api/v1/chat/quotation", headers=SALES,
                               json={"customerId": "CUST-A", "message": "10件 M8x30内六角螺栓"}))
    qid = created["erpQuotationId"]
    erp._quotations[qid]["docstatus"] = 2
    erp._quotations[qid]["status"] = "cancelled"
    detail = data(client.get(f"/api/v1/quotations/{qid}", headers=SALES))
    assert detail["status"] == "cancelled" and detail["stage"] == "cancelled"
    assert detail["quotation"]["status"] == "cancelled" and detail["quotation"]["isCancelled"] is True
    assert any("已撤销" in w for w in detail["warnings"])
    assert client.app.state.store.get_quotation_record(qid)["status"] == "cancelled"

    # ErpNextBusinessApiAdapter passes includeCancelled=true and normalizes legacy docstatus=2 response
    live = ErpNextBusinessApiAdapter("http://erp.invalid", "", "")
    actor = client.app.state.auth_resolver.resolve(x_operator="sales", x_role="sales_clerk")
    actor.update(authMode="erpnext_session", _cookieHeader="sid=mock")
    token = set_current_actor_context(actor)
    seen_paths = []
    try:
        def fake_req(method, path, **kw):
            seen_paths.append(path)
            if path.startswith("quotations/"):
                return {"id": "SAL-QTN-OLD", "docstatus": 2, "status": "submitted", "validTill": "2099-12-31"}
            return {"items": [
                {"docId": "Q-1", "docstatus": 2, "status": "submitted", "validTill": "2099-12-31"},
                {"docId": "Q-2", "docstatus": 1, "status": "submitted", "validTill": "2020-01-01"},
            ]}

        monkeypatch.setattr(live, "_request", fake_req)
        got = live.get_quotation(operator="sales", role="sales_clerk", quotation_id="SAL-QTN-OLD")
        assert got["status"] == "cancelled" and got["isCancelled"] is True and "已撤销" in got["warning"]

        filtered = live.search_documents(operator="sales", role="sales_clerk", docType="quotation", companyId="C1")
        assert "includeCancelled" not in seen_paths[-1]
        assert [i["docId"] for i in filtered["items"]] == ["Q-2"]
        assert filtered["items"][0]["isExpired"] is True and "已过期" in filtered["items"][0]["warning"]

        included = live.search_documents(operator="sales", role="sales_clerk", docType="quotation",
                                         companyId="C1", includeCancelled=True)
        assert "includeCancelled=true" in seen_paths[-1]
        assert [i["docId"] for i in included["items"]] == ["Q-1", "Q-2"]
        assert included["items"][0]["status"] == "cancelled" and "已撤销" in included["items"][0]["warning"]
    finally:
        reset_current_actor_context(token)


def test_audit2_quotation_readback_403_propagates_and_unreachable_never_effective(client, monkeypatch):
    from fastapi import HTTPException
    from agent_service.app.erp.port import ErpAdapterError

    erp = client.app.state.erp
    store = client.app.state.store
    created = data(client.post("/api/v1/chat/quotation", headers=SALES,
                               json={"customerId": "CUST-A", "message": "10件 M8x30内六角螺栓"}))
    qid = created["erpQuotationId"]
    # Simulate cached submitted & effective record in local store
    store.sync_quotation_status_fields(
        qid,
        {"docstatus": 1, "status": "submitted", "isEffective": True, "isCancelled": False, "isExpired": False},
        sync_status="submitted",
    )

    # 1. ERP 403 / 401 MUST propagate directly (never swallowed into cached submitted/isEffective=True)
    for status_code, err_code in ((403, "FORBIDDEN"), (401, "UNAUTHORIZED")):
        monkeypatch.setattr(
            erp, "get_quotation",
            MagicMock(side_effect=ErpAdapterError(status_code, err_code, "越权访问")),
        )
        resp = client.get(f"/api/v1/quotations/{qid}", headers=SALES)
        assert resp.status_code == status_code

    monkeypatch.setattr(erp, "get_quotation", MagicMock(side_effect=HTTPException(status_code=403, detail="denied")))
    resp_http = client.get(f"/api/v1/quotations/{qid}", headers=SALES)
    assert resp_http.status_code == 403

    # 2. Network / 5xx unreachable MUST return erpSyncStatus="unreachable", isEffective=False, explicit warning
    for exc in (
        ErpAdapterError(502, "ERPNEXT_UNREACHABLE", "无法连接 ERPNext"),
        ErpAdapterError(503, "SERVICE_UNAVAILABLE", "ERP 维护中"),
        ConnectionError("connection reset"),
    ):
        monkeypatch.setattr(erp, "get_quotation", MagicMock(side_effect=exc))
        detail = data(client.get(f"/api/v1/quotations/{qid}", headers=SALES))
        assert detail["erpSyncStatus"] == "unreachable"
        assert detail["isEffective"] is False
        assert detail["quotation"]["erpSyncStatus"] == "unreachable"
        assert detail["quotation"]["isEffective"] is False
        assert "暂时无法连线核实 ERP 最新报价状态，禁止作为有效报价引用" in detail["warning"]
        assert any("暂时无法连线核实 ERP 最新报价状态" in w for w in detail["warnings"])


def test_audit8_read_document_analytics_and_tools_c_expired_lost_warnings(client):
    from agent_service.app.agent import tools_c
    from agent_service.app.erp.port import ErpAdapterError

    erp = client.app.state.erp
    with toolbox(client, session(client, SALES), SALES) as box:
        cid = box.session["companyId"]
        erp._quotations["Q-EXP-DATE"] = {
            "id": "Q-EXP-DATE", "companyId": cid, "customerId": "CUST-A", "docstatus": 1,
            "status": "submitted", "erpStatus": "Open", "validTill": "2020-01-01",
            "grandTotal": "100.00", "currency": "CNY", "transactionDate": "2020-01-01",
            "lines": [{"warehouse": "一号仓", "productId": "HW-BOLT-M8X30", "quantity": "1", "rate": "100", "amount": "100", "uom": "件"}],
        }
        erp._quotations["Q-LOST"] = {
            "id": "Q-LOST", "companyId": cid, "customerId": "CUST-A", "docstatus": 1,
            "status": "submitted", "erpStatus": "Lost", "validTill": "2099-12-31",
            "grandTotal": "200.00", "currency": "CNY", "transactionDate": "2026-12-20",
            "lines": [{"warehouse": "一号仓", "productId": "HW-BOLT-M8X30", "quantity": "1", "rate": "200", "amount": "200", "uom": "件"}],
        }
        erp._quotations["Q-CAN-READ"] = {
            "id": "Q-CAN-READ", "companyId": cid, "customerId": "CUST-A", "docstatus": 2,
            "status": "submitted", "validTill": "2099-12-31",
            "grandTotal": "300.00", "currency": "CNY", "transactionDate": "2026-12-20",
            "lines": [{"warehouse": "一号仓", "productId": "HW-BOLT-M8X30", "quantity": "1", "rate": "300", "amount": "300", "uom": "件"}],
        }

        # tools_a.read_document must flag expired, lost, and cancelled quotations with warning & isEffective=False
        for qid, expected_kw in (("Q-EXP-DATE", "已过期"), ("Q-LOST", "失单"), ("Q-CAN-READ", "已撤销")):
            res = box.invoke("read_document", {"docId": qid, "docType": "Quotation"})
            assert res["data"]["isEffective"] is False
            assert expected_kw in res["data"]["warning"]
            assert any(expected_kw in w for w in res["warnings"])
            if qid == "Q-CAN-READ":
                assert res["data"]["status"] == "cancelled" and res["data"]["isCancelled"] is True

        # tools_b.query_erp_report on Quotation includes validTill / isExpired / isEffective / warning
        rep = box.invoke("query_erp_report", {"mode": "doctype", "doctype": "Quotation", "docstatus": "all"})
        by_id = {r["docId"]: r for r in rep["data"]["rows"]}
        assert by_id["Q-EXP-DATE"]["isExpired"] is True and by_id["Q-EXP-DATE"]["isEffective"] is False
        assert "已过期" in by_id["Q-EXP-DATE"]["warning"]
        assert by_id["Q-LOST"]["isEffective"] is False and "失单" in by_id["Q-LOST"]["warning"]
        assert by_id["Q-CAN-READ"]["isCancelled"] is True and by_id["Q-CAN-READ"]["isEffective"] is False

        # tools_c.validate blocks updating an expired or lost quotation
        for qid in ("Q-EXP-DATE", "Q-LOST"):
            with pytest.raises(ErpAdapterError) as err:
                tools_c.validate(box.repo, {
                    "docType": "quotation", "action": "update", "targetDocId": qid,
                    "targetVersion": 1, "partnerId": "CUST-A", "companyId": cid,
                    "transactionDate": "2026-12-20", "validTill": "2026-12-30",
                    "lines": [{"lineNo": 1, "productId": "HW-BOLT-M8X30", "quantity": "1", "uom": "件",
                               "rate": "1.00", "amount": "1.00"}],
                })
            assert err.value.code == "DRAFT_NOT_EDITABLE" and "过期" in err.value.message


def test_audit9_bool_parsing_status_normalization_and_confirm_guards(client, monkeypatch):
    from agent_service.app.auth import reset_current_actor_context, set_current_actor_context
    from agent_service.app.erp.erpnext import _annotate_quotation_status as live_annotate, _parse_bool as live_parse_bool
    from agent_service.app.erp.port import ErpAdapterError
    from agent_service.app.erp.synthetic import _annotate_quotation_status as syn_annotate, _parse_bool as syn_parse_bool

    # 1. _parse_bool handles string falsey/truthy strictly
    for fn in (live_parse_bool, syn_parse_bool):
        for val in (False, 0, "", "false", "False", "FALSE", "0", "no", "off", "  "):
            assert fn(val) is False, val
        for val in (True, 1, "true", "True", "1", "yes", "on"):
            assert fn(val) is True, val

    # 2. Unsubmitted draft with status="confirmed" must NEVER get isEffective=True
    for fn in (live_annotate, syn_annotate):
        draft_confirmed = fn({"id": "Q-D", "docstatus": 0, "status": "confirmed", "validTill": "2099-12-31"})
        assert draft_confirmed["isEffective"] is False

    # 3. synthetic.search_documents normalizes status BEFORE filtering (cancelled doc with old status="submitted" never matches status="submitted")
    erp = client.app.state.erp
    with toolbox(client, session(client, SALES), SALES) as box:
        cid = box.session["companyId"]
        erp._quotations["Q-STALE-CAN"] = {
            "id": "Q-STALE-CAN", "companyId": cid, "customerId": "CUST-A", "docstatus": 2,
            "status": "submitted", "validTill": "2099-12-31", "grandTotal": "100.00",
            "currency": "CNY", "transactionDate": "2026-12-20", "lines": [{"warehouse": "一号仓"}],
        }
        erp._quotations["Q-REAL-SUB"] = {
            "id": "Q-REAL-SUB", "companyId": cid, "customerId": "CUST-A", "docstatus": 1,
            "status": "submitted", "validTill": "2099-12-31", "grandTotal": "100.00",
            "currency": "CNY", "transactionDate": "2026-12-20", "lines": [{"warehouse": "一号仓"}],
        }
        sub_only = erp.search_documents(
            operator="sales", role="sales_clerk", docType="quotation", status="submitted", includeCancelled=True
        )
        assert [i["docId"] for i in sub_only["items"]] == ["Q-REAL-SUB"]

        can_only = erp.search_documents(
            operator="sales", role="sales_clerk", docType="quotation", status="cancelled"
        )
        assert [i["docId"] for i in can_only["items"]] == ["Q-STALE-CAN"]

        # String "false" for includeCancelled excludes cancelled docs
        no_can = erp.search_documents(
            operator="sales", role="sales_clerk", docType="quotation", includeCancelled="false"
        )
        assert "Q-STALE-CAN" not in [i["docId"] for i in no_can["items"]]

    # 4. synthetic confirm_quotation rejects cancelled & expired quotations
    created = data(client.post("/api/v1/chat/quotation", headers=SALES,
                               json={"customerId": "CUST-A", "message": "10件 M8x30内六角螺栓"}))
    qid = created["erpQuotationId"]
    erp._quotations[qid]["validTill"] = "2020-01-01"
    with pytest.raises(ErpAdapterError) as err_exp:
        erp.confirm_quotation(operator="manager", role="sales_manager", quotation_id=qid)
    assert err_exp.value.code == "QUOTATION_EXPIRED"

    erp._quotations[qid]["validTill"] = "2099-12-31"
    erp._quotations[qid]["docstatus"] = 2
    with pytest.raises(ErpAdapterError) as err_can:
        erp.confirm_quotation(operator="manager", role="sales_manager", quotation_id=qid)
    assert err_can.value.code == "QUOTATION_CANCELLED"

    # 5. ErpNextBusinessApiAdapter treats string "false" as False (does NOT emit includeCancelled=true)
    live = ErpNextBusinessApiAdapter("http://erp.invalid", "", "")
    actor = client.app.state.auth_resolver.resolve(x_operator="sales", x_role="sales_clerk")
    actor.update(authMode="erpnext_session", _cookieHeader="sid=mock")
    token = set_current_actor_context(actor)
    seen_paths = []
    try:
        def fake_req(method, path, **kw):
            seen_paths.append(path)
            return {"items": [
                {"docId": "Q-1", "docstatus": 2, "status": "submitted", "validTill": "2099-12-31"},
                {"docId": "Q-2", "docstatus": 1, "status": "submitted", "validTill": "2099-12-31"},
            ]}

        monkeypatch.setattr(live, "_request", fake_req)
        res = live.search_documents(
            operator="sales", role="sales_clerk", docType="quotation", companyId="C1", includeCancelled="false"
        )
        assert "includeCancelled" not in seen_paths[-1]
        assert [i["docId"] for i in res["items"]] == ["Q-2"]
    finally:
        reset_current_actor_context(token)


def test_audit10_readback_partial_sync_preserves_concurrent_edits(client, monkeypatch):
    erp = client.app.state.erp
    store = client.app.state.store
    created = data(client.post("/api/v1/chat/quotation", headers=SALES,
                               json={"customerId": "CUST-A", "message": "10件 M8x30内六角螺栓"}))
    qid = created["erpQuotationId"]
    orig_get = erp.get_quotation

    def racing_get_quotation(**kwargs):
        # Simulate a concurrent writer updating payload remarks/grandTotal/exportXlsxPath and package humanDiff
        # AFTER get_quotation_detail_flow already read its initial snapshot!
        current = store.get_quotation_record(qid)
        concurrent_payload = {**current["payload"], "remarks": "并发保存的新备注", "grandTotal": "999.00"}
        store.save_quotation_record({
            **current,
            "payload": concurrent_payload,
            "exportXlsxPath": "/concurrent/new.xlsx",
        })
        pkg = store.get_approval_package(qid)
        store.save_approval_package({**pkg, "humanDiff": [{"field": "remarks", "after": "并发保存的新备注"}]})
        # Now ERP returns live cancelled status
        doc = orig_get(**kwargs)
        doc["docstatus"] = 2
        doc["status"] = "cancelled"
        doc["isCancelled"] = True
        doc["isEffective"] = False
        doc["warning"] = "该报价单已撤销，不可作为有效报价引用"
        return doc

    monkeypatch.setattr(erp, "get_quotation", racing_get_quotation)
    detail = data(client.get(f"/api/v1/quotations/{qid}", headers=SALES))
    assert detail["status"] == "cancelled" and detail["stage"] == "cancelled"

    # Verify DB record has BOTH the synced cancelled status AND the concurrent writer's fields intact!
    persisted = store.get_quotation_record(qid)
    assert persisted["status"] == "cancelled"
    assert persisted["payload"]["isCancelled"] is True
    assert persisted["payload"]["isEffective"] is False
    assert persisted["payload"]["remarks"] == "并发保存的新备注"
    assert persisted["payload"]["grandTotal"] == "999.00"
    assert persisted["exportXlsxPath"] == "/concurrent/new.xlsx"

    persisted_pkg = store.get_approval_package(qid)
    assert persisted_pkg["stage"] == "cancelled"
    assert persisted_pkg["humanDiff"] == [{"field": "remarks", "after": "并发保存的新备注"}]


def test_readback_rejects_invalid_success_responses_without_certifying_cache(client, monkeypatch):
    from agent_service.app.erp.port import ErpAdapterError

    store = client.app.state.store
    erp = client.app.state.erp
    created = data(client.post("/api/v1/chat/quotation", headers=SALES,
                               json={"customerId": "CUST-A", "message": "10件 M8x30内六角螺栓"}))
    qid = created["erpQuotationId"]
    cached = store.sync_quotation_status_fields(
        qid, dict(status="submitted", docstatus=1, isEffective=True), sync_status="submitted"
    )
    live = ErpNextBusinessApiAdapter("http://erp.invalid", "", "")
    monkeypatch.setattr("agent_service.app.erp.erpnext.enforce_current_policy", lambda *args, **kw: None)
    for payload in (None, [], {}, {"id": "OTHER", "docstatus": 1}, {"id": qid},
                    {"id": qid, "docstatus": True}, {"id": qid, "docstatus": "bad"},
                    {"id": qid, "docstatus": 1, "status": []},
                    {"id": qid, "docstatus": 1, "validTill": "invalid"}):
        monkeypatch.setattr(live, "_trade_request", MagicMock(return_value=payload))
        with pytest.raises(ErpAdapterError) as err:
            live.get_quotation(operator="sales", role="sales_clerk", quotation_id=qid)
        assert err.value.status_code == 502
        monkeypatch.setattr(erp, "get_quotation", MagicMock(return_value=payload))
        result = data(client.get(f"/api/v1/quotations/{qid}", headers=SALES))
        assert result["erpSyncStatus"] == "unreachable" and result["warning"]
        assert result["isEffective"] is result["quotation"]["isEffective"] is False
        assert store.get_quotation_record(qid) == cached


def test_legacy_native_quotation_states_cannot_be_reactivated(client):
    from agent_service.app.erp.port import ErpAdapterError

    erp = client.app.state.erp
    with toolbox(client, session(client, SALES), SALES) as box:
        for status in ("Expired", "Lost", "Cancelled"):
            erp._quotations[status] = dict(id=status, status=status, docstatus=1, validTill="2099-12-31",
                                           createdBy="sales", companyId=box.session["companyId"],
                                           lines=[{"warehouse": "一号仓"}])
        rows = erp.search_documents(operator="sales", role="sales_clerk", docType="quotation",
                                    includeCancelled=True)["items"]
        states = {r["docId"]: r for r in rows}
        for status in ("Expired", "Lost", "Cancelled"):
            assert states[status]["isEffective"] is False and states[status]["warning"]
            assert states[status]["erpStatus"] == status
            with pytest.raises(ErpAdapterError) as err:
                erp.confirm_quotation(operator="manager", role="sales_manager", quotation_id=status)
            assert err.value.code in ("QUOTATION_EXPIRED", "QUOTATION_CANCELLED")
            assert erp._quotations[status]["status"] == status


@pytest.mark.parametrize("older,newer", [(2, 10), ("2026-12-26 09:00:00", "2026-12-26 11:00:00.123456")])
def test_readback_syncs_new_revision_clears_invalid_flags_and_rejects_late_response(client, monkeypatch, older, newer):
    store = client.app.state.store
    erp = client.app.state.erp
    created = data(client.post("/api/v1/chat/quotation", headers=SALES,
                               json={"customerId": "CUST-A", "message": "10件 M8x30内六角螺栓"}))
    qid = created["erpQuotationId"]
    rec = store.get_quotation_record(qid)
    rec["payload"].update(version=older, revision=older, isExpired=True, isCancelled=True, validTill="2000-01-01",
                          erpStatus="Expired", warning="已过期", isEffective=False)
    store.save_quotation_record(rec)
    fresh = dict(id=qid, status="submitted", docstatus=1, erpStatus="Open", version=newer, validTill="2099-12-31")
    monkeypatch.setattr(erp, "get_quotation", MagicMock(return_value=fresh))
    result = data(client.get(f"/api/v1/quotations/{qid}", headers=SALES))
    assert result["status"] == result["stage"] == result["quotation"]["status"] == "submitted"
    assert result["isEffective"] and not result["quotation"]["isExpired"]
    assert not result["quotation"]["isCancelled"]
    assert not result.get("warning") and not result["quotation"].get("warning")
    saved = store.get_quotation_record(qid)
    assert saved["payload"]["validTill"] == "2099-12-31"
    late = dict(fresh, version=older, validTill="2000-01-01", status="draft", docstatus=0)
    monkeypatch.setattr(erp, "get_quotation", MagicMock(return_value=late))
    result = data(client.get(f"/api/v1/quotations/{qid}", headers=SALES))
    assert result["erpSyncStatus"] == "unreachable" and not result["isEffective"]
    assert store.get_quotation_record(qid) == saved
    assert store.get_approval_package(qid)["stage"] == "submitted"

    def edit_during_fetch(**kw):
        rec = store.get_quotation_record(qid)
        rec["payload"]["validTill"] = "2099-11-30"
        store.save_quotation_record(rec)
        return fresh

    monkeypatch.setattr(erp, "get_quotation", edit_during_fetch)
    result = data(client.get(f"/api/v1/quotations/{qid}", headers=SALES))
    assert result["quotation"]["validTill"] == "2099-11-30"
    assert store.get_quotation_record(qid)["payload"]["validTill"] == "2099-11-30"
