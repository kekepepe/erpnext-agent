"""v2-Batch 6 tests:
1. Domain whitelist & SSRF guard: non-whitelisted domain, file://, metadata IP, and credentialed URL are 100% blocked (403).
2. Mandatory pre-click screenshot pause & one-time confirmation token before irreversible clicks (missing/wrong token -> 403).
3. Valid confirmation token completes execution, captures post-confirm PNG screenshot, and auto-hooks screenshots & Excel artifact into offline DocPreviewModal (with cross-user 403 protection).
4. Single-entry chat dispatch routes browser fallback prompts cleanly into canvas.widget == 'computer_use'.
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


def test_v2_batch6_domain_whitelist_blocks_non_whitelisted_and_ssrf(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    sales = {"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"}

    bad_urls = [
        "https://evil-phishing.example/pay",
        "file:///etc/passwd",
        "http://169.254.169.254/latest/meta-data/",
        "http://admin:secret@127.0.0.1:8080/app",
    ]
    for url in bad_urls:
        r = client.post(
            "/api/v2/computer-use/tasks",
            headers=sales,
            json={"prompt": "打开页面并导出数据", "targetUrl": url},
        )
        assert r.status_code == 403, f"Expected 403 for {url}, got {r.status_code}: {r.text}"
        assert r.json()["detail"]["code"] == "COMPUTER_USE_DOMAIN_BLOCKED"


def test_v2_batch6_irreversible_screenshot_pause_token_confirm_and_offline_preview(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    sales = {"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"}
    other_clerk = {"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk"}

    # 1. Start whitelisted Computer Use task containing an irreversible action ("提交") + export ("导出")
    res = client.post(
        "/api/v2/chat/dispatch",
        headers=sales,
        data={"message": "用受控浏览器打开 http://127.0.0.1:8080/app/query-report 导出报表并正式提交"},
    )
    assert res.status_code == 200, res.text
    payload = res.json()["data"]
    assert payload["matchType"] == "computer_use"
    assert payload["canvas"]["widget"] == "computer_use"
    task = payload["data"]
    tid = task["id"]
    assert tid.startswith("CU-")
    assert task["status"] == "awaiting_confirm"
    token = task["confirmationToken"]
    assert token.startswith("CONFIRM-")
    assert len(task["snapshots"]) == 1

    # Verify real PNG pre-confirm screenshot is served locally
    shot_url = task["snapshots"][0]["imageUrl"]
    shot_resp = client.get(shot_url, headers=sales)
    assert shot_resp.status_code == 200
    assert shot_resp.content[:8] == b"\x89PNG\r\n\x1a\n"

    # 2. Missing or wrong confirmation token MUST be blocked (403)
    bad_confirm = client.post(
        f"/api/v2/computer-use/tasks/{tid}/confirm",
        headers=sales,
        json={"confirmationToken": "WRONG-TOKEN"},
    )
    assert bad_confirm.status_code == 403
    assert bad_confirm.json()["detail"]["code"] == "CONFIRMATION_TOKEN_REQUIRED"

    # Another non-boss clerk cannot confirm someone else's task (403)
    other_confirm = client.post(
        f"/api/v2/computer-use/tasks/{tid}/confirm",
        headers=other_clerk,
        json={"confirmationToken": token},
    )
    assert other_confirm.status_code == 403

    # 3. Initiator confirms with valid one-time token -> completes cleanly & captures post-confirm screenshot!
    ok_confirm = client.post(
        f"/api/v2/computer-use/tasks/{tid}/confirm",
        headers=sales,
        json={"confirmationToken": token},
    )
    assert ok_confirm.status_code == 200, ok_confirm.text
    done_task = ok_confirm.json()["data"]
    assert done_task["status"] == "completed"
    assert done_task["confirmationToken"] == ""
    assert len(done_task["snapshots"]) == 2
    assert len(done_task["artifacts"]) >= 1

    # 4. Auto-hooked into offline DocPreviewModal (Excel + PNG screenshots), blocked for unrelated clerk!
    forb = client.get(f"/api/v2/documents/computer_use_artifact/{tid}/files", headers=other_clerk)
    assert forb.status_code == 403

    files_resp = client.get(f"/api/v2/documents/computer_use_artifact/{tid}/files", headers=sales)
    assert files_resp.status_code == 200, files_resp.text
    files = files_resp.json()["data"]["files"]
    kinds = {f["kind"] for f in files}
    assert {"xlsx", "image"}.issubset(kinds)

    xlsx_key = next(f["fileKey"] for f in files if f["kind"] == "xlsx")
    prev = client.get(f"/api/v2/documents/computer_use_artifact/{tid}/files/{xlsx_key}/preview", headers=sales)
    assert prev.status_code == 200
    assert prev.json()["data"]["kind"] == "xlsx"
    assert len(prev.json()["data"]["sheets"]) >= 1
