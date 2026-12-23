"""v2-Batch 2 tests:
1. Real Frappe Session Cookie authentication via GET /api/business/v1/whoami (ignores spoofed X-Role/X-Operator!).
2. Expired/invalid session rejection (401) & synthetic demo fallback.
3. ERPNext Desk unified modern theme CSS, left-bottom AI embed JS (without removed floating drawer/orb), hooks.py, and Nginx proxy contracts.
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from agent_service.app.auth import SessionAuthResolver
from agent_service.app.config import Settings
from agent_service.app.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[2]


class _FakeFrappeWhoAmIHttp:
    """Stub HTTP client simulating ERPNext /api/business/v1/whoami."""

    def get(self, url: str, headers: dict[str, str], timeout: float = 4.0):
        cookie = headers.get("Cookie", "")
        if "sid=valid-sales-sid" in cookie:
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "data": {
                        "authenticated": True,
                        "user": "zhang.xiaoli@company.local",
                        "fullName": "张小丽",
                        "roles": ["R1销售经办", "Sales User"],
                        "primaryRole": "sales_clerk",
                    }
                },
            )
        if "sid=valid-buyer-sid" in cookie:
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "data": {
                        "authenticated": True,
                        "user": "li.qiang@company.local",
                        "fullName": "李强",
                        "roles": ["R1采购经办", "Purchase User"],
                        "primaryRole": "purchase_clerk",
                    }
                },
            )
        return SimpleNamespace(status_code=401, json=lambda: {"error": {"code": "UNAUTHORIZED"}})


def _make_client(tmp_path: Path, *, with_fake_frappe: bool = True) -> TestClient:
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
    resolver = (
        SessionAuthResolver(
            erpnext_base_url="http://127.0.0.1:8080",
            erp_mode="synthetic",
            http_client=_FakeFrappeWhoAmIHttp(),
        )
        if with_fake_frappe
        else None
    )
    return TestClient(create_app(settings=settings, auth_resolver=resolver))


def test_v2_batch2_frappe_session_auth_prevents_role_spoofing(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    # 1. No cookie -> synthetic demo mode (allowRoleSwitch=True)
    demo = client.get("/api/v2/auth/whoami", headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"})
    assert demo.status_code == 200
    assert demo.json()["data"]["authMode"] == "synthetic_demo"
    assert demo.json()["data"]["allowRoleSwitch"] is True

    # 2. Valid Frappe sid cookie -> real ERPNext session mode (allowRoleSwitch=False),
    #    and spoofed X-Role: system_manager / X-Operator: Administrator MUST be ignored!
    real_sales = client.get(
        "/api/v2/auth/whoami",
        headers={
            "Cookie": "sid=valid-sales-sid",
            "X-Operator": "Administrator",
            "X-Role": "system_manager",
        },
    )
    assert real_sales.status_code == 200, real_sales.text
    sd = real_sales.json()["data"]
    assert sd["authMode"] == "erpnext_session"
    assert sd["allowRoleSwitch"] is False
    assert sd["operator"] == "zhang.xiaoli@company.local"
    assert sd["displayName"] == "张小丽"
    assert sd["role"] == "sales_clerk"

    # 3. Invalid/expired Frappe sid -> 401 rejected on both whoami and dispatch!
    bad = client.get("/api/v2/auth/whoami", headers={"Cookie": "sid=expired-sid"})
    assert bad.status_code == 401
    bad_disp = client.post(
        "/api/v2/chat/dispatch",
        headers={"Cookie": "sid=expired-sid"},
        data={"message": "给客户A报价 10件 M8x30内六角螺栓"},
    )
    assert bad_disp.status_code == 401

    # 4. Real sales user creates quotation; real buyer user trying to spoof X-Role: sales_manager STILL gets 403!
    q_r = client.post(
        "/api/v2/chat/dispatch",
        headers={"Cookie": "sid=valid-sales-sid"},
        data={"message": "给客户A报价 100件 M8x30内六角螺栓"},
    )
    assert q_r.status_code == 200, q_r.text
    qid = q_r.json()["data"]["docLinks"][0]["docId"]

    spoof_preview = client.get(
        f"/api/v2/documents/quotation/{qid}/files",
        headers={
            "Cookie": "sid=valid-buyer-sid",
            "X-Role": "sales_manager",
            "X-Operator": "sales_mgr_01",
        },
    )
    assert spoof_preview.status_code == 403


def test_v2_batch2_erpnext_theme_embed_and_nginx_contracts() -> None:
    css = (REPO_ROOT / "apps/erpnext_zh/erpnext_zh/public/css/erp_v2_theme.css").read_text(encoding="utf-8")
    js = (REPO_ROOT / "apps/erpnext_zh/erpnext_zh/public/js/copilot_embed.js").read_text(encoding="utf-8")
    hooks = (REPO_ROOT / "apps/erpnext_zh/erpnext_zh/hooks.py").read_text(encoding="utf-8")
    nginx = (REPO_ROOT / "phase0/runtime/frappe.conf.template").read_text(encoding="utf-8")

    # Shared modern Design Tokens + rollback scope + fixed list table layout (CR-007)
    assert "#0f172a" in css and "#f4f6f9" in css and "#1d4ed8" in css
    assert "body.hw-enabled .hw-nav" in css
    assert ".hw-copilot-nav-section" in css
    assert ".hw-agent-embed-host" in css
    assert "--hw-list-min-width" in css
    # CR-007: floating drawer & floating orb completely removed
    assert ".hw-copilot-drawer" not in css
    assert ".hw-copilot-orb" not in css
    assert "hw-copilot-drawer" not in js
    assert "hw-copilot-orb" not in js
    assert "悬浮对话抽屉" not in js
    assert "智能助手悬浮窗" not in js

    # Embed script hooks, rollback hatch, and pure Chinese/English T(zh, en) pairs
    assert "hardware-workbench-off" in js
    assert "erp:context" in js and "erp:navigate" in js and "erp:open_doc" in js
    pairs = re.findall(r'\bT\(\s*"([^"]*)"\s*,\s*"([^"]*)"\s*\)', js)
    assert len(pairs) >= 6
    for zh, en in pairs:
        assert not re.search(r"[A-Za-z]", zh), f"Chinese label must not contain English: {zh}"
        assert not re.search(r"[\u4e00-\u9fff]", en), f"English label must not contain Chinese: {en}"

    # Hooks & Nginx reverse proxy
    assert "copilot_embed" in hooks and "erp_v2_theme" in hooks
    assert "location ^~ /agent-api/" in nginx
    assert "location ^~ /agent-app/" in nginx
    assert "proxy_set_header Cookie $http_cookie;" in nginx


def test_v2_batch2_removed_floating_drawer_embed_returns_410(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    resp = client.get("/?embed=drawer")
    assert resp.status_code == 410
    assert resp.json()["detail"]["code"] == "FLOATING_DRAWER_REMOVED"
    resp_upper = client.get("/?embed=DRAWER")
    assert resp_upper.status_code == 410
