"""C1 through the real HTTP/session/SQLite boundary, with in-memory ERP drafts."""
import io
import time
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from unittest.mock import Mock

import openpyxl
import pytest
from PIL import Image

from agent_service.app.auth import reset_current_actor_context, set_current_actor_context
from agent_service.app.erp.erpnext import ErpNextBusinessApiAdapter
from agent_service.app.erp.port import ErpAdapterError
from agent_service.app.ingestion import screenshot_parser
from agent_service.tests.test_agent_batchA import (
    ADMIN, CSV, OTHER, ROOT, SALES, ask, client, data, session, settings, tools,
)

BUYER = {"X-Operator": "buyer", "X-Role": "purchase_clerk"}
SAVE = "保存报价草稿"
SO = "客户A要100件 M8x30内六角螺栓，请创建销售订单草稿"
PO = "向SUP-01采购 10件 M8x30内六角螺栓 单价0.8元 创建采购订单草稿"
EN = "Description,Quantity,Unit,Unit Price\nM8x30 Hex Socket Bolt,100,pcs,0.90"
OCR = "淘宝\n订单号: 123456789012\n店铺: 温州恒固紧固件厂\nM8x30内六角螺栓 ¥0.80 x 100件\n运费 5\n优惠 5\n实付 "


def card(run):
    assert run["status"] == "awaiting_confirmation", run["reply"]
    assert run["events"][-1]["type"] == "awaiting_confirmation"
    assert run["workingDraft"]["isTemporary"] and not run["workingDraft"]["savedToErp"]
    assert run["pendingConfirmation"]["validationPassed"] and run["pendingConfirmation"]["readBackRequired"]
    return ROOT + "/confirmations/" + run["pendingConfirmation"]["confirmationId"]


def decide(client, ref, decision="confirm", **kw):
    return client.post(ref+"/decide", json={"decision": decision}, **kw)


def quote(client, url):
    trial = ask(client, url)
    assert trial["readOnly"] and trial["workingQuote"]["grandTotal"] == "90.00"
    return ask(client, url, SAVE)


def test_quote_revise_invalidate_cancel_and_native_readback(client):
    url, erp = session(client), client.app.state.erp
    products = deepcopy(erp._products)
    first = quote(client, url)
    old = card(first)
    assert tools(first) == ["prepare_draft", "validate_draft"] and not erp._quotations
    assert len(first["workingDraft"]["contentDigest"]) == 64
    changed = ask(client, url, "第一行数量改成120件")
    assert changed["workingDraft"]["grandTotal"] == "108.00"
    assert any(d["field"] == "quantity" and d["before"] == "100" and d["after"] == "120"
               for d in changed["workingDraft"]["differences"])
    resp = decide(client, old)
    assert resp.status_code == 409 and "CONFIRMATION_INVALIDATED" in resp.text
    assert data(client.get(old))["status"] == "invalidated"
    second = ask(client, url, SAVE)
    ref = card(second)
    time.sleep(.015)
    cancelled = data(decide(client, ref, "cancel"))
    assert cancelled["status"] == "cancelled" and cancelled["timing"]["waitMs"] > 0
    assert [e["type"] for e in data(client.get(second["pollUrl"]))["events"]][-2:] == ["resumed", "run_completed"]
    assert not erp._quotations and not client.app.state.store.list_quotation_records()
    third = ask(client, url, SAVE)
    ref = card(third)
    saved = data(decide(client, ref))
    assert data(decide(client, ref)) == saved == data(client.get(ref))
    assert saved["readBackVerified"] and len(erp._quotations) == 1
    doc = erp._quotations[saved["docId"]]
    assert doc["docstatus"] == saved["writeVerification"]["docstatus"] == 0
    assert doc["lines"][0]["quantity"] == "120" and doc["grandTotal"] == "108.00"
    assert doc["grandTotal"] == saved["writeVerification"]["grandTotal"]
    assert products == erp._products and not client.app.state.store.list_sku_aliases()
    detail = data(client.get(url))
    assert not detail["pendingConfirmation"] and detail["writeVerification"]["verified"]
    assert "idempotencyKey" not in str(detail) and "costPrice" not in str(detail)
    assert [e["type"] for e in data(client.get(third["pollUrl"]))["events"]][-2:] == ["write_verified", "run_completed"]
    updated = data(decide(client, card(ask(client, url, "数量改为110件，更新报价草稿"))))
    assert updated["version"] == 2 and updated["docId"] == saved["docId"] and updated["readBackVerified"]


