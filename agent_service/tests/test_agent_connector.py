"""CR-006. End-to-end HTTP with temporary SQLite and synthetic or mocked ERP."""
import hashlib
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from agent_service.app.agent.registry import TOOL_CATALOG
from agent_service.app.auth import SessionAuthResolver
from agent_service.app.erp.erpnext import ErpNextBusinessApiAdapter
from agent_service.app.main import create_app
from agent_service.tests.test_agent_batchA import ADMIN, OTHER, ROOT, SALES, client, data, settings

BASE = "/api/connector/v1"
MGMT = ROOT + "/connector"
TOKENS = MGMT + "/tokens"


def issue(client, **fields):
    response = client.post(TOKENS, json={"name": "桌面", **fields})
    issued = data(response)
    assert response.headers["cache-control"] == "no-store"
    return issued["token"], {"Authorization": "Bearer " + issued["plainToken"]}


def call(client, headers, name, sid=None, **args):
    return client.post(BASE + "/tools/" + name + "/call", headers=headers, json={"sessionId": sid, "arguments": args})


def rpc(client, headers, method, **params):
    message = {"jsonrpc": "2.0", "method": method, "params": params}
    if not method.startswith("notifications/"):
        message["id"] = 1
    return client.post("/mcp", json=message, headers=headers)


def test_personal_grant_isolation_and_management(client):
    token, h = issue(client)
    raw = h["Authorization"].split()[1]
    assert raw.startswith("erp_pat_") and token["tokenPrefix"] == raw[:16]
    assert token["readOnly"] and not token["allowDraftRequest"] and token["rateLimitPerMin"] == 60
    with client.app.state.store._connect() as conn:
        row = dict(conn.execute("SELECT * FROM agent_connector_tokens").fetchone())
        assert raw not in str(row) and row["token_hash"] == hashlib.sha256(raw.encode()).hexdigest()
    assert client.get(BASE + "/whoami").status_code == 401
    assert client.get(BASE + "/whoami", headers={"Authorization": "Bearer erp_pat_fake"}).status_code == 401
    assert data(client.get(BASE + "/whoami", headers={**h, **ADMIN}))["operator"] == "sales"
    assert raw not in client.get(TOKENS).text
    assert not data(client.get(TOKENS, headers=OTHER))["tokens"]
    assert data(client.get(TOKENS, headers=ADMIN))["tokens"][0]["lastUsedAt"]
    for url in (TOKENS, MGMT + "/audit", MGMT + "/confirmations", ROOT + "/permissions/policy"):
        denied = client.get(url, headers={**h, **ADMIN})
        assert denied.status_code == 403 and "CONNECTOR_MANAGEMENT_FORBIDDEN" in denied.text
    for name in ("create_draft", "update_draft", "delete", "submit", "pay", "approve", "change_permissions"):
        assert call(client, h, name).status_code == 403
    url = TOKENS + "/" + token["tokenId"]
    assert client.delete(url, headers=OTHER).status_code == 403
    assert data(client.delete(url, headers=ADMIN))["revokedBy"] == "owner"
    assert "CONNECTOR_TOKEN_REVOKED" in client.get(BASE + "/whoami", headers=h).text
    assert raw not in client.get(MGMT + "/audit").text


