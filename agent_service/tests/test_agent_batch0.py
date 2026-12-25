"""v2.1 Batch 0. No ERPNext site, model credentials or shared files are required."""

from collections import Counter
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from agent_service.app.agent.permissions import evaluate_effective_permissions, is_permitted
from agent_service.app.agent.registry import LEGACY_TOOL_MAP, TOOL_CATALOG
from agent_service.app.auth import (SessionAuthResolver, get_current_actor_context, map_erp_roles_to_primary,
                                    reset_current_actor_context, set_current_actor_context)
from agent_service.app.config import Settings
from agent_service.app.erp.erpnext import ErpNextBusinessApiAdapter
from agent_service.app.erp.port import ErpAdapterError
from agent_service.app.erp.synthetic import SyntheticErpAdapter
from agent_service.app.main import create_app

ME = "/api/v2/agent/permissions/me"
POLICY = "/api/v2/agent/permissions/policy"
WHO = "/api/v2/auth/whoami"
SALES = {"X-Operator": "sales", "X-Role": "sales_clerk"}
BUYER = {"X-Operator": "buyer", "X-Role": "purchase_clerk"}
ADMIN = {"X-Operator": "owner", "X-Role": "director"}
MULTI = {**SALES, "X-Roles": "sales_clerk,warehouse_clerk"}
WAREHOUSE = {"X-Operator": "warehouse", "X-Role": "warehouse_clerk"}
UNMAPPED = {"X-Operator": "unknown_user"}


@pytest.fixture
def settings(tmp_path):
    return Settings(tmp_path, tmp_path / "data.db", tmp_path / "exports", tmp_path / ".key",
                    "synthetic", "http://erp.invalid", "", "", "", ("*",))


@pytest.fixture
def client(settings):
    settings.export_dir.mkdir()
    return TestClient(create_app(settings=settings))


def dispatch(client, actor, message="把所有A类热销商品库存按现存数量升序整理并导出表格"):
    res = client.post("/api/v2/chat/dispatch", headers=actor, data={"message": message})
    assert res.status_code == 200, res.text
    return res.json()["data"]["data"]


def policy(client, **updates):
    res = client.put(POLICY + "/sales_clerk", headers=ADMIN, json=updates)
    assert res.status_code == 200, res.text
    return res.json()["data"]


def test_catalog_and_policy_contract(client):
    data = client.get(POLICY, headers=ADMIN).json()["data"]
    assert Counter(t["batch"] for t in data["catalog"]) == {"A": 12, "B": 13, "C": 8, "D": 3}
    assert len({t["toolId"] for t in TOOL_CATALOG}) == 36
    assert all(t["enabledInBatch"] is True and t["inputSchema"]["additionalProperties"] is False for t in TOOL_CATALOG)
    assert {t["toolId"] for t in TOOL_CATALOG if t["riskLevel"] == "L3"} == {"create_draft", "update_draft"}
    assert not any(t["retryable"] for t in TOOL_CATALOG if t["riskLevel"] == "L3")
    assert len(data["l4NativeOnly"]) == 7 and len(LEGACY_TOOL_MAP) == 6
    for action in data["l4NativeOnly"]:
        r = client.put(POLICY + "/director", json={"toolOverrides": {action["action"]: True}}, headers=ADMIN)
        assert r.status_code == 422 and r.json()["detail"]["code"] == "L4_ACTION_FORBIDDEN"
    assert len(data["roles"]) == 11
    assert client.get(POLICY, headers={"X-Role": "system_manager", "X-Operator": "admin"}).status_code == 200
    for r in (client.get(POLICY, headers=SALES), client.put(POLICY + "/director", headers=SALES, json={})):
        assert r.status_code == 403 and r.json()["detail"]["code"] == "ADMIN_REQUIRED"
    r = client.put(POLICY + "/R1采购经办", headers=ADMIN, json={"toolOverrides": {"resolve_price": {"enabled": True}}})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "CANNOT_EXCEED_ERP_PERMISSION"
    assert not client.get(POLICY, headers=ADMIN).json()["data"]["changeLogs"]