def test_expired_and_constraints_invalidate(client):
    url = session(client)
    ref = card(quote(client, url))
    with client.app.state.store._connect() as conn:
        conn.execute("UPDATE agent_confirmations SET expires_at='2001-01-01T00:00:00+00:00'")
    expired = decide(client, ref)
    assert expired.status_code == 410 and "CONFIRMATION_EXPIRED" in expired.text
    ref = card(ask(client, url, SAVE))
    data(client.patch(url, json={"constraints": {"readOnly": True}}))
    assert decide(client, ref).status_code == 409 and not client.app.state.erp._quotations


def test_timeout_probes_receipt_and_never_reissues(client, monkeypatch):
    erp = client.app.state.erp
    run = quote(client, session(client))
    ref = card(run)
    native = erp.create_quotation_draft

    def lost(**kw):
        native(**kw)
        raise TimeoutError

    write = Mock(side_effect=lost)
    receipt = Mock(wraps=erp.lookup_draft_receipt)
    monkeypatch.setattr(erp, "create_quotation_draft", write)
    monkeypatch.setattr(erp, "lookup_draft_receipt", receipt)
    result = data(decide(client, ref))
    assert result["status"] == "pending_verification" and not result["writeVerification"]["verified"]
    assert result == data(decide(client, ref))
    assert receipt.call_args.kwargs["idempotency_key"] == write.call_args.kwargs["idempotency_key"]
    assert write.call_count == receipt.call_count == len(erp._quotations) == 1
    events = data(client.get(run["pollUrl"]))["events"]
    assert not events[-2]["payload"]["verified"] and events[-1]["type"] == "run_partial"
    assert "已保存" not in result["message"]
    again = ask(client, ROOT+"/sessions/"+run["sessionId"], "重试保存报价草稿")
    assert not again.get("pendingConfirmation") and write.call_count == 1


@pytest.mark.parametrize("field,value", [("id", "wrong"), ("docstatus", 1), ("grandTotal", "0"), ("lines", [])])
def test_inconsistent_readback_never_claims_success(client, monkeypatch, field, value):
    erp = client.app.state.erp
    url = session(client)
    ref = card(quote(client, url))
    get = erp.get_quotation
    monkeypatch.setattr(erp, "get_quotation", lambda **kw: {**get(**kw), field: value})
    assert data(decide(client, ref))["status"] == "pending_verification"
    assert not data(client.get(url))["workingDraft"]["savedToErp"]


def test_simultaneous_clicks_one_erp_write(client):
    ref = card(quote(client, session(client)))
    with ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(lambda _: decide(client, ref).status_code, [0, 1]))
    assert 200 in codes and set(codes) <= {200, 409} and len(client.app.state.erp._quotations) == 1


@pytest.mark.parametrize("headers,request_text", [(SALES, SO), (BUYER, PO)])
def test_orders_create_read_update_version_and_shipped_guards(client, headers, request_text):
    client.headers.update(headers)
    url, erp = session(client), client.app.state.erp
    saved = data(decide(client, card(ask(client, url, request_text))))
    assert saved["readBackVerified"] and saved["version"] == 1
    oid = saved["docId"]
    update = ask(client, url, "数量改成125件，更新草稿")
    assert update["pendingConfirmation"]["action"] == "update_draft"
    result = data(decide(client, card(update)))
    assert result["docId"] == oid and result["version"] == 2 and result["readBackVerified"]
    doc = erp._orders[oid]
    assert len(erp._orders) == 1 and doc["lines"][0]["quantity"] == "125"
    assert doc["status"] == "draft" and doc["docstatus"] == 0
    stale = card(ask(client, url, "数量改成100件，更新草稿"))
    doc["revision"] += 1
    resp = decide(client, stale)
    assert resp.status_code == 409 and "STALE_REVISION" in resp.text
    locked = card(ask(client, url, "数量改成50件，更新草稿"))
    doc["lines"][0]["shippedQty"] = "75"
    resp = decide(client, locked)
    assert resp.status_code == 422 and "AMENDMENT_SHIPPED_LOCKED" in resp.text
    assert doc["lines"][0]["quantity"] == "125"
    args = dict(operator=headers["X-Operator"], role=headers["X-Role"], order_id=oid, idempotency_key="edit")
    with pytest.raises(ErpAdapterError, match="已发"):
        erp.update_order_draft(**args, payload={"lines": [], "revision": 3})
    doc["docstatus"] = 1
    with pytest.raises(ErpAdapterError) as err:
        erp.update_order_draft(**args, payload={"lines": [], "revision": 3})
    assert err.value.status_code == 409


