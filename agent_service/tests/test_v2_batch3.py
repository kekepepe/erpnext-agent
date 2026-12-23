"""v2-Batch 3 tests:
1. Visual Action Plan generation across Quotation, Sales Order, Alerts, and Screenshot workflows,
   strictly verifying every write workflow ends with an `await_confirm` / `confirm_gate` step
   (NEVER auto-submitting).
2. Independent Ghost Cursor JS/CSS safety invariants:
   - `pointer-events: none` non-blocking overlay (never hijacks user's real OS mouse);
   - human takeover listener on manual form input;
   - pure paired Chinese/English T(zh, en) strings;
   - hooks.py & copilot_embed.js `erp:run_visual_plan` / `erp:control_visual` wiring.
"""

from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from agent_service.app.config import Settings
from agent_service.app.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[2]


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


def test_v2_batch3_visual_plans_always_stop_at_human_confirm_gate(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    sales = {"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"}
    buyer = {"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk"}

    # 1. Quotation dispatch produces rich multi-step visualPlan ending with await_confirm
    rq = client.post(
        "/api/v2/chat/dispatch",
        headers=sales,
        data={"message": "给客户A报价 100件 M8x30内六角螺栓，10把 14mm梅花扳手"},
    )
    assert rq.status_code == 200, rq.text
    vp_q = rq.json()["data"]["visualPlan"]
    assert vp_q["requiresFinalConfirm"] is True
    assert vp_q["steps"][0]["action"] == "navigate"
    assert any(s["action"] == "focus_and_type" and s["erpField"] == "party_name" for s in vp_q["steps"])
    assert any(s["action"] == "fill_child_row" for s in vp_q["steps"])
    # Last step MUST be await_confirm (hard safety invariant)
    assert vp_q["steps"][-1]["action"] == "await_confirm"
    assert vp_q["steps"][-1]["riskLevel"] == "confirm_gate"

    # 2. Sales Order dispatch produces bilingual visualPlan ending with await_confirm
    rso = client.post(
        "/api/v2/chat/dispatch",
        headers=sales,
        data={"message": "客户A下单 150把 14mm梅花扳手，生成中英对照销售单"},
    )
    assert rso.status_code == 200, rso.text
    vp_so = rso.json()["data"]["visualPlan"]
    assert vp_so["requiresFinalConfirm"] is True
    assert vp_so["steps"][-1]["action"] == "await_confirm"

    # 3. Proactive alerts dispatch produces read-only visualPlan
    ralt = client.post(
        "/api/v2/chat/dispatch",
        headers=buyer,
        data={"message": "立即执行一次热销低库存和超时订单巡检"},
    )
    assert ralt.status_code == 200
    vp_alt = ralt.json()["data"]["visualPlan"]
    assert vp_alt["requiresFinalConfirm"] is False
    assert len(vp_alt["steps"]) >= 2


def test_v2_batch3_ghost_cursor_non_blocking_and_bridge_invariants() -> None:
    ghost_js = (REPO_ROOT / "apps/erpnext_zh/erpnext_zh/public/js/agent_ghost_cursor.js").read_text(encoding="utf-8")
    embed_js = (REPO_ROOT / "apps/erpnext_zh/erpnext_zh/public/js/copilot_embed.js").read_text(encoding="utf-8")
    css = (REPO_ROOT / "apps/erpnext_zh/erpnext_zh/public/css/erp_v2_theme.css").read_text(encoding="utf-8")
    web_css = (REPO_ROOT / "agent_web/src/styles/tokens.css").read_text(encoding="utf-8")
    hooks = (REPO_ROOT / "apps/erpnext_zh/erpnext_zh/hooks.py").read_text(encoding="utf-8")

    # Non-blocking pointer-events: none in both ERPNext theme & agent_web
    assert "pointer-events: none !important" in css
    assert "pointer-events: none;" in web_css

    # Human takeover, fail-closed ERP page verification, real form filling & zero floating orb/drawer (CR-007)
    assert "handleHumanIntervention" in ghost_js
    assert "await_confirm" in ghost_js
    assert "HwGhostCursor" in ghost_js
    assert "detectErpPageError" in ghost_js and "failPlan" in ghost_js and "new_doc" in ghost_js
    assert "ensureChildRowInForm" in ghost_js
    assert "hw-copilot-orb" not in ghost_js and "hw-copilot-drawer" not in ghost_js
    assert "hw-copilot-orb" not in embed_js and "hw-copilot-drawer" not in embed_js
    assert "erp:run_visual_plan" in embed_js and "erp:control_visual" in embed_js
    assert "agent_ghost_cursor" in hooks

    # Pure paired Chinese/English copy
    pairs = re.findall(r'\bT\(\s*"([^"]*)"\s*,\s*"([^"]*)"\s*\)', ghost_js)
    assert len(pairs) >= 6
    for zh, en in pairs:
        assert not re.search(r"[A-Za-z]", zh), f"Chinese string has English: {zh}"
        assert not re.search(r"[\u4e00-\u9fff]", en), f"English string has Chinese: {en}"
