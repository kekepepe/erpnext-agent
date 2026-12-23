"""v2-Batch 5 tests:
1. Empty-week silent rule: low-frequency / single-user ad-hoc executions below high threshold produce ZERO candidate proposals.
2. High-threshold Sunday reflection triggers candidate distillation (sandbox whitelist verified).
3. Strict boss-only approval gate (clerk blocked 403); boss approval promotes to active L1 workflow -> next prompt hits matchType='evolved_l1' directly!
4. Boss reject adds cluster to ignored pool -> subsequent Sunday reflection stays silent without re-nagging.
5. Boss toggle (disable) & rollback cleanly deactivate/revert evolved L1 workflow.
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from agent_service.app.config import Settings
from agent_service.app.main import create_app


def _make_client(tmp_path: Path) -> TestClient:
    settings = Settings(
        data_dir=tmp_path,
        db_path=tmp_path / "agent_erp.db",
        export_dir=tmp_path / "exports",
        key_file_path=tmp_path / ".secret.key",
        erp_mode="synthetic",
        erpnext_base_url="http://127.0.0.1:8080",
        erpnext_api_key="",
        erpnext_api_secret="",
        master_key_env="",
        cors_origins=("*",),
    )
    settings.export_dir.mkdir(parents=True, exist_ok=True)
    return TestClient(create_app(settings=settings))


def _run_l2_flow(client: TestClient, headers: dict[str, str], message: str) -> dict:
    r = client.post("/api/v2/chat/dispatch", headers=headers, data={"message": message})
    assert r.status_code == 200, r.text
    payload = r.json()["data"]
    intent_id = payload["data"]["id"]
    ex = client.post(f"/api/v2/plans/{intent_id}/execute", headers=headers)
    assert ex.status_code == 200, ex.text
    return payload


def test_v2_batch5_empty_week_silent_high_threshold_boss_approve_and_l1_hit(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    sales = {"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"}
    buyer = {"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk"}
    boss = {"X-Operator": "sales_mgr_01", "X-Role": "sales_manager"}

    # 1. Only 2 low-frequency runs by 1 user -> BELOW high threshold -> Empty-week MUST stay silent!
    for _ in range(2):
        res = _run_l2_flow(client, sales, "把所有A类热销商品库存按现存数量升序整理并导出表格")
        assert res["matchType"] == "dynamic_plan"

    ref_empty = client.post("/api/v2/evolution/reflect", headers=boss, json={"triggerMode": "sunday_schedule"})
    assert ref_empty.status_code == 200, ref_empty.text
    rd0 = ref_empty.json()["data"]
    assert rd0["silentWeek"] is True
    assert rd0["generatedCandidates"] == []
    assert rd0["report"]["proposalsGenerated"] == 0

    # 2. Cross-user high consensus (2 distinct users + 3 total runs) -> hits high threshold!
    _run_l2_flow(client, buyer, "帮我把A类热销商品库存按现存升序整理并导出Excel表格")

    ref_hit = client.post("/api/v2/evolution/reflect", headers=boss, json={"triggerMode": "sunday_schedule"})
    assert ref_hit.status_code == 200, ref_hit.text
    rd1 = ref_hit.json()["data"]
    assert rd1["silentWeek"] is False
    assert len(rd1["generatedCandidates"]) == 1
    cand = rd1["generatedCandidates"][0]
    assert cand["clusterKey"] == "query_inventory+export_xlsx"
    assert cand["status"] == "pending_boss"
    assert cand["sandboxCheck"]["passed"] is True
    assert cand["evidence"]["distinctUsers"] == 2
    assert cand["evidence"]["occurrences30d"] == 3

    # 3. Non-boss clerk CANNOT approve, reject, or change high-threshold config (403)
    deny_approve = client.post(
        f"/api/v2/evolution/candidates/{cand['id']}/approve",
        headers=sales,
        json={},
    )
    assert deny_approve.status_code == 403

    deny_cfg = client.put(
        "/api/v2/evolution/config",
        headers=sales,
        json={"minOccurrences": 2},
    )
    assert deny_cfg.status_code == 403

    # 4. Boss approves candidate -> promotes immediately to active L1 workflow!
    ok_approve = client.post(
        f"/api/v2/evolution/candidates/{cand['id']}/approve",
        headers=boss,
        json={"name": "A类热销库存盘点导出"},
    )
    assert ok_approve.status_code == 200, ok_approve.text
    wf = ok_approve.json()["data"]["workflow"]
    assert wf["status"] == "active"
    assert wf["version"] == 1
    assert wf["name"] == "A类热销库存盘点导出"

    # Evolved workflow appears in unified /api/v2/workflows gallery
    wf_list = client.get("/api/v2/workflows").json()["data"]["workflows"]
    assert any(w["id"] == wf["id"] and w.get("source") == "evolved" for w in wf_list)

    # 5. Very next matching prompt hits Evolved L1 directly (NOT L2 dynamic_plan)!
    l1_hit = client.post(
        "/api/v2/chat/dispatch",
        headers=sales,
        data={"message": "整理A类商品库存并导出Excel"},
    )
    assert l1_hit.status_code == 200, l1_hit.text
    l1_data = l1_hit.json()["data"]
    assert l1_data["matchType"] == "evolved_l1"
    assert l1_data["workflowId"] == wf["id"]
    assert "已转正 L1" in l1_data["workflowName"]

    # Confirm & execute the evolved L1 plan cleanly
    ex_l1 = client.post(f"/api/v2/plans/{l1_data['data']['id']}/execute", headers=sales)
    assert ex_l1.status_code == 200, ex_l1.text
    assert ex_l1.json()["data"]["exportDownloadUrl"].startswith("/api/v2/exports/DYN-")

    # Verify hitCount incremented
    ov = client.get("/api/v2/evolution/overview", headers=boss).json()["data"]
    evolved_wf = next(w for w in ov["evolvedWorkflows"] if w["id"] == wf["id"])
    assert evolved_wf["hitCount"] == 1

    # 6. Rollback from v1 cleanly disables the workflow -> next prompt falls back to L2 dynamic_plan!
    rb = client.post(f"/api/v2/evolution/workflows/{wf['id']}/rollback", headers=boss)
    assert rb.status_code == 200, rb.text
    assert rb.json()["data"]["workflow"]["status"] == "disabled"

    after_rb = client.post(
        "/api/v2/chat/dispatch",
        headers=sales,
        data={"message": "整理A类商品库存并导出Excel"},
    )
    assert after_rb.status_code == 200
    assert after_rb.json()["data"]["matchType"] == "dynamic_plan"


def test_v2_batch5_boss_reject_adds_ignore_pool_preventing_renag(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    sales = {"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"}
    buyer = {"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk"}
    boss = {"X-Operator": "sales_mgr_01", "X-Role": "sales_manager"}

    # Seed 1 quotation so query_orders has data
    client.post(
        "/api/v2/chat/dispatch",
        headers=sales,
        data={"message": "给客户A报价 100件 M8x30内六角螺栓"},
    )

    # Trigger recurring query_orders+export_xlsx across 2 users (3 times)
    _run_l2_flow(client, sales, "把客户A金额超过10元的报价单按金额倒序排出来并导出Excel")
    _run_l2_flow(client, sales, "筛选客户A金额大于10元的报价单并导出Excel表格")
    _run_l2_flow(client, buyer, "把金额超过10元的采购订单按金额倒序整理并导出Excel")

    ref1 = client.post("/api/v2/evolution/reflect", headers=boss, json={"triggerMode": "manual"})
    assert ref1.status_code == 200, ref1.text
    cands = ref1.json()["data"]["generatedCandidates"]
    assert len(cands) == 1
    cid = cands[0]["id"]
    ck = cands[0]["clusterKey"]
    assert ck == "query_orders+export_xlsx"

    # Boss rejects candidate -> added to ignored pool
    rej = client.post(
        f"/api/v2/evolution/candidates/{cid}/reject",
        headers=boss,
        json={"reason": "仅临时统计，员工各自用个人快捷指令即可"},
    )
    assert rej.status_code == 200, rej.text
    assert rej.json()["data"]["candidate"]["status"] == "rejected"

    # Running Sunday reflection again MUST stay silent & NOT re-propose rejected cluster!
    ref2 = client.post("/api/v2/evolution/reflect", headers=boss, json={"triggerMode": "sunday_schedule"})
    assert ref2.status_code == 200, ref2.text
    assert ref2.json()["data"]["silentWeek"] is True
    assert ref2.json()["data"]["generatedCandidates"] == []

    # Boss can also open Workflow Workshop directly via chat
    chat_open = client.post(
        "/api/v2/chat/dispatch",
        headers=boss,
        data={"message": "打开工作流工坊查看周日复盘"},
    )
    assert chat_open.status_code == 200
    assert chat_open.json()["data"]["canvas"]["widget"] == "evolution"