def test_english_po_requires_explicit_matching_record(client):
    url = session(client)
    run = ask(client, url, "客户A英文原单，生成中英对照单并创建销售订单草稿", EN)
    assert "parse_order" in tools(run) and "build_bilingual_order" in tools(run)
    assert run["status"] == "awaiting_clarification" and not run["exports"] and not run.get("pendingConfirmation")
    assert not run["workingDraft"]["bilingualReview"]["verified"]
    assert ask(client, url, "我同意确认，创建销售订单草稿")["status"] == "awaiting_clarification"
    assert client.post(url+"/verify-rows", headers=OTHER, json={}).status_code == 403
    assert client.post(url+"/verify-rows", json={"selections": {"row_1": "UNKNOWN"}}).status_code == 422
    result = data(client.post(url+"/verify-rows", json={"rowIds": ["row_1"], "bilingualConfirmed": True}))
    assert result["verifiedRef"] and result["verifiedRowIds"] == ["row_1"]
    preview = ask(client, url, "生成中英对照单")
    row, = preview["workingResult"]["rows"]
    assert "Hex Socket Bolt" in row["rawText"] and "螺栓" in row["productName"] and "第2行" in row["sourceLocation"]
    book = openpyxl.load_workbook(io.BytesIO(client.get(preview["exports"][0]["downloadUrl"]).content))
    assert "Hex Socket Bolt" in str(list(book.active.values))
    assert not client.app.state.erp._orders
    result = data(decide(client, card(ask(client, url, "保存销售订单草稿"))))
    assert result["readBackVerified"] and not client.app.state.store.list_sku_aliases()


def screenshot(client, monkeypatch, paid):
    client.headers.update(BUYER)
    monkeypatch.setattr(screenshot_parser, "run_local_ocr", lambda content: OCR + paid)
    blob = io.BytesIO()
    Image.new("RGB", (8, 10)).save(blob, "PNG")
    url = session(client)
    run = data(client.post(url+"/runs?wait=1", data={"message": "采购截图保存采购订单草稿"},
                           files={"file": ("receipt.png", blob.getvalue())}))
    assert "check_purchase_image" in tools(run)
    assert data(client.get(data(client.get(url))["attachments"][0]["previewUrl"]))["kind"] == "image"
    return run


def test_screenshot_decimal_check_and_duplicate_recheck(client, monkeypatch):
    bad = screenshot(client, monkeypatch, "80.01")
    assert not bad["workingDraft"]["screenshotCheck"]["mathBalanced"] and not bad.get("pendingConfirmation")
    assert "平账失败" in bad["reply"]
    good = screenshot(client, monkeypatch, "80")
    ref = card(good)
    with monkeypatch.context() as override:
        override.setattr(client.app.state.store, "find_screenshot_by_external_order", lambda *a: {"id": "legacy"})
        response = decide(client, ref)
        assert response.status_code == 409 and "DUPLICATE_EXTERNAL_ORDER" in response.text
    assert not client.app.state.erp._orders
    assert data(decide(client, card(screenshot(client, monkeypatch, "80"))))["readBackVerified"]
    duplicate = screenshot(client, monkeypatch, "80")
    assert duplicate["workingDraft"]["screenshotCheck"]["duplicateBlocked"]
    assert "重复" in duplicate["reply"] and not duplicate.get("pendingConfirmation")
    assert len(client.app.state.erp._orders) == 1


def test_owner_revocation_and_forged_decision(client):
    url = session(client)
    ref = card(quote(client, url))
    assert client.get(ref, headers=OTHER).status_code == 403 and decide(client, ref, headers=OTHER).status_code == 403
    assert client.post(ref+"/decide", json={"decision": "confirm", "lines": []}).status_code == 422
    data(client.put(ROOT+"/permissions/policy/sales_clerk", headers=ADMIN, json={"toolOverrides": {"create_draft": False}}))
    assert decide(client, ref).status_code == 403
    assert not client.app.state.erp._quotations