@pytest.mark.parametrize("headers,role,allowed,denied", [
    (SALES, "sales_clerk", "resolve_price", "check_purchase_image"),
    (BUYER, "purchase_clerk", "suggest_restock", "resolve_price"),
    (WAREHOUSE, "warehouse_clerk", "get_stock", "create_draft"),
    (MULTI, "sales_clerk", "calculate_quote", "suggest_restock"),
])
def test_erp_grants(client, headers, role, allowed, denied):
    data = client.get(ME, headers=headers).json()["data"]
    assert data["actor"]["role"] == role
    assert data["summary"]["enabledInCurrentBatch"] == 36
    assert is_permitted(data, allowed) and not is_permitted(data, denied)
    assert all(tool["denialReason"] for tool in data["tools"] if not tool["effectiveAllowed"])


@pytest.mark.parametrize("headers", [UNMAPPED, {**SALES, "X-Role": "unknown"},
                                     {**MULTI, "X-Role": "unmapped"}, {"X-Operator": "sales_clerk_01", "X-Roles": ""}])
def test_unmapped_has_no_business_access(client, headers):
    assert map_erp_roles_to_primary(["Employee"]) == "unmapped"
    actor = client.get(WHO, headers=headers).json()["data"]
    assert actor["role"] == "unmapped" and actor["canonicalRoles"] == []
    assert client.get(ME, headers=headers).json()["data"]["summary"]["permittedToolsCount"] == 0
    assert client.get("/api/v1/erp/quotation-options", headers=headers).status_code == 403
    assert client.post("/api/v2/chat/dispatch", headers=headers, data={"message": "库存"}).status_code == 403
    assert client.get(WHO).json()["data"]["role"] == "sales_clerk"


def test_role_union_and_scope_intersection(client):
    headers = {**MULTI, "X-Warehouses": "North,South"}
    actor = client.get(WHO, headers=headers).json()["data"]
    assert actor["canonicalRoles"] == ["R1销售经办", "R1库存经办"]
    policy(client, allowedWarehouses=["East", "North"], blockedFields=["salesPrice"], allowSanitizedLlm=False)
    store = client.app.state.store
    perm = evaluate_effective_permissions(actor, store, {"readOnly": True}, {"warehouse": "North"})
    assert perm["scopes"]["warehouses"] == ["North"]
    assert not perm["summary"]["allowSanitizedLlm"]
    assert not any(t["permitted"] for t in perm["tools"] if t["riskLevel"] == "L3")
    assert is_permitted(perm, "get_stock")
    for scope in ({"warehouse": "South"}, {"warehouse": "East"}, {"ownerOperator": "buyer"},
                  {"allowedRoles": ["R1采购经办"]}):
        assert not is_permitted(evaluate_effective_permissions(actor, store, resource_scope=scope), "get_stock")
    assert not is_permitted(evaluate_effective_permissions(actor, store, resource_scope={"docType": "Purchase Order"}), "create_draft")
    assert client.get("/api/v2/documents/purchase_order/unknown/files", headers=SALES).status_code == 403
    assert client.get("/api/v2/documents/purchase_order/unknown/files", headers=MULTI).status_code == 404


def test_cross_account_plan_trace_export_and_revocation(client):
    rec = dispatch(client, SALES)
    url = "/api/v2/plans/" + rec["id"]
    assert client.get("/api/v2/plans", headers=BUYER).json()["data"]["plans"] == []
    for actor in (BUYER, ADMIN):
        for res in (client.get(url, headers=actor), client.post(url + "/execute", headers=actor),
                    client.post(url + "/reanalyze", headers=actor, json={"feedback": "重新整理"})):
            assert res.status_code == 403 and res.json()["detail"]["code"] == "PLAN_OWNER_MISMATCH"
    r = client.post("/api/v2/shortcuts", headers=BUYER,
                    json={"title": "私有", "promptTemplate": "整理库存", "intentId": rec["id"]})
    assert r.status_code == 403
    result = client.post(url + "/execute", headers=SALES).json()["data"]
    download = result["exportDownloadUrl"]
    assert client.get(download, headers=BUYER).status_code == 403
    assert client.get(download, headers=ADMIN).status_code == 200
    assert client.get(download, headers=SALES).status_code == 200
    trace = "/api/v2/traces/" + result["trace"]["id"]
    assert client.get(trace, headers=BUYER).status_code == 403
    assert client.get(trace, headers=SALES).status_code == 200
    assert client.get("/api/v2/traces", headers=BUYER).json()["data"]["traces"] == []
    assert len(client.get("/api/v2/traces", headers=ADMIN).json()["data"]["traces"]) == 1
    for path in (url, download, "/api/v2/traces", "/api/v2/computer-use/tasks"):
        assert client.get(path).status_code == 401
    old = client.get(WHO, headers=SALES).json()["data"]["policyVersion"]
    pending = dispatch(client, SALES)
    update = policy(client, canExport=False, note="apiKey=confidential")
    assert update["policyVersion"] == old + 1
    assert update["changeLog"]["before"]["canExport"] and not update["changeLog"]["after"]["canExport"]
    assert update["changeLog"]["diff"] == [{"field": "canExport", "before": True, "after": False}]
    assert "confidential" not in client.get(POLICY, headers=ADMIN).text
    assert client.get(download, headers=SALES).status_code == 403
    assert client.get(trace, headers=SALES).status_code == 403
    assert client.get("/api/v2/traces", headers=SALES).json()["data"]["traces"] == []
    assert client.post(f"/api/v2/plans/{pending['id']}/execute", headers=SALES).status_code == 403
    assert not client.get(url, headers=SALES).json()["data"]["plan"]["canExecute"]
    policy(client, canExport=True, toolOverrides={"get_stock": {"enabled": False, "requireConfirm": True, "dataScopeNote": "暂停"}})
    assert client.post(url + "/execute", headers=SALES).status_code == 403
    assert client.get(download, headers=SALES).status_code == 403
    assert not dispatch(client, SALES)["plan"]["canExecute"]