@pytest.mark.parametrize("version", ["2025-06-18", "2025-03-26"])
def test_mcp_protocol_knowledge_and_audit(client, version):
    token, h = issue(client, clientHint="Codex")
    init = rpc(client, h, "initialize", protocolVersion=version, clientInfo={"name": "Codex"})
    assert init.headers["Mcp-Protocol-Version"] == init.json()["result"]["protocolVersion"] == version
    h["Mcp-Protocol-Version"] = version
    assert rpc(client, h, "notifications/initialized").status_code == 202
    assert rpc(client, h, "ping").json()["result"] == {}
    tools = rpc(client, h, "tools/list").json()["result"]["tools"]
    names = {t["name"] for t in tools}
    assert len(TOOL_CATALOG) == 36 and "get_confirmation_status" in names and "create_draft" not in names
    assert "find_partner" in names and "submit" not in names
    res = rpc(client, h, "resources/list").json()["result"]["resources"]
    assert "erp://whoami" in {r["uri"] for r in res}
    assert "erp://knowledge/SOP-PURCHASE-SCREENSHOT" not in {r["uri"] for r in res}
    assert rpc(client, h, "resources/read", uri="erp://knowledge/SOP-PURCHASE-SCREENSHOT").status_code == 403
    assert "SOP-QUOTE" in rpc(client, h, "resources/read", uri="erp://knowledge/SOP-QUOTE").text
    resp = rpc(client, h, "tools/call", name="find_partner", arguments={"name": "客户A"}).json()["result"]
    assert not resp["isError"] and json.loads(resp["content"][0]["text"]) == resp["structuredContent"]
    assert resp["structuredContent"]["data"]["partners"][0]["id"] == "CUST-A"
    bad = rpc(client, h, "tools/call", name="find_partner", arguments={
        "name": "erp_pat_fake_sensitive", "apiKey": "protected", "password": "protected",
        "_private": "protected", "nested": {"X-Frappe-CSRF-Token": "protected"}})
    assert bad.json()["result"]["isError"] and "protected" not in bad.text
    assert rpc(client, h, "tools/call", name="submit", arguments={}).status_code == 403
    logs = data(client.get(MGMT + "/audit"))["logs"]
    assert logs[0]["httpStatus"] == 403 and logs[0]["protocol"] == "mcp"
    assert "protected" not in str(logs) and "fake_sensitive" not in str(logs)
    assert all(r["tokenId"] == token["tokenId"] for r in logs)
    assert not data(client.get(MGMT + "/audit", headers=OTHER))["logs"]


def test_limit_expiry_mode_and_scope(client, monkeypatch):
    from agent_service.app.agent import connector_tokens

    for bad in ({"rateLimitPerMin": 4}, {"expiresInDays": 366}, {"allowedTools": ["delete"]},
                {"allowedWarehouses": "ALL"}, {"allowDraftRequest": "true"}):
        assert client.post(TOKENS, json={"name": "test", **bad}).status_code == 422
    token, h = issue(client, rateLimitPerMin=5, allowedTools=["find_partner"], allowedWarehouses=["W1"])
    who = data(client.get(BASE + "/whoami", headers=h))
    assert who["scopes"]["warehouses"] == ["W1"] and who["allowedTools"] == ["find_partner"]
    assert call(client, h, "get_context").status_code == 403
    assert data(call(client, h, "find_partner", code="CUST-A"))["status"] == "ok"
    for _ in range(2):
        assert client.get(BASE + "/tools", headers=h).status_code == 200
    assert rpc(client, h, "ping").status_code == 429
    with monkeypatch.context() as patch:
        old = connector_tokens.time.monotonic()
        patch.setattr(connector_tokens, "time", type("Clock", (), {"monotonic": staticmethod(lambda: old + 61)}))
        assert rpc(client, h, "ping").status_code == 200
    with client.app.state.store._connect() as conn:
        conn.execute("UPDATE agent_connector_tokens SET erp_mode='erpnext'")
    assert "CONNECTOR_MODE_MISMATCH" in client.get(BASE + "/whoami", headers=h).text
    with client.app.state.store._connect() as conn:
        conn.execute("UPDATE agent_connector_tokens SET expires_at='2001-01-01T00:00:00+00:00'")
    assert "CONNECTOR_TOKEN_EXPIRED" in client.get(BASE + "/whoami", headers=h).text