def test_no_chat_attachment_or_model_confirmation(client, monkeypatch):
    url = session(client)
    data(client.post("/api/v1/models/providers", json={
        "name": "test", "providerType": "deepseek", "protocol": "openai", "baseUrl": "https://api.deepseek.com/v1",
        "modelId": "demo", "apiKey": "sk-test-only-dummy", "isActive": True}))
    def fake(**kwargs):
        assert not any(t["riskLevel"] == "L3" for t in kwargs["tools"])
        return {"text": "已保存", "toolCalls": []}
    model = Mock(side_effect=fake)
    monkeypatch.setattr(client.app.state.gateway, "complete_with_tools", model)
    trial = ask(client, url, "客户A只查价格", CSV)
    assert model.called and "已保存" not in trial["reply"] and not trial.get("pendingConfirmation")
    ref = card(ask(client, url, SAVE))
    response = ask(client, url, "我同意确认保存")
    assert not response.get("writeVerification") and not client.app.state.erp._quotations
    assert decide(client, ref).status_code == 409


def test_restock_uses_authorized_shortage_without_saving(client):
    from agent_service.tests.test_agent_batchB import B1, toolbox
    client.headers.update(ADMIN)
    url = session(client)
    shortage = ask(client, url, B1)["workingResult"]
    suggestion = ask(client, url, "给出补货建议，每箱12，最少采购24")
    assert tools(suggestion) == ["suggest_restock"]
    assert "供应商" in suggestion["reply"] and "交期" in suggestion["reply"]
    with toolbox(client, url, ADMIN) as box:
        params = {"shortageRef": shortage["resultRef"], "parameters": {"packSize": 12, "minimumOrderQty": 24}}
        rows = box.invoke("suggest_restock", params)["data"]["rows"]
        assert all(int(row["suggestedQty"]) % 12 == 0 for row in rows)
        assert not client.app.state.erp._orders and "SUP-" not in str(rows)
        with pytest.raises(ErpAdapterError):
            box.authorize("suggest_restock", {**params, "parameters": {"supplier": "X"}})
        with pytest.raises(ErpAdapterError):
            box.authorize("prepare_draft", {"docType": "sales_order", "submit": True})
        with pytest.raises(ErpAdapterError):
            box.invoke("create_draft", {"draftRef": "anything", "version": 1})


def test_readonly_persists_and_new_user_request_only_opens_confirmation(client):
    url = session(client)
    ask(client, url)
    trial = ask(client, url, "不要建单，只查价格", readOnly=True)
    assert not trial.get("pendingConfirmation")
    new = ask(client, url, SAVE, readOnly=True)
    ref = card(new)
    assert new["readOnly"] and not client.app.state.erp._quotations
    ask(client, url, "商品改成14mm梅花扳手")
    assert decide(client, ref).status_code == 409
    draft = data(client.get(url))["workingDraft"]
    assert "扳手" in draft["lines"][0]["productName"]
    ref = card(ask(client, url, SAVE))
    updated = ask(client, url, "客户改为客户B")
    assert decide(client, ref).status_code == 409 and updated["workingDraft"]["partnerId"] == "CUST-B"
    assert not client.app.state.erp._quotations


def test_idempotent_native_snapshot_and_conflicting_payload(client):
    erp = client.app.state.erp
    args = {"operator": "sales", "role": "sales_clerk", "order_type": "sales_order", "idempotency_key": "test-1"}
    body = {"partnerId": "CUST-A", "lines": [{"productId": "HW-BOLT-M8X30", "quantity": "10",
                                             "rate": "0.9", "uom": "件"}]}
    first = erp.create_order_draft(**args, payload=body)
    assert erp.create_order_draft(**args, payload=body) == first
    with pytest.raises(ErpAdapterError) as err:
        erp.create_order_draft(**args, payload={**body, "partnerId": "CUST-B"})
    assert err.value.status_code == 409
    update = {**args, "order_id": first["id"], "idempotency_key": "edit"}
    del update["order_type"]
    changed = {**body, "revision": 1, "partnerId": "CUST-B"}
    after = erp.update_order_draft(**update, payload=changed)
    assert after == erp.update_order_draft(**update, payload=changed)
    assert erp.create_order_draft(**args, payload=body) == first and len(erp._orders) == 1
    with pytest.raises(ErpAdapterError) as err:
        erp.update_order_draft(**update, payload={**changed, "revision": 2})
    assert err.value.status_code == 409