def test_computer_use_owner_and_screenshot(client):
    task = dispatch(client, SALES, "用受控浏览器打开 http://127.0.0.1:8080/app/query-report 导出报表并正式提交")
    base = "/api/v2/computer-use/tasks"
    assert client.get(base, headers=BUYER).json()["data"]["tasks"] == []
    for path in (base + "/" + task["id"], task["snapshots"][0]["imageUrl"]):
        assert client.get(path, headers=BUYER).status_code == 403
        assert client.get(path, headers=SALES).status_code == 200
    assert client.get("/api/v2/evolution/overview", headers=SALES).status_code == 403


class SessionStub:
    active = True
    roles = ["R1采购经办", "R1库存经办"]

    def get(self, url, headers, timeout):
        assert url.endswith("/api/business/v1/whoami")
        return SimpleNamespace(status_code=200 if self.active else 401, json=lambda: {"data": {
            "authenticated": True, "user": "real", "roles": self.roles, "primaryRole": "system_manager",
            "csrfToken": "private-csrf", "scopes": {"companies": ["C"], "warehouses": ["WH"]},
        }})


def test_no_spoof_no_stale_session(settings):
    stub = SessionStub()
    resolver = SessionAuthResolver(erpnext_base_url=settings.erpnext_base_url, erp_mode="erpnext", http_client=stub)
    client = TestClient(create_app(settings=settings, auth_resolver=resolver))
    forged = {"X-Role": "system_manager", "X-Operator": "admin", "X-Roles": "director", "X-Warehouses": "other"}
    assert client.get(WHO, headers=forged).status_code == 401
    assert client.get(WHO, headers={**forged, "cookie": "sid=Guest"}).status_code == 401
    headers = {**forged, "cookie": "sid=real-private"}
    data = client.get(WHO, headers=headers).json()["data"]
    assert data["role"] == "purchase_clerk" and not data["allowRoleSwitch"]
    assert data["operator"] == "real" and data["scopes"]["warehouses"] == ["WH"]
    assert client.get(POLICY, headers=headers).status_code == 403
    for path in (WHO, ME):
        res = client.get(path, headers=headers)
        assert "real-private" not in res.text and "private-csrf" not in res.text
    assert client.get("/api/v2/documents/quotation/q/files/x/stream?role=system_manager&operator=admin", headers=headers).status_code == 403
    stub.roles = ["Employee"]
    assert client.get(WHO, headers=headers).json()["data"]["role"] == "unmapped"
    stub.active = False
    for path in (WHO, "/api/v2/evolution/overview", "/api/v2/plans", "/api/v2/computer-use/tasks", ME):
        assert client.get(path, headers=headers).status_code == 401
    assert get_current_actor_context() is None


