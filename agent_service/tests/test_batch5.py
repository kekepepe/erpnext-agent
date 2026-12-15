"""Batch 5 tests: real RapidOCR on synthetic Taobao screenshot PNG, duplicate order 409 guard, arithmetic mismatch blocking, stock-in receipt -> automatic wakeup of Batch 4 Backorder Pool -> one-click reship."""

from __future__ import annotations

import io
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

from agent_service.app.config import REPO_ROOT, Settings
from agent_service.app.erp.synthetic import SyntheticErpAdapter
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


def _render_taobao_screenshot_png(lines: list[str]) -> bytes:
    """Render a crisp synthetic Taobao order detail screenshot PNG using bundled NotoSansCJKsc font."""
    font_path = REPO_ROOT / "phase0" / "localization" / "fonts" / "NotoSansCJKsc-Regular.otf"
    font = ImageFont.truetype(str(font_path), 24) if font_path.exists() else ImageFont.load_default()
    img = Image.new("RGB", (920, 60 + 46 * len(lines)), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    y = 26
    for ln in lines:
        draw.text((28, y), ln, fill=(15, 23, 42), font=font)
        y += 44
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_batch5_taobao_screenshot_ocr_dedup_math_guard_and_backorder_wakeup(tmp_path: Path):
    app = create_app(settings=_make_settings(tmp_path), erp_adapter=SyntheticErpAdapter())
    client = TestClient(app)

    # 1. Setup Batch 4 Backorder first: Customer A orders 150 wrenches (stock 85) -> 85 shipped, 65 in Backorder Pool!
    so_r = client.post(
        "/api/v1/orders/chat",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk", "Idempotency-Key": "b5-so-1"},
        json={
            "orderType": "sales_order",
            "partnerId": "CUST-A",
            "transactionDate": "2026-12-03",
            "message": "客户A下单 150把 14mm梅花扳手",
        },
    )
    assert so_r.status_code == 200
    so_id = so_r.json()["data"]["erpOrderId"]

    shp_r = client.post(
        f"/api/v1/orders/{so_id}/shipments",
        headers={"X-Operator": "wh_clerk_01", "X-Role": "warehouse_clerk"},
        json={"autoSplitByStock": True, "shortageReason": "缺65把待淘宝急采补货"},
    )
    assert shp_r.status_code == 200
    assert shp_r.json()["data"]["openBackorders"][0]["backorderQty"] == "65"

    # 2. Upload an UNBALANCED Taobao screenshot first (70 * 18.00 + 10 - 20 = 1250, but paid shows 1300 -> diff 50!)
    bad_png = _render_taobao_screenshot_png(
        [
            "淘宝订单详情",
            "店铺: 精工五金旗舰店",
            "订单编号: 3988776655443322",
            "包邮加厚铬钒钢棘轮梅花扳手14mm 18.00 x 70",
            "运费: 10.00",
            "优惠: 20.00",
            "实付款: 1300.00",
        ]
    )
    bad_ing = client.post(
        "/api/v1/screenshot-purchases/ingest",
        headers={"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk"},
        files={"file": ("taobao_unbalanced.png", bad_png, "image/png")},
        data={"targetMode": "po_and_receipt"},
    )
    assert bad_ing.status_code == 200
    bad_rec = bad_ing.json()["data"]
    assert bad_rec["parseTrack"] == "local_ocr_rule"
    assert bad_rec["platform"] == "taobao"
    assert bad_rec["externalOrderNo"] == "3988776655443322"
    assert bad_rec["supplierId"] == "SUP-TAOBAO"
    assert bad_rec["lines"][0]["productId"] == "HW-WRENCH-14"
    assert bad_rec["mathBalanced"] is False
    assert "算术核验不平" in bad_rec["mathWarning"]
    assert bad_rec["imageUrl"].endswith("/image")

    # Original screenshot image is permanently attached & downloadable
    img_dl = client.get(bad_rec["imageUrl"])
    assert img_dl.status_code == 200 and img_dl.content.startswith(b"\x89PNG")

    # 3. Duplicate upload of the SAME Taobao order number MUST be blocked with 409!
    dup = client.post(
        "/api/v1/screenshot-purchases/ingest",
        headers={"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk"},
        files={"file": ("taobao_dup.png", bad_png, "image/png")},
        data={"targetMode": "po_and_receipt"},
    )
    assert dup.status_code == 409

    # 4. Submitting an unbalanced record MUST fail 422 MATH_UNBALANCED!
    bad_sub = client.post(
        f"/api/v1/screenshot-purchases/{bad_rec['id']}/submit",
        headers={"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk"},
    )
    assert bad_sub.status_code == 422

    # 5. Human fixes paidAmount from 1300.00 -> 1250.00 (70*18 + 10 - 20 = 1250) -> mathBalanced becomes True!
    fix = client.put(
        f"/api/v1/screenshot-purchases/{bad_rec['id']}",
        headers={"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk"},
        json={"paidAmount": "1250.00"},
    )
    assert fix.status_code == 200
    assert fix.json()["data"]["mathBalanced"] is True

    # 6. Two-stage approval: clerk submits -> manager confirms stock-in receipt -> AUTO-WAKES UP Batch 4 backorder!
    sub_ok = client.post(
        f"/api/v1/screenshot-purchases/{bad_rec['id']}/submit",
        headers={"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk"},
    )
    assert sub_ok.status_code == 200

    conf = client.post(
        f"/api/v1/screenshot-purchases/{bad_rec['id']}/confirm",
        headers={"X-Operator": "purch_mgr_01", "X-Role": "purchase_manager"},
        json={"confirmNote": "核对原图实付1250无误，同意入库", "requireSubmittedStage": True},
    )
    assert conf.status_code == 200
    conf_data = conf.json()["data"]
    assert conf_data["status"] == "confirmed_received"
    assert conf_data["linkedPoId"].startswith("PUR-ORD-")
    assert conf_data["receiptId"].startswith("PR-TB-")
    assert len(conf_data["wokenBackorders"]) == 1

    # Verify Backorder Pool status transitioned from waiting_restock -> ready_to_reship!
    bos = client.get(f"/api/v1/backorders?salesOrderId={so_id}&onlyOpen=true").json()["data"]["backorders"]
    assert len(bos) == 1
    assert bos[0]["status"] == "ready_to_reship"

    # Verify Wakeup Todo exists and one-click reship clears the remaining 65 wrenches!
    todos = client.get("/api/v1/wakeup-todos?onlyOpen=true").json()["data"]["todos"]
    assert len(todos) == 1
    assert so_id in todos[0]["message"]

    reship = client.post(
        f"/api/v1/wakeup-todos/{todos[0]['id']}/reship",
        headers={"X-Operator": "wh_clerk_01", "X-Role": "warehouse_clerk"},
        json={"carrierName": "顺丰速运", "trackingNo": "SF_RESHIP_002"},
    )
    assert reship.status_code == 200
    assert reship.json()["data"]["todo"]["status"] == "reshipped"
    assert reship.json()["data"]["shipmentResult"]["shipment"]["batchNo"] == 2

    # Backorder Pool is now 100% cleared!
    bos_after = client.get(f"/api/v1/backorders?salesOrderId={so_id}&onlyOpen=true").json()["data"]["backorders"]
    assert bos_after == []
