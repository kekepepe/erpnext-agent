"""Batch 1 Walking Skeleton tests: BYOK dual protocols, encryption, end-to-end quotation, guards & xlsx export."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import httpx
import openpyxl
from fastapi.testclient import TestClient

from agent_service.app.config import Settings
from agent_service.app.erp.synthetic import SyntheticErpAdapter
from agent_service.app.llm.gateway import BYOKGateway
from agent_service.app.main import create_app


def _make_settings(tmp_path: Path) -> Settings:
    export_dir = tmp_path / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    return Settings(
        data_dir=tmp_path,
        db_path=tmp_path / "agent_erp.db",
        export_dir=export_dir,
        key_file_path=tmp_path / ".master.key",
        erp_mode="synthetic",
        erpnext_base_url="http://localhost:8080",
        erpnext_api_key="",
        erpnext_api_secret="",
        master_key_env="",
        cors_origins=("http://localhost:5173",),
    )


def _mock_transport(captured: list[dict]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured.append(
            {
                "url": str(request.url),
                "headers": dict(request.headers),
                "body": body,
            }
        )
        # MiniMax Anthropic Messages API
        if str(request.url).endswith("/v1/messages"):
            if "Reply OK" in str(body):
                return httpx.Response(
                    200,
                    json={
                        "id": "msg_minimax_1",
                        "type": "message",
                        "content": [
                            {"type": "thinking", "thinking": "health check"},
                            {"type": "text", "text": "OK"},
                        ],
                        "usage": {"input_tokens": 10, "output_tokens": 2},
                    },
                )
            return httpx.Response(
                200,
                json={
                    "id": "msg_minimax_2",
                    "type": "message",
                    "content": [
                        {"type": "thinking", "thinking": "extracting customer A inquiry"},
                        {
                            "type": "text",
                            "text": json.dumps(
                                {
                                    "customerId": "CUST-A",
                                    "items": [
                                        {"productId": "HW-BOLT-M8X30", "quantity": "100", "remark": "客户A询价"},
                                        {"productId": "HW-WRENCH-14", "quantity": "10", "remark": "专价验证"},
                                    ],
                                },
                                ensure_ascii=False,
                            ),
                        },
                    ],
                    "usage": {"input_tokens": 120, "output_tokens": 45},
                },
            )

        # DeepSeek OpenAI Chat Completions API
        if str(request.url).endswith("/chat/completions"):
            return httpx.Response(
                200,
                json={
                    "id": "chatcmpl-ds-1",
                    "choices": [{"message": {"role": "assistant", "content": "OK"}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 2},
                },
            )

        return httpx.Response(404, json={"error": "unexpected url"})

    return httpx.MockTransport(handler)


def test_byok_deepseek_and_minimax_anthropic_protocol_and_encryption(tmp_path: Path):
    captured: list[dict] = []
    gateway = BYOKGateway(transport=_mock_transport(captured))
    cfg = _make_settings(tmp_path)
    app = create_app(settings=cfg, erp_adapter=SyntheticErpAdapter(), gateway=gateway)
    client = TestClient(app)

    # 1. Presets include DeepSeek and MiniMax Anthropic Coding Plan
    presets_resp = client.get("/api/v1/models/presets")
    assert presets_resp.status_code == 200
    preset_types = {p["providerType"] for p in presets_resp.json()["data"]["presets"]}
    assert {"deepseek", "minimax_coding", "custom"} <= preset_types

    # 2. Save DeepSeek API key and test OpenAI protocol
    ds_secret = "sk-deepseek-test-99887766"
    save_ds = client.post(
        "/api/v1/models/providers",
        json={
            "name": "DeepSeek 主力",
            "providerType": "deepseek",
            "protocol": "openai",
            "baseUrl": "https://api.deepseek.com/v1",
            "modelId": "deepseek-chat",
            "apiKey": ds_secret,
            "isActive": False,
        },
    )
    assert save_ds.status_code == 200
    ds_id = save_ds.json()["data"]["id"]
    assert ds_secret not in json.dumps(save_ds.json())
    assert save_ds.json()["data"]["keyMasked"] == "sk-d****7766"

    test_ds = client.post("/api/v1/models/test", json={"providerId": ds_id})
    assert test_ds.status_code == 200
    assert test_ds.json()["data"]["ok"] is True
    assert captured[-1]["url"] == "https://api.deepseek.com/v1/chat/completions"
    assert captured[-1]["headers"]["authorization"] == f"Bearer {ds_secret}"

    # 3. Save MiniMax Coding Plan key (Anthropic protocol) and set active
    mm_secret = "sk-minimax-coding-11223344"
    save_mm = client.post(
        "/api/v1/models/providers",
        json={
            "name": "MiniMax Coding Plan",
            "providerType": "minimax_coding",
            "protocol": "anthropic",
            "baseUrl": "https://api.minimaxi.com/anthropic",
            "modelId": "MiniMax-M2.5",
            "apiKey": mm_secret,
            "isActive": True,
        },
    )
    assert save_mm.status_code == 200
    mm_id = save_mm.json()["data"]["id"]
    assert mm_secret not in json.dumps(save_mm.json())

    test_mm = client.post("/api/v1/models/test", json={"providerId": mm_id})
    assert test_mm.status_code == 200
    assert test_mm.json()["data"]["replyPreview"] == "OK"
    assert captured[-1]["url"] == "https://api.minimaxi.com/anthropic/v1/messages"
    assert captured[-1]["headers"]["x-api-key"] == mm_secret
    assert captured[-1]["headers"]["anthropic-version"] == "2023-06-01"

    # 4. Verify plaintext keys are NEVER stored in SQLite
    conn = sqlite3.connect(str(cfg.db_path))
    raw_rows = conn.execute("SELECT encrypted_api_key, key_masked FROM agent_model_providers").fetchall()
    conn.close()
    for enc, masked in raw_rows:
        assert ds_secret not in enc and ds_secret not in masked
        assert mm_secret not in enc and mm_secret not in masked


def test_quotation_walking_skeleton_end_to_end_guards_and_xlsx(tmp_path: Path):
    captured: list[dict] = []
    gateway = BYOKGateway(transport=_mock_transport(captured))
    cfg = _make_settings(tmp_path)
    app = create_app(settings=cfg, erp_adapter=SyntheticErpAdapter(), gateway=gateway)
    client = TestClient(app)

    # Configure active MiniMax Anthropic model so chat hits BYOK path
    client.post(
        "/api/v1/models/providers",
        json={
            "name": "MiniMax Coding Plan",
            "providerType": "minimax_coding",
            "protocol": "anthropic",
            "baseUrl": "https://api.minimaxi.com/anthropic",
            "modelId": "MiniMax-M2.5",
            "apiKey": "sk-minimax-coding-11223344",
            "isActive": True,
        },
    )

    # 1. Unauthorized role cannot create quotation draft
    denied = client.post(
        "/api/v1/chat/quotation",
        headers={"X-Operator": "wh_clerk_01", "X-Role": "warehouse_clerk", "Idempotency-Key": "idem-denied-1"},
        json={"message": "给客户A报价100件M8x30螺栓"},
    )
    assert denied.status_code == 403

    # 2. Sales clerk creates quotation draft via chat
    created = client.post(
        "/api/v1/chat/quotation",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk", "Idempotency-Key": "idem-qtn-001"},
        json={"message": "客户A询价：100件M8x30不锈钢内六角螺栓和10把14mm梅花扳手"},
    )
    assert created.status_code == 200
    data = created.json()["data"]
    assert data["parseMode"] == "llm_byok"
    assert data["approvalMode"] == 1
    q = data["quotation"]
    assert q["customerId"] == "CUST-A"
    assert q["priceList"] == "预设售价2档"
    # Deterministic pricing: 100 * 0.90 (tier 2) + 10 * 27.50 (CUST-A party price) = 90 + 275 = 365.00
    assert q["grandTotal"] == "365.00"
    assert q["status"] == "draft"
    qid = q["id"]

    # 3. Idempotency replay returns same quotation ID; different payload with same key -> 409
    replay = client.post(
        "/api/v1/chat/quotation",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk", "Idempotency-Key": "idem-qtn-001"},
        json={"message": "客户A询价：100件M8x30不锈钢内六角螺栓和10把14mm梅花扳手"},
    )
    assert replay.status_code == 200
    assert replay.json()["data"]["erpQuotationId"] == qid

    conflict = client.post(
        "/api/v1/chat/quotation",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk", "Idempotency-Key": "idem-qtn-001"},
        json={"message": "给客户B报价100件M8x30螺栓", "customerId": "CUST-B"},
    )
    assert conflict.status_code == 409

    # 4. Self-approval blocked (maker == approver)
    self_confirm = client.post(
        f"/api/v1/quotations/{qid}/confirm",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_manager"},
        json={"confirmNote": "自己点确认"},
    )
    assert self_confirm.status_code == 403

    # 5. Distinct sales manager confirms under Mode 1
    confirmed = client.post(
        f"/api/v1/quotations/{qid}/confirm",
        headers={"X-Operator": "sales_mgr_01", "X-Role": "sales_manager"},
        json={"confirmNote": "核对二档价与客户专价无误，同意发出"},
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["data"]["status"] == "confirmed"
    assert confirmed.json()["data"]["confirmedBy"] == "sales_mgr_01"

    # 6. Exported fixed-template .xlsx is valid and contains exact deterministic total
    dl = client.get(f"/api/v1/quotations/{qid}/export.xlsx")
    assert dl.status_code == 200
    xlsx_path = tmp_path / "downloaded.xlsx"
    xlsx_path.write_bytes(dl.content)
    wb = openpyxl.load_workbook(str(xlsx_path))
    ws = wb.active
    assert ws.title == "正式报价单"
    assert qid in str(ws["A2"].value)
    # Row 8 & 9 are 2 items, Row 10 is grand total
    assert float(ws["H10"].value) == 365.00
    assert "sales_mgr_01" in str(ws["E13"].value)