def test_erp_session_headers_and_context_isolation():
    resolver = SessionAuthResolver(erpnext_base_url="http://erp.invalid", erp_mode="synthetic", http_client=SessionStub())
    adapter = ErpNextBusinessApiAdapter("http://erp.invalid", "shared", "secret")
    identity = resolver.resolve(cookie_header="sid=private")
    token = set_current_actor_context(identity)
    try:
        assert adapter._headers()["Cookie"] == "sid=private"
        assert "Authorization" not in adapter._headers()
        headers = adapter._headers(method="POST")
        assert headers["X-Frappe-CSRF-Token"] == "private-csrf"
        identity["_csrfToken"] = ""
        with pytest.raises(ErpAdapterError, match="安全令牌"):
            adapter._headers(method="PUT")
    finally:
        reset_current_actor_context(token)
    assert get_current_actor_context() is None
    token = set_current_actor_context(resolver.resolve(x_operator="unknown_user"))
    try:
        with pytest.raises(ErpAdapterError) as exc:
            adapter._headers()
        assert exc.value.status_code == 401
        with pytest.raises(ErpAdapterError) as exc:
            SyntheticErpAdapter().get_quotation_options(operator="forged", role="system_manager")
        assert exc.value.status_code == 403 and exc.value.code == "FORBIDDEN"
    finally:
        reset_current_actor_context(token)


def test_fastapi_forwards_session_for_v1_read_and_write(settings):
    from unittest.mock import patch

    stub = SessionStub()
    stub.roles = ["R1销售经办"]
    auth = SessionAuthResolver(erpnext_base_url=settings.erpnext_base_url, erp_mode="erpnext", http_client=stub)
    adapter = ErpNextBusinessApiAdapter(settings.erpnext_base_url, "shared", "secret")
    client = TestClient(create_app(settings=settings, auth_resolver=auth, erp_adapter=adapter))
    assert client.get("/api/v1/erp/quotation-options", headers=ADMIN).status_code == 401
    seen = []

    def upstream(method, url, headers, json):
        seen.append((method, url, headers))
        payload = {"defaults": {"companyId": "C", "transactionDate": "2026-12-22"}} if method == "GET" else {"price": "2"}
        return SimpleNamespace(status_code=200, json=lambda: {"data": payload})

    with patch("agent_service.app.erp.erpnext.httpx.Client") as http:
        http.return_value.__enter__.return_value.request.side_effect = upstream
        res = client.post("/api/v1/erp/price-quote", headers={**ADMIN, "Cookie": "sid=private"},
                          json={"customerId": "C1", "productId": "SKU1"})
    assert res.status_code == 200 and res.json()["data"]["price"] == "2"
    assert [(method, url.rsplit("/", 1)[1]) for method, url, _ in seen] == [
        ("GET", "quotation-options"), ("POST", "price-quote"),
    ]
    assert all(h["Cookie"] == "sid=private" and "Authorization" not in h for _, _, h in seen)
    assert "X-Frappe-CSRF-Token" not in seen[0][2]
    assert seen[1][2]["X-Frappe-CSRF-Token"] == "private-csrf"
    assert "private" not in res.text


def test_preview_download_rechecks_policy_and_roles(client):
    q = dispatch(client, SALES, "给客户A报价 100件 M8x30内六角螺栓")["quotation"]["id"]
    base = f"/api/v2/documents/quotation/{q}/files"
    assert client.get(base, headers=BUYER).status_code == 403
    assert client.get(base, headers={**BUYER, "X-Roles": "sales_clerk"}).status_code == 200
    stream = base + "/fixed_xlsx/stream"
    assert client.get(stream, headers=SALES).status_code == 200
    policy(client, canExport=False)
    assert client.get(stream, headers=SALES).status_code == 403
    assert client.get(f"/api/v1/quotations/{q}/export.xlsx", headers=SALES).status_code == 403
    policy(client, toolOverrides={"preview_document": False})
    assert client.get(base, headers=SALES).status_code == 403


def test_demo_union_preserves_price_separation_and_pending_po_guard(client):
    options = "/api/v1/erp/quotation-options"
    assert client.get(options, headers=WAREHOUSE).status_code == 403
    assert "costPrice" not in client.get(options, headers=SALES).json()["data"]["products"][0]
    dual = {**SALES, "X-Roles": "purchase_clerk"}
    assert "costPrice" in client.get(options, headers=dual).json()["data"]["products"][0]
    pending = dispatch(client, dual, "帮我筛选低库存并自动下采购批量补货")
    assert pending["plan"]["canExecute"]
    path = f"/api/v2/plans/{pending['id']}/execute"
    assert client.post(path, headers=SALES).status_code == 403
    policy(client, toolOverrides={"create_draft": False})
    assert client.post(path, headers=dual).status_code == 403


