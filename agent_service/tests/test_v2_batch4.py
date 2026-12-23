"""v2-Batch 4 tests:
1. Unmatched vague prompt -> writes intent memory + returns clarification questions/chips -> blocks premature execution (422).
2. Iterative re-analysis ("不对，重新分析") -> refines Plan Card -> confirm & execute -> returns real sorted table + downloadable Excel + records Execution Trace!
3. Cross-role permission pre-check & execution block (sales_clerk blocked 403 on write restock PO plan).
4. Personal Shortcuts: owner saves, lists, executes (increments useCount), while another operator gets 403!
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


def test_v2_batch4_unmatched_clarification_reanalyze_execute_and_shortcuts(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    sales = {"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"}
    buyer = {"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk"}

    # Seed 2 quotations so query_orders has real rows to filter & sort
    client.post(
        "/api/v2/chat/dispatch",
        headers=sales,
        data={"message": "给客户A报价 100件 M8x30内六角螺栓，10把 14mm梅花扳手"},
    )
    client.post(
        "/api/v2/chat/dispatch",
        headers=sales,
        data={"message": "给客户B报价 200件 M8六角螺母"},
    )

    # 1. Vague unmatched prompt -> clarifying mode + saved to unmatched intent memory
    vague = client.post(
        "/api/v2/chat/dispatch",
        headers=sales,
        data={"message": "帮我随便整理一下"},
    )
    assert vague.status_code == 200, vague.text
    vd = vague.json()["data"]
    assert vd["matchType"] == "clarifying"
    assert vd["canvas"]["widget"] == "dynamic_plan"
    intent_id = vd["data"]["id"]
    assert vd["data"]["plan"]["needsClarification"] is True
    assert len(vd["data"]["plan"]["clarificationChips"]) >= 2

    # Executing a vague unclarified plan is blocked (422)
    premature = client.post(f"/api/v2/plans/{intent_id}/execute", headers=sales)
    assert premature.status_code == 422

    # 2. User clicks "不对，重新分析" with concrete criteria + Excel export
    re1 = client.post(
        f"/api/v2/plans/{intent_id}/reanalyze",
        headers=sales,
        json={"feedback": "把客户A金额超过300元的报价单按金额倒序排出来并导出Excel"},
    )
    assert re1.status_code == 200, re1.text
    r1d = re1.json()["data"]
    assert r1d["plan"]["needsClarification"] is False
    assert r1d["plan"]["canExecute"] is True
    tools = [s["tool"] for s in r1d["plan"]["steps"]]
    assert tools == ["erp.query_orders", "erp.export_table_xlsx"]

    # 3. User confirms & executes -> returns real table rows + real downloadable .xlsx + records trace!
    ex = client.post(f"/api/v2/plans/{intent_id}/execute", headers=sales)
    assert ex.status_code == 200, ex.text
    exd = ex.json()["data"]
    assert len(exd["table"]["rows"]) == 1
    assert "客户A" in exd["table"]["rows"][0][2]
    assert exd["exportDownloadUrl"].startswith("/api/v2/exports/DYN-")

    dl = client.get(exd["exportDownloadUrl"], headers=sales)
    assert dl.status_code == 200
    assert dl.content[:2] == b"PK"  # valid .xlsx zip container

    traces = client.get("/api/v2/traces", headers=sales).json()["data"]["traces"]
    assert len(traces) == 1
    assert traces[0]["intentId"] == intent_id
    assert traces[0]["toolSequence"] == ["erp.query_orders", "erp.export_table_xlsx"]

    # 4. Save as Personal Shortcut -> owner lists & runs it; another operator gets 403!
    sc = client.post(
        "/api/v2/shortcuts",
        headers=sales,
        json={
            "title": "客户A高额报价导出",
            "promptTemplate": "把客户A金额超过300元的报价单按金额倒序排出来并导出Excel",
            "intentId": intent_id,
        },
    )
    assert sc.status_code == 200, sc.text
    sc_id = sc.json()["data"]["id"]

    my_list = client.get("/api/v2/shortcuts", headers=sales).json()["data"]["shortcuts"]
    assert len(my_list) == 1
    assert client.get("/api/v2/shortcuts", headers=buyer).json()["data"]["shortcuts"] == []

    run_ok = client.post(f"/api/v2/shortcuts/{sc_id}/run", headers=sales)
    assert run_ok.status_code == 200, run_ok.text
    assert run_ok.json()["data"]["shortcut"]["useCount"] == 1

    run_denied = client.post(f"/api/v2/shortcuts/{sc_id}/run", headers=buyer)
    assert run_denied.status_code == 403


def test_v2_batch4_role_permission_precheck_and_execution_guard(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    sales = {"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"}
    buyer = {"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk"}

    # Sales clerk asks for a batch restock PO write plan -> pre-check marks blocked & execution returns 403!
    r = client.post(
        "/api/v2/chat/dispatch",
        headers=sales,
        data={"message": "帮我筛选低库存并自动下采购批量补货"},
    )
    assert r.status_code == 200, r.text
    plan_rec = r.json()["data"]["data"]
    assert plan_rec["plan"]["canExecute"] is False
    assert len(plan_rec["plan"]["blockedReasons"]) >= 1

    blocked_exec = client.post(f"/api/v2/plans/{plan_rec['id']}/execute", headers=sales)
    assert blocked_exec.status_code == 403

    denied = client.post(f"/api/v2/plans/{plan_rec['id']}/execute", headers=buyer)
    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "PLAN_OWNER_MISMATCH"

    own = client.post("/api/v2/chat/dispatch", headers=buyer,
                      data={"message": "帮我筛选低库存并自动下采购批量补货"}).json()["data"]["data"]
    assert own["plan"]["canExecute"]
    ok_exec = client.post(f"/api/v2/plans/{own['id']}/execute", headers=buyer)
    assert ok_exec.status_code == 200, ok_exec.text
    assert any(st.get("createdOrderId", "").startswith("PUR-ORD-") for st in ok_exec.json()["data"]["stepResults"])