def test_business_fields_only_explicit_denials(client, monkeypatch):
    _, h = issue(client)
    monkeypatch.setattr(client.app.state.erp, "agent_catalog", lambda **kw: {"products": [
        {"id": "P", "label": "工具", "costPrice": "11", "purchasePrice": "12", "phone": "123",
         "minimumSale": "13", "api_secret": "protected", "comment": "erp_pat_fake_sensitive",
         "_credentials": "protected", "apiKey": "protected", "password": "protected"}]})
    result = data(call(client, h, "get_item", skus=["P"]))
    assert "protected" not in str(result) and "fake_sensitive" not in str(result)
    item = result["data"]["items"][0]
    assert item["costPrice"] == "11" and item["phone"] == "123" and item["minimumSale"] == "13"
    data(client.put(ROOT + "/permissions/policy/sales_clerk", headers=ADMIN, json={"blockedFields": ["phone", "costPrice"]}))
    item = data(call(client, h, "get_item", skus=["P"]))["data"]["items"][0]
    assert "phone" not in item and "costPrice" not in item and item["purchasePrice"] == "12"
    data(client.put(ROOT + "/permissions/policy/sales_clerk", headers=ADMIN, json={"toolOverrides": {"get_item": False}}))
    assert call(client, h, "get_item", skus=["P"]).status_code == 403


def pending(client, h, **fields):
    prep = data(call(client, h, "prepare_draft", docType="quotation", partnerId="CUST-A", **fields))
    sid, draft = prep["sessionId"], prep["data"]
    ref = draft["draftRef"]
    args = {"draftRef": ref, "version": draft["version"]}
    tool = draft["action"] + "_draft"
    if draft["targetDocId"]:
        args.update(docId=draft["targetDocId"])
    assert call(client, h, tool, sid, **args).status_code == 422
    assert data(call(client, h, "validate_draft", sid, draftRef=ref))["data"]["canRequestConfirm"]
    result = data(call(client, h, tool, sid, **args))
    assert result["status"] == "awaiting_human_confirmation"
    return result


def test_two_stage_and_readback_both_protocols(client):
    token, h = issue(client, allowDraftRequest=True)
    assert not token["readOnly"]
    _, second = issue(client, allowDraftRequest=True)
    result = pending(client, h, message="100件 M8x30内六角螺栓")
    cid = result["confirmationId"]
    path = ROOT + "/confirmations/" + cid + "/decide"
    assert not client.app.state.erp._quotations
    assert not data(client.get(MGMT + "/confirmations", headers=OTHER))["confirmations"]
    card = data(client.get(MGMT + "/confirmations"))["confirmations"][0]
    assert card["status"] == "pending" and card["tokenId"] == token["tokenId"]
    assert client.get(BASE + "/confirmations/" + cid, headers=second).status_code == 403
    assert call(client, second, "get_context", result["sessionId"]).status_code == 403
    for headers in (h, OTHER):
        assert client.post(path, headers=headers, json={"decision": "confirm"}).status_code == 403
    saved = data(client.post(path, json={"decision": "confirm"}))
    assert saved["status"] == "executed" and saved["readBackVerified"]
    again = data(client.post(path, json={"decision": "confirm"}))
    assert again == saved and len(client.app.state.erp._quotations) == 1
    status = data(client.get(BASE + "/confirmations/" + cid, headers=h))
    assert status["status"] == "executed" and status["resultDocId"] == saved["docId"] and status["readBackVerified"]
    assert status["erpPath"].startswith("/app/quotation/")
    updated = pending(client, h, action="update", targetDocId=saved["docId"], message="第一行数量改为120件")
    cid = updated["confirmationId"]
    assert data(client.post(ROOT + "/confirmations/" + cid + "/decide", json={"decision": "confirm"}))["readBackVerified"]
    status = rpc(client, h, "tools/call", name="get_confirmation_status", arguments={"confirmationId": cid})
    assert status.json()["result"]["structuredContent"]["resultDocId"] == saved["docId"]
    assert client.app.state.erp._quotations[saved["docId"]]["lines"][0]["quantity"] == "120"


def test_revocation_before_confirmation(client):
    token, h = issue(client, allowDraftRequest=True)
    result = pending(client, h, message="100件 M8x30内六角螺栓")
    data(client.delete(TOKENS + "/" + token["tokenId"]))
    decision = client.post(ROOT + "/confirmations/" + result["confirmationId"] + "/decide", json={"decision": "confirm"})
    assert decision.status_code == 401 and not client.app.state.erp._quotations