def test_read_only_reanalysis_cannot_authorize_purchase(client):
    pending = dispatch(client, BUYER, "只查库存，不要自动下采购批量补货")
    assert pending["plan"]["readOnly"] and not pending["plan"]["canExecute"]
    assert client.post(f"/api/v2/plans/{pending['id']}/execute", headers=BUYER).status_code == 403


def test_policy_persists_and_audit_drops_sensitive_values(client, settings):
    result = policy(client, blockedFields=["costPrice"], canExport=False)
    restarted = TestClient(create_app(settings=settings))
    me = restarted.get(ME, headers=SALES).json()["data"]
    assert me["policyVersion"] == result["policyVersion"] and not me["summary"]["canExport"]
    store = restarted.app.state.store
    token = set_current_actor_context({**me["actor"], "_blockedFields": me["blockedFields"]})
    try:
        store.record_audit("sales", "sales_clerk", "read", "item", "demo", "OK",
                           {"nested": {"costPrice": 100, "cookie": "hidden", "apiKey": "hidden",
                                       "_csrfToken": "hidden", "quantity": 2}})
    finally:
        reset_current_actor_context(token)
    assert store.list_audit_logs()[0]["detail"] == {"nested": {"quantity": 2}}
    assert restarted.get("/api/v1/audit-logs", headers=BUYER).json()["data"]["logs"] == []


@pytest.mark.parametrize("role,enabled", [
    ("sales_clerk", False), ("purchase_clerk", False), ("warehouse_clerk", False),
    ("sales_manager", True), ("purchase_manager", True), ("director", True), ("system_manager", True),
])
def test_analytics_defaults(client, role, enabled):
    data = client.get(ME, headers={"X-Operator": "fixture", "X-Role": role}).json()["data"]
    assert is_permitted(data, "query_erp_report")
    assert is_permitted(data, "run_analysis_sandbox") is enabled


@pytest.mark.parametrize("role,code,admin", [
    ("企业主管", "enterprise_director", True),
    ("财务与采购负责人", "enterprise_finance_purchase", True),
    ("仓库负责人", "enterprise_warehouse", False),
    ("业务员", "enterprise_clerk", False),
])
def test_enterprise_permissions(client, role, code, admin):
    headers = {"X-Operator": "demo", "X-Role": code}
    data = client.get(ME, headers=headers).json()["data"]
    actor = data["actor"]
    assert actor["role"] == code and actor["isAdmin"] is admin
    assert map_erp_roles_to_primary([role] + (["System Manager"] if admin else [])) == code
    policies = client.get(POLICY, headers=ADMIN).json()["data"]["roles"]
    assert next(p for p in policies if p["roleCode"] == code)["zhLabel"] == role
    assert client.get(POLICY, headers=headers).status_code == (200 if admin else 403)
    if admin:
        assert data["summary"]["permittedToolsCount"] == 36
    elif role == "业务员":
        assert all(is_permitted(data, tool) for tool in ("resolve_price", "suggest_restock", "create_draft"))
        assert not is_permitted(data, "run_analysis_sandbox")
    else:
        assert all(is_permitted(data, tool) for tool in ("get_stock", "get_shipments", "get_backorders"))
        assert not is_permitted(data, "create_draft") and not is_permitted(data, "calculate_quote")
    store = client.app.state.store
    for dt in ("purchase_order", "screenshot_purchase"):
        scoped = evaluate_effective_permissions(actor, store, {}, {"docType": dt})
        assert is_permitted(scoped, "search_documents")
    limited = evaluate_effective_permissions(actor, store, {"readOnly": True}, {"docType": "quotation"})
    assert not is_permitted(limited, "create_draft")
    denied = evaluate_effective_permissions(actor, store, {}, {"allowedRoles": ["R1销售经理"]})
    assert denied["summary"]["permittedToolsCount"] == 0


def test_unmapped_finance_role(client):
    assert map_erp_roles_to_primary(["R1财务经办"]) == "unmapped"
    actor = {"authenticated": True, "canonicalRoles": ["R1财务经办"]}
    data = evaluate_effective_permissions(actor, client.app.state.store)
    assert data["summary"]["permittedToolsCount"] == 0
