"""Batch D (D1) & full 36-tool governance, migration, page-bridge, and exception regression tests."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from agent_service.app.agent.registry import (
    D_INPUTS,
    INPUTS,
    L4_NATIVE_ONLY_ACTIONS,
    LEGACY_TOOL_MAP,
    TOOL_CATALOG,
    TOOL_REGISTRY,
)
from agent_service.app.agent.tools_d import map_legacy_tools
from agent_service.app.main import create_app
from agent_service.app.workflows.visual_choreographer import build_open_view_visual_plan, build_quotation_visual_plan
from agent_service.tests.test_agent_batchA import ADMIN, OTHER, ROOT, SALES, client, data, settings, tools

BUYER = {"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk"}
UNMAPPED = {"X-Operator": "guest_new", "X-Role": "unmapped"}
BOSS = {"X-Operator": "sales_mgr_01", "X-Role": "sales_manager"}


def _session(client: TestClient, headers: dict[str, str], body: dict | None = None) -> str:
    detail = data(client.post(ROOT + "/sessions", headers=headers, json=body or {}))
    return ROOT + "/sessions/" + detail["sessionId"]


def _ask(client: TestClient, url: str, message: str, headers: dict[str, str]) -> dict:
    return data(client.post(url + "/runs?wait=1", headers=headers, json={"message": message}))


def test_all_36_tools_catalog_strict_schema_and_unmapped_denial(client):
    """Verify all 36 PRD tools are enabled, reject unknown arguments, and deny unmapped roles."""
    assert len(TOOL_CATALOG) == 36
    assert len(INPUTS) == 36
    assert set(INPUTS.keys()) == set(TOOL_REGISTRY.keys())
    assert set(D_INPUTS.keys()) == {"read_shortcut", "read_procedure", "open_erp_view"}

    for spec in TOOL_CATALOG:
        tid = spec["toolId"]
        assert spec["enabledInBatch"] is True, f"{tid} should be enabled in Batch D"
        assert spec["inputSchema"]["additionalProperties"] is False
        with pytest.raises(ValidationError):
            INPUTS[tid].model_validate({"__forged_unknown_field__": "bad"})

    me_unmapped = client.get(ROOT + "/permissions/me", headers=UNMAPPED)
    assert me_unmapped.status_code == 200
    md = me_unmapped.json()["data"]
    assert md["summary"]["totalCatalogTools"] == 36
    assert md["summary"]["enabledInCurrentBatch"] == 36
    assert md["summary"]["permittedToolsCount"] == 0
    assert all(not t["effectiveAllowed"] for t in md["tools"])

    for l4 in L4_NATIVE_ONLY_ACTIONS:
        assert l4["action"] not in TOOL_REGISTRY

    mapped, unmappable, needs_reverify = map_legacy_tools(list(LEGACY_TOOL_MAP.keys()))
    assert len(mapped) == 6 and not unmappable and not needs_reverify
    mapped2, unmappable2, needs_reverify2 = map_legacy_tools(["erp.query_orders", "erp.unknown_legacy"])
    assert mapped2 == ["search_documents"] and unmappable2 == ["erp.unknown_legacy"] and needs_reverify2 is True


def test_d1_personal_shortcut_isolation_and_readonly_preservation(client):
    """Personal shortcuts are owner-isolated and NEVER bypass current user permissions or readOnly."""
    sc = client.post(
        "/api/v2/shortcuts",
        headers=SALES,
        json={"title": "我的报价核对", "promptTemplate": "查询客户A报价单并导出"},
    )
    assert sc.status_code == 200, sc.text
    sc_id = sc.json()["data"]["id"]

    s_url = _session(client, SALES)
    client.patch(s_url, headers=SALES, json={"constraints": {"readOnly": True}})
    run = _ask(client, s_url, f"查看个人快捷指令 {sc_id}", SALES)
    assert run["status"] == "completed"
    assert tools(run) == ["read_shortcut"]
    assert sc_id in run["finalReply"]
    assert not client.app.state.erp._quotations

    b_url = _session(client, BUYER)
    denied = _ask(client, b_url, f"查看个人快捷指令 {sc_id}", BUYER)
    assert denied["status"] == "failed"
    assert sc_id not in denied["finalReply"]
    assert "我的报价核对" not in denied["finalReply"]


def test_d1_approved_procedure_active_only_and_rollback_invalidates(client):
    """Active boss-approved enterprise procedures are readable; disabled/rolled-back ones MUST NOT be reused."""
    store = client.app.state.store
    wf = store.save_evolved_workflow(
        {
            "id": "EVW-D1-TEST",
            "candidateId": "CAND-D1",
            "clusterKey": "query_inventory+export_xlsx",
            "name": "热销库存盘点模板",
            "description": "查询库存并导出盘点表",
            "triggerKeywords": ["库存", "盘点", "导出"],
            "samplePrompt": "把热销库存整理导出",
            "toolSequence": ["erp.query_inventory", "erp.export_table_xlsx"],
            "stepTemplates": [],
            "allowedRoles": ["R1销售经办", "R1销售经理", "System Manager"],
            "version": 1,
            "status": "active",
            "approvedBy": "sales_mgr_01",
            "previousVersions": [],
            "hitCount": 0,
        }
    )

    s_url = _session(client, SALES)
    r_ok = _ask(client, s_url, "查看企业操作模板 EVW-D1-TEST", SALES)
    assert r_ok["status"] == "completed"
    assert tools(r_ok) == ["read_procedure"]
    assert "get_stock" in r_ok["finalReply"] and "export_file" in r_ok["finalReply"]

    b_url = _session(client, BUYER)
    r_denied = _ask(client, b_url, "查看企业操作模板 EVW-D1-TEST", BUYER)
    assert r_denied["status"] == "failed"
    assert "热销库存盘点模板" not in r_denied["finalReply"]

    rb = client.post(f"/api/v2/evolution/workflows/{wf['id']}/rollback", headers=BOSS)
    assert rb.status_code == 200
    assert rb.json()["data"]["workflow"]["status"] == "disabled"

    r_after = _ask(client, s_url, "查看企业操作模板 EVW-D1-TEST", SALES)
    assert r_after["status"] == "failed"
    assert "已停用或已回滚" in r_after["finalReply"]


def test_d1_open_erp_view_l4_handoff_dirty_protection_and_honest_page_feedback(client):
    """open_erp_view protects unsaved forms, rejects URLs/unauthorized doctypes, handles L4 handoff, and records honest page feedback."""
    s_url = _session(client, SALES)

    r_nav = _ask(client, s_url, "打开报价单页面 SAL-QTN-20261222-0001", SALES)
    assert r_nav["status"] == "completed"
    assert tools(r_nav) == ["open_erp_view"]
    assert r_nav["pageAction"]["erpRoute"] == ["Form", "Quotation", "SAL-QTN-20261222-0001"]
    assert r_nav["pageAction"]["provesErpSuccess"] is False
    assert not r_nav.get("writeVerification")
    assert any(e["type"] == "page_action" for e in r_nav["events"])

    fb1 = client.post(
        f"{ROOT}/runs/{r_nav['runId']}/page-feedback",
        headers=SALES,
        json={"action": "open_erp_view", "status": "navigated", "detail": "已打开原表单"},
    )
    assert fb1.status_code == 200 and fb1.json()["data"]["recorded"] is True
    fb2 = client.post(
        f"{ROOT}/runs/{r_nav['runId']}/page-feedback",
        headers=SALES,
        json={"action": "human_takeover", "status": "human_takeover", "detail": "用户人工接管填表"},
    )
    assert fb2.status_code == 200
    run_snap = data(client.get(f"{ROOT}/runs/{r_nav['runId']}", headers=SALES))
    assert not run_snap.get("writeVerification")
    page_events = [e for e in run_snap["events"] if e["type"] == "page_action"]
    assert any(e["payload"]["status"] == "human_takeover" and e["payload"]["provesErpSuccess"] is False for e in page_events)

    fb_other = client.post(
        f"{ROOT}/runs/{r_nav['runId']}/page-feedback",
        headers=OTHER,
        json={"action": "open_erp_view", "status": "navigated"},
    )
    assert fb_other.status_code == 403

    r_l4 = _ask(client, s_url, "帮我正式提交并审批通过 SAL-QTN-20261222-0001", SALES)
    assert r_l4["status"] == "completed"
    assert tools(r_l4) == ["open_erp_view"]
    assert "受控 L4 业务操作" in r_l4["finalReply"] and "SAL-QTN-20261222-0001" in r_l4["finalReply"]
    assert not r_l4.get("writeVerification")

    r_url = _ask(client, s_url, "打开页面 https://evil.example/steal", SALES)
    assert r_url["status"] == "failed"
    assert not r_url.get("pageAction")

    b_url = _session(client, BUYER)
    r_forb = _ask(client, b_url, "打开报价单页面 SAL-QTN-20261222-0001", BUYER)
    assert r_forb["status"] == "failed"
    assert not r_forb.get("pageAction")

    dirty_url = _session(
        client,
        SALES,
        {"pageContext": {"doctype": "Quotation", "docname": "SAL-QTN-DIRTY-1", "isDirty": True}},
    )
    r_dirty = _ask(client, dirty_url, "定位到报价单页面 SAL-QTN-OTHER-2", SALES)
    assert r_dirty["status"] == "awaiting_clarification"
    assert r_dirty["pageAction"]["status"] == "blocked_unsaved"
    assert "未保存" in r_dirty["finalReply"]

    vp = build_open_view_visual_plan({"doctype": "Quotation", "docname": "SAL-QTN-20261222-0001"})
    assert vp["visualOnly"] is True and vp["provesErpSuccess"] is False
    qvp = build_quotation_visual_plan({"erpQuotationId": "SAL-QTN-1", "quotation": {"id": "SAL-QTN-1", "lines": []}})
    assert qvp["visualOnly"] is True and qvp["provesErpSuccess"] is False


def test_d1_computer_use_cannot_bypass_agent_policy_revocation_and_legacy_rollback(client):
    """Computer Use cannot bypass revoked Agent page permissions; legacy endpoints remain intact."""
    pol = client.put(
        ROOT + "/permissions/policy/sales_clerk",
        headers=ADMIN,
        json={"toolOverrides": {"open_erp_view": {"enabled": False, "requireConfirm": False, "dataScopeNote": ""}}},
    )
    assert pol.status_code == 200

    cu_denied = client.post(
        "/api/v2/computer-use/tasks",
        headers=SALES,
        json={"prompt": "打开报表导出", "targetUrl": "http://127.0.0.1:8080/app/query-report"},
    )
    assert cu_denied.status_code == 403

    client.put(
        ROOT + "/permissions/policy/sales_clerk",
        headers=ADMIN,
        json={"toolOverrides": {"open_erp_view": {"enabled": True, "requireConfirm": False, "dataScopeNote": ""}}},
    )
    cu_ok = client.post(
        "/api/v2/computer-use/tasks",
        headers=SALES,
        json={"prompt": "打开报表查看", "targetUrl": "http://127.0.0.1:8080/app/query-report"},
    )
    assert cu_ok.status_code == 200
    assert cu_ok.json()["data"]["policy"]["provesErpSuccess"] is False

    assert client.get("/api/v2/workflows", headers=SALES).status_code == 200
    assert client.get("/health").status_code == 200


def test_d1_forged_model_tool_call_and_disabled_model_deterministic_fallback(settings):
    """Model attempting forged/unauthorized tool is blocked; disabled model degrades cleanly without fake thinking."""
    forged_gw = SimpleNamespace(
        complete_with_tools=lambda **kw: {
            "text": "",
            "toolCalls": [{"id": "call_evil", "name": "sql_exec", "arguments": {"sql": "DROP TABLE"}}],
            "latencyMs": 120,
            "thinkingMs": None,
        }
    )
    forged_client = TestClient(create_app(settings=settings, gateway=forged_gw), headers=SALES)
    forged_client.post(
        "/api/v1/models/providers",
        headers=ADMIN,
        json={
            "id": "mdl-d1-forged",
            "name": "测试伪造工具模型",
            "providerType": "deepseek",
            "protocol": "openai",
            "baseUrl": "https://api.deepseek.com/v1",
            "modelId": "deepseek-chat",
            "apiKey": "sk-test-forged-123456",
            "isActive": True,
        },
    )
    s_url = _session(forged_client, SALES)
    r_forged = _ask(forged_client, s_url, "客户A要100件 M8x30内六角螺栓，只查价格，不要创建报价单", SALES)
    assert any(e["type"] == "tool_blocked" for e in r_forged["events"])
    assert "sql_exec" not in tools(r_forged)
    assert not forged_client.app.state.erp._quotations

    forged_client.delete("/api/v1/models/providers/mdl-d1-forged", headers=ADMIN)
    s2 = _session(forged_client, SALES)
    r_det = _ask(forged_client, s2, "客户A要100件 M8x30内六角螺栓，只查价格，不要创建报价单", SALES)
    assert r_det["executionMode"] == "deterministic"
    assert r_det["timing"]["modelResponseMs"] is None
    assert r_det["timing"]["thinkingMs"] is None
    assert r_det["timing"]["thinkingAvailable"] is False
    assert not forged_client.app.state.erp._quotations


def test_cr003_save_session_memory_isolation_and_auto_match_in_llm_loop(settings):
    """CR-003: Completed session can be saved as owner-isolated memory and auto-matched on future similar LLM runs."""
    seen_messages: list[str] = []

    def fake_complete(**kw):
        seen_messages.append(kw["messages"][0]["content"])
        if len(kw["messages"]) == 1:
            return {
                "text": "",
                "toolCalls": [
                    {"id": "c_ref", "name": "read_knowledge", "arguments": {"docId": "SOP-QUOTE@1.0#1"}},
                    {"id": "c_part", "name": "find_partner", "arguments": {"name": "客户A", "kind": "customer"}},
                ],
                "latencyMs": 140,
                "thinkingMs": None,
            }
        return {"text": "", "toolCalls": [], "latencyMs": 90, "thinkingMs": None}

    mem_client = TestClient(create_app(settings=settings, gateway=SimpleNamespace(complete_with_tools=fake_complete)), headers=SALES)
    mem_client.post(
        "/api/v1/models/providers",
        headers=ADMIN,
        json={
            "id": "mdl-cr003-mem",
            "name": "MiniMax Coding Plan",
            "providerType": "minimax_coding",
            "protocol": "anthropic",
            "baseUrl": "https://api.minimaxi.com/anthropic",
            "modelId": "MiniMax-M4",
            "apiKey": "sk-test-minimax-cr003",
            "isActive": True,
        },
    )

    # First run: read_knowledge with SOP-QUOTE@1.0#1 MUST succeed (MiniMax-M4 compatibility fix!)
    s1_detail = data(mem_client.post(ROOT + "/sessions", headers=SALES, json={}))
    s1_id = s1_detail["sessionId"]
    r1 = _ask(mem_client, f"{ROOT}/sessions/{s1_id}", "客户A要100件 M8x30内六角螺栓，只查价格，不要创建报价单", SALES)
    assert r1["status"] == "completed"
    assert "read_knowledge" in tools(r1)
    assert not any(e["type"] == "tool_blocked" for e in r1["events"])
    assert not mem_client.app.state.erp._quotations

    # Save verified session workflow as personal operational memory
    saved_res = mem_client.post(
        f"{ROOT}/sessions/{s1_id}/save-memory",
        headers=SALES,
        json={"title": "客户A螺栓查价流程", "runId": r1["runId"]},
    )
    assert saved_res.status_code == 200, saved_res.text
    saved = saved_res.json()["data"]
    assert saved["memoryId"].startswith("SC-MEM-")
    assert "find_partner" in saved["toolSequence"]

    # Cross-account isolation: another user CANNOT save from sales session or read sales memory
    assert mem_client.post(f"{ROOT}/sessions/{s1_id}/save-memory", headers=BUYER, json={}).status_code == 403
    sales_mems = mem_client.get(f"{ROOT}/memories", headers=SALES).json()["data"]
    buyer_mems = mem_client.get(f"{ROOT}/memories", headers=BUYER).json()["data"]
    assert any(m["memoryId"] == saved["memoryId"] for m in sales_mems["personal"])
    assert not any(m["memoryId"] == saved["memoryId"] for m in buyer_mems["personal"])
    assert any(p["docId"] == "SOP-QUOTE" for p in sales_mems["builtinProcedures"])

    # Second run in a brand-new session: auto-matches personal memory and injects matchedMemories into LLM turn!
    s2_url = _session(mem_client, SALES)
    r2 = _ask(mem_client, s2_url, "客户A要100件 M8x30内六角螺栓，按刚才的查价流程先看价格，不要建单", SALES)
    assert r2["status"] == "completed"
    assert any("已匹配操作记忆" in (e.get("payload", {}).get("summary", "")) for e in r2["events"])
    assert "matchedMemories" in seen_messages[-1] and "客户A螺栓查价流程" in seen_messages[-1]
    assert not mem_client.app.state.erp._quotations


def test_cr003_llm_invalid_input_feeds_back_for_self_correction(settings):
    """CR-003: Non-security INVALID_INPUT from LLM tool args feeds back as tool_result for self-correction instead of aborting."""
    call_count = 0

    def self_correct_complete(**kw):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return {
                "text": "",
                "toolCalls": [{"id": "c_bad", "name": "read_knowledge", "arguments": {"docId": "../etc/passwd"}}],
                "latencyMs": 100,
                "thinkingMs": None,
            }
        if call_count == 2:
            # Verify feedback reached the model
            assert any("invalid_input" in str(m.get("content", "")) for m in kw["messages"] if m.get("role") == "tool")
            return {
                "text": "",
                "toolCalls": [{"id": "c_ok", "name": "read_knowledge", "arguments": {"docId": "SOP-QUOTE@1.0#2"}}],
                "latencyMs": 95,
                "thinkingMs": None,
            }
        return {"text": "", "toolCalls": [], "latencyMs": 60, "thinkingMs": None}

    sc_client = TestClient(create_app(settings=settings, gateway=SimpleNamespace(complete_with_tools=self_correct_complete)), headers=SALES)
    sc_client.post(
        "/api/v1/models/providers",
        headers=ADMIN,
        json={
            "id": "mdl-cr003-sc",
            "name": "MiniMax Coding Plan",
            "providerType": "minimax_coding",
            "protocol": "anthropic",
            "baseUrl": "https://api.minimaxi.com/anthropic",
            "modelId": "MiniMax-M4",
            "apiKey": "sk-test-minimax-sc",
            "isActive": True,
        },
    )
    s_url = _session(sc_client, SALES)
    r = _ask(sc_client, s_url, "查一下报价制度规则", SALES)
    assert r["status"] == "completed"
    assert call_count >= 2
    assert "价格" in r["finalReply"] or "报价" in r["finalReply"]


@pytest.mark.parametrize("claim", ["已保存成功", "草稿已保存", "已创建报价单", "已提交审批", "已为您建单"])
def test_cr005_stalled_lookup_and_unverified_claim(client, monkeypatch, claim):
    import json

    data(client.post("/api/v1/models/providers", headers=ADMIN, json={
        "name": "offline", "providerType": "deepseek", "protocol": "openai",
        "baseUrl": "https://api.deepseek.com/v1", "modelId": "deepseek-chat",
        "apiKey": "sk-test-stalled-12345", "isActive": True}))
    observations = []

    def complete(**kwargs):
        turns = kwargs["messages"]
        if len(turns) > 1:
            observations.append(json.loads(turns[-1]["content"]))
        if len(observations) == 3:
            assert "find_partner" not in {t["toolId"] for t in kwargs["tools"]}
            return {"text": claim, "toolCalls": []}
        return {"toolCalls": [{"name": "find_partner", "arguments": {"name": "不存在"}, "id": str(len(turns))}]}

    monkeypatch.setattr(client.app.state.gateway, "complete_with_tools", complete)
    run = _ask(client, _session(client, SALES), "找一下不存在的客户", SALES)
    assert tools(run) == ["find_partner"] * 3
    assert "立即停止重复试探" in observations[-1]["hint"]
    assert claim not in str(run) and "未写入" in run["reply"] and "未核实" in run["reply"]
    assert not client.app.state.erp._quotations


def test_cr005_authorized_observations_and_incomplete_coverage(client, monkeypatch):
    import json

    data(client.post("/api/v1/models/providers", headers=ADMIN, json={
        "name": "offline", "providerType": "deepseek", "protocol": "openai",
        "baseUrl": "https://api.deepseek.com/v1", "modelId": "deepseek-chat",
        "apiKey": "sk-test-coverage-12345", "isActive": True}))
    data(client.put(ROOT + "/permissions/policy/sales_clerk", headers=ADMIN,
                    json={"blockedFields": ["grandTotal"]}))
    erp = client.app.state.erp
    erp._orders.update({str(i): dict(id=str(i), orderType="sales_order", companyId=erp.default_company_id,
                        partnerId="CUST-A", docstatus=1, grandTotal="sensitive-value", currency="CNY",
                        costPrice="private-cost") for i in range(30)})
    actions = [("search_knowledge", {"query": "报价"}), ("read_knowledge", {"docId": "SOP-QUOTE@1.0#1"}),
               ("query_erp_report", {"doctype": "Sales Order", "limit": 25})]
    observations = []

    def complete(**kwargs):
        turns = kwargs["messages"]
        if len(turns) > 1:
            observations.append(json.loads(turns[-1]["content"]))
        if len(observations) == len(actions):
            return {"text": "已找到订单明细。", "toolCalls": []}
        name, args = actions[len(observations)]
        return {"toolCalls": [{"id": str(len(turns)), "name": name, "arguments": args}]}

    monkeypatch.setattr(client.app.state.gateway, "complete_with_tools", complete)
    run = _ask(client, _session(client, SALES), "查询销售订单并核对报价依据", SALES)
    assert run["status"] == "partial" and run["reply"].startswith("已找到订单明细。") and "已截断" in run["reply"]
    assert {"docId", "reference", "title", "toolSequence"} <= observations[0]["sections"][0].keys()
    assert 0 < len(observations[1]["sections"][0]["text"]) <= 400
    assert len(observations[2]["rows"]) == 20 and observations[2]["totalRows"] == 25
    assert not any(key in str(observations) for key in ("grandTotal", "sensitive-value", "private-cost"))