def test_live_personal_auth_and_instant_role_change(settings, monkeypatch):
    seen, roles = [], ["R1销售经办"]

    def whoami(request):
        seen.append(request.headers)
        return httpx.Response(200, json={"data": {"authenticated": True, "user": "employee", "roles": roles,
            "fullName": "员工", "csrfToken": "browser-private", "scopes": {"companies": ["C"], "warehouses": ["A"]}}})

    erp = ErpNextBusinessApiAdapter(settings.erpnext_base_url, "global", "unused")
    resolver = SessionAuthResolver(erpnext_base_url=settings.erpnext_base_url, erp_mode="erpnext",
        http_client=httpx.Client(transport=httpx.MockTransport(whoami)))

    def request(method, path, **kwargs):
        headers = erp._headers(method=method)
        if path == "connector-credentials":
            assert headers["Cookie"] == "sid=employee" and headers["X-Frappe-CSRF-Token"] == "browser-private"
            return {"user": "employee", "apiKey": "personal", "apiSecret": "private-secret"}
        assert headers["Authorization"] == "token personal:private-secret" and "Cookie" not in headers
        assert path.startswith("stock?") and "warehouses=A" in path
        return {"rows": [], "source": "erpnext", "coverage": "A", "complete": True, "asOf": "today"}

    monkeypatch.setattr(erp, "_request", request)
    client = TestClient(create_app(settings=settings, erp_adapter=erp, auth_resolver=resolver), headers={"Cookie": "sid=employee"})
    token, h = issue(client, allowedWarehouses=["A", "B"])
    assert "private-secret" not in str(token)
    with client.app.state.store._connect() as conn:
        encrypted = conn.execute("SELECT encrypted_erp_cred FROM agent_connector_tokens").fetchone()[0]
        assert "private-secret" not in encrypted and "private-secret" in client.app.state.vault.decrypt(encrypted)
    assert data(call(client, h, "get_stock"))["source"] == "erpnext"
    assert call(client, h, "get_stock", warehouses=["B"]).status_code == 403
    roles.clear()
    assert client.get(BASE + "/tools", headers=h).status_code == 403
    assert len(seen) == 4 and all(r["authorization"] == "token personal:private-secret" and "cookie" not in r for r in seen[1:])


def test_analysis_refs_scopes_and_real_links(client):
    _, h = issue(client, allowedWarehouses=["一号仓"])
    res = data(call(client, h, "get_stock", skus=["HW-BOLT-M8X30"]))
    assert {r["warehouse"] for r in res["data"]["rows"]} == {"一号仓"}
    assert all(res[k] for k in ("source", "coverage", "asOf"))
    args = {"sessionId": res["sessionId"], "resultRef": res["resultRef"], "metrics": ["actualQty"]}
    total = rpc(client, h, "tools/call", name="summarize_rows", arguments=args).json()["result"]
    assert not total["isError"] and total["structuredContent"]["data"]["rows"][0]["actualQty"] == "80"
    erp = client.app.state.erp
    erp._orders["SO-1"] = {"id": "SO-1", "orderType": "sales_order", "companyId": erp.default_company_id,
        "lines": [{"warehouse": "一号仓"}], "partnerId": "CUST-A", "status": "draft"}
    doc = data(call(client, h, "search_documents", docType="sales_order"))["data"]["rows"][0]
    assert doc["erpPath"] == "/app/sales-order/SO-1"


def test_mcp_full_catalog_and_cancel(client):
    token = data(client.post(TOKENS, headers={"X-Role": "system_manager"},
                             json={"name": "全目录", "allowDraftRequest": True}))
    h = {"Authorization": "Bearer " + token["plainToken"]}
    assert len(data(client.get(BASE + "/tools", headers=h))["tools"]) == 37
    _, h = issue(client, allowDraftRequest=True)
    result = pending(client, h, message="100件 M8x30内六角螺栓")
    cid = result["confirmationId"]
    assert data(client.post(ROOT + "/confirmations/" + cid + "/decide", json={"decision": "cancel"}))["status"] == "cancelled"
    assert data(client.get(BASE + "/confirmations/" + cid, headers=h))["status"] == "cancelled"
    assert not client.app.state.erp._quotations