def test_erp_buyer_without_quotation_rights_uses_order_options_and_cookie(settings, monkeypatch):
    import httpx
    from fastapi.testclient import TestClient
    from agent_service.app.auth import SessionAuthResolver
    from agent_service.app.main import create_app

    def whoami(request):
        return httpx.Response(200, json={"data": {"authenticated": True, "user": "buyer",
                             "roles": ["R1采购经办"], "csrfToken": "csrf-private"}})
    resolver = SessionAuthResolver(erpnext_base_url="https://test.invalid", erp_mode="erpnext",
                                   http_client=httpx.Client(transport=httpx.MockTransport(whoami)))
    native = ErpNextBusinessApiAdapter("https://test.invalid", "shared", "secret")
    with pytest.raises(ErpAdapterError) as err:
        native.get_order_options(operator="buyer", role="purchase_clerk", order_type="purchase_order")
    assert err.value.status_code == 401
    calls = []
    doc = {}

    def live(method, path, **kwargs):
        headers = native._headers(method=method, idempotency_key=kwargs.get("idempotency_key"))
        assert headers["Cookie"] == "sid=real" and "Authorization" not in headers
        calls.append((method, path))
        if path == "order-options?orderType=purchase_order":
            return {"companies": [{"id": "C"}], "partners": [{"id": "SUP-01", "label": "厂商"}],
                    "products": [{"id": "SKU", "label": "M8x30内六角螺栓", "uom": "件"}],
                    "defaults": {"companyId": "C"}}
        if path == "orders":
            assert headers["X-Frappe-CSRF-Token"] == "csrf-private" and headers["Idempotency-Key"]
            doc.update(**kwargs["payload"], id="PO-1", version="r1", docstatus=0, status="draft", grandTotal="8.0")
            return deepcopy(doc)
        assert path == "orders/PO-1"
        return deepcopy(doc)
    monkeypatch.setattr(native, "_request", live)
    web = TestClient(create_app(settings=settings, erp_adapter=native, auth_resolver=resolver),
                     cookies={"sid": "real"})
    run = ask(web, session(web), PO)
    assert not doc and "csrf-private" not in str(run)
    assert data(decide(web, card(run)))["readBackVerified"]
    assert calls[-2:] == [("POST", "orders"), ("GET", "orders/PO-1")]
    assert all("quotation" not in path for _, path in calls)


def test_live_adapter_uses_only_session_and_controlled_routes(monkeypatch):
    adapter = ErpNextBusinessApiAdapter("https://test.invalid", "unused", "unused")
    seen = []
    def request(self, method, url, headers, json):
        assert headers["Cookie"] == "sid=test" and "Authorization" not in headers
        if method in ("POST", "PUT"):
            assert headers["X-Frappe-CSRF-Token"] == "csrf" and headers["Idempotency-Key"] == "draft"
        seen.append((method, url.split("/v1/")[1]))
        return Mock(status_code=200, json=lambda: {"data": {"id": "order"}})
    monkeypatch.setattr("httpx.Client.request", request)
    token = set_current_actor_context({"authMode": "erpnext_session", "canonicalRoles": ["R1销售经办"],
                                       "_cookieHeader": "sid=test", "_csrfToken": "csrf"})
    try:
        kw = {"operator": "sales", "role": "sales_clerk"}
        write = {**kw, "idempotency_key": "draft", "payload": {"revision": "t1"}}
        adapter.get_order_options(**kw, order_type="sales_order")
        adapter.create_order_draft(**write, order_type="sales_order")
        adapter.get_order(**kw, order_id="order")
        adapter.update_order_draft(**write, order_id="order")
        adapter.update_quotation_draft(**write, quotation_id="quote")
        with pytest.raises(ErpAdapterError) as err:
            adapter.confirm_quotation(**kw, quotation_id="quote")
        assert err.value.code == "L4_ACTION_FORBIDDEN"
        assert seen == [("GET", "order-options?orderType=sales_order"), ("POST", "orders"),
                        ("GET", "orders/order"), ("PUT", "orders/order"), ("PUT", "quotations/quote")]
    finally:
        reset_current_actor_context(token)
