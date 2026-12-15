"""Batch 3 tests: multi-format/pure-English customer POs -> fixed bilingual Sales Order, Purchase Order parity, Customer Profile matching, and Amendment Diff locking shipped qty."""

from __future__ import annotations

import io
from pathlib import Path

import openpyxl
from fastapi.testclient import TestClient

from agent_service.app.config import Settings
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


def _make_english_po_xlsx() -> bytes:
    """Format 1: Pure English customer Excel PO with custom column headers & packing requirement."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["PURCHASE ORDER", "PO No: EN-PO-2026-881", "Buyer: Customer A", "Currency: CNY"])
    ws.append(["Line", "Part Description", "Size", "Order Qty", "Unit", "Special Note"])
    ws.append([1, "304 Stainless Hex Socket Cap Bolt", "M8x30", 200, "pcs", "Laser mark DIN912 on carton"])
    ws.append([2, "Cr-V Ratchet Combination Wrench", "14mm", 15, "pcs", "Individual polybag"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_chinese_po_csv() -> bytes:
    """Format 2: Different customer's Chinese CSV PO with totally different column layout."""
    content = (
        "采购单号：ZH-PO-902\n"
        "商品名称,型号,订购量,计量单位,备注\n"
        "304不锈钢六角螺母,DIN934-M8,500,件,正常包装\n"
        "含钴麻花钻头,M35-DB-60,40,支,急用请优先排单\n"
    )
    return content.encode("utf-8")


def test_batch3_two_different_formats_english_and_chinese_pos_to_bilingual_so(tmp_path: Path):
    app = create_app(settings=_make_settings(tmp_path), erp_adapter=SyntheticErpAdapter())
    client = TestClient(app)

    # 1. Pure English Excel PO -> fixed bilingual Sales Order (dynamic parse + suggestedProfile)
    r_en = client.post(
        "/api/v1/orders/upload",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk", "Idempotency-Key": "b3-en-1"},
        files={"file": ("cust_a_english_po.xlsx", _make_english_po_xlsx(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"orderType": "sales_order", "message": "客户A发来的纯英文邮件采购单", "partnerId": "CUST-A", "approvalMode": "0"},
    )
    assert r_en.status_code == 200
    d_en = r_en.json()["data"]
    so_en = d_en["order"]
    assert so_en["externalPoNo"] == "EN-PO-2026-881"
    assert d_en["sourceAttachmentUrl"].endswith("/source-attachment")
    assert d_en["suggestedProfile"] is not None

    # Verify mandatory bilingual item names from inventory master + preserved English requirement
    assert len(so_en["lines"]) == 2
    assert so_en["lines"][0]["productId"] == "HW-BOLT-M8X30"
    assert "304不锈钢内六角螺栓 M8×30" in so_en["lines"][0]["bilingualName"]
    assert "304 Stainless Hex Socket Cap Bolt M8x30" in so_en["lines"][0]["bilingualName"]
    assert "Laser mark DIN912" in so_en["lines"][0]["englishRequirement"]
    assert so_en["lines"][1]["productId"] == "HW-WRENCH-14"
    assert "铬钒钢棘轮梅花扳手 14mm" in so_en["lines"][1]["bilingualName"]

    # Download fixed bilingual Excel & verify Chinese+English cell and zero courier fields
    xlsx_resp = client.get(d_en["exportUrl"])
    assert xlsx_resp.status_code == 200
    out_xlsx = tmp_path / "bilingual_so.xlsx"
    out_xlsx.write_bytes(xlsx_resp.content)
    wb = openpyxl.load_workbook(str(out_xlsx))
    ws = wb.active
    assert ws.title == "固定中英对照销售单"
    item_cell = str(ws["C8"].value)
    assert "304不锈钢内六角螺栓 M8×30" in item_cell and "304 Stainless Hex Socket Cap Bolt M8x30" in item_cell
    all_text = "\n".join(str(cell.value or "") for row in ws.iter_rows() for cell in row)
    assert "快递单号" not in all_text

    # Download formal PDF & original attachment
    pdf_resp = client.get(d_en["exportPdfUrl"])
    assert pdf_resp.status_code == 200 and pdf_resp.content.startswith(b"%PDF-")
    att_resp = client.get(d_en["sourceAttachmentUrl"])
    assert att_resp.status_code == 200 and len(att_resp.content) > 500

    # 2. Save suggested Profile for Customer A -> re-upload hits profile_exact!
    prof_save = client.post(
        "/api/v1/order-profiles",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
        json={
            "customerId": "CUST-A",
            "name": "客户A英文Excel标准模板",
            "headerRowHint": d_en["suggestedProfile"]["headerRowHint"],
            "columnMap": d_en["suggestedProfile"]["columnMap"],
        },
    )
    assert prof_save.status_code == 200
    prof_id = prof_save.json()["data"]["id"]

    r_en2 = client.post(
        "/api/v1/orders/upload",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk", "Idempotency-Key": "b3-en-2"},
        files={"file": ("cust_a_english_po_v2.xlsx", _make_english_po_xlsx(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"orderType": "sales_order", "partnerId": "CUST-A"},
    )
    assert r_en2.status_code == 200
    assert r_en2.json()["data"]["parseMode"] == "profile_exact"
    assert r_en2.json()["data"]["profileId"] == prof_id

    # 3. Format 2: Customer B Chinese CSV PO -> fixed bilingual Sales Order
    r_zh = client.post(
        "/api/v1/orders/upload",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk", "Idempotency-Key": "b3-zh-1"},
        files={"file": ("cust_b_po.csv", _make_chinese_po_csv(), "text/csv")},
        data={"orderType": "sales_order", "partnerId": "CUST-B"},
    )
    assert r_zh.status_code == 200
    so_zh = r_zh.json()["data"]["order"]
    assert so_zh["externalPoNo"] == "ZH-PO-902"
    assert so_zh["lines"][0]["productId"] == "HW-NUT-M8"
    assert "304 Stainless Hex Nut M8" in so_zh["lines"][0]["bilingualName"]
    assert so_zh["lines"][1]["productId"] == "HW-DRILL-6MM"


def test_batch3_purchase_order_parity_and_customer_amendment_diff_shipped_lock(tmp_path: Path):
    app = create_app(settings=_make_settings(tmp_path), erp_adapter=SyntheticErpAdapter())
    client = TestClient(app)

    # 1. Purchase Order creation from chat -> 2-stage approval
    po_resp = client.post(
        "/api/v1/orders/chat",
        headers={"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk", "Idempotency-Key": "b3-po-1"},
        json={
            "orderType": "purchase_order",
            "partnerId": "SUP-01",
            "message": "向温州恒固紧固件厂采购 500件 M8x30内六角螺栓 和 1000件 M8六角螺母",
            "approvalMode": 2,
        },
    )
    assert po_resp.status_code == 200
    po_id = po_resp.json()["data"]["erpOrderId"]
    assert po_id.startswith("PUR-ORD-")

    sub_po = client.post(
        f"/api/v1/orders/{po_id}/submit",
        headers={"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk"},
        json={"submitNote": "常规补货提交经理"},
    )
    assert sub_po.status_code == 200 and sub_po.json()["data"]["stage"] == "pending_manager"

    conf_po = client.post(
        f"/api/v1/orders/{po_id}/confirm",
        headers={"X-Operator": "purch_mgr_01", "X-Role": "purchase_manager"},
        json={"confirmNote": "同意采购", "requireSubmittedStage": True},
    )
    assert conf_po.status_code == 200 and conf_po.json()["data"]["stage"] == "confirmed"

    # 2. Sales Order -> record partial shipment (60 of 100 bolts shipped) -> Amendment Diff MUST block qty < 60 or delete!
    so_resp = client.post(
        "/api/v1/orders/chat",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk", "Idempotency-Key": "b3-so-amend"},
        json={
            "orderType": "sales_order",
            "partnerId": "CUST-A",
            "message": "客户A下单 100件 M8x30内六角螺栓，20把 14mm梅花扳手",
        },
    )
    assert so_resp.status_code == 200
    so_id = so_resp.json()["data"]["erpOrderId"]

    # Record 60 bolts already shipped
    ship_resp = client.post(
        f"/api/v1/orders/{so_id}/shipped-qty",
        headers={"X-Operator": "wh_clerk_01", "X-Role": "warehouse_clerk"},
        json={"shippedByProduct": {"HW-BOLT-M8X30": "60"}},
    )
    assert ship_resp.status_code == 200

    # Preview invalid amendment: customer tries to cut bolts from 100 down to 40 (< 60 shipped!)
    bad_prev = client.post(
        f"/api/v1/orders/{so_id}/amend/preview",
        json={
            "reason": "客户邮件要求减量至40",
            "lines": [
                {"productId": "HW-BOLT-M8X30", "quantity": "40", "uom": "件", "rate": "0.90"},
                {"productId": "HW-WRENCH-14", "quantity": "20", "uom": "把", "rate": "27.50"},
            ],
        },
    )
    assert bad_prev.status_code == 200
    assert bad_prev.json()["data"]["canApply"] is False
    assert bad_prev.json()["data"]["blocked"][0]["code"] == "QTY_BELOW_SHIPPED"

    # Applying the invalid amendment MUST fail 422 AMENDMENT_SHIPPED_LOCKED
    bad_apply = client.post(
        f"/api/v1/orders/{so_id}/amend/apply",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
        json={
            "reason": "尝试强制改小",
            "lines": [
                {"productId": "HW-BOLT-M8X30", "quantity": "40", "uom": "件", "rate": "0.90"},
                {"productId": "HW-WRENCH-14", "quantity": "20", "uom": "把", "rate": "27.50"},
            ],
        },
    )
    assert bad_apply.status_code == 422

    # Valid amendment: bolts changed 100 -> 80 (>= 60 shipped), wrench deleted (0 shipped), drill added!
    good_prev = client.post(
        f"/api/v1/orders/{so_id}/amend/preview",
        json={
            "reason": "客户邮件改单：螺栓减至80件，取消扳手，新增10支6mm钻头",
            "lines": [
                {"productId": "HW-BOLT-M8X30", "quantity": "80", "uom": "件", "rate": "0.90"},
                {"productId": "HW-DRILL-6MM", "quantity": "10", "uom": "支", "rate": "9.00"},
            ],
        },
    )
    assert good_prev.status_code == 200
    gp = good_prev.json()["data"]
    assert gp["canApply"] is True
    assert len(gp["modified"]) == 1 and len(gp["removed"]) == 1 and len(gp["added"]) == 1

    good_apply = client.post(
        f"/api/v1/orders/{so_id}/amend/apply",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
        json={
            "reason": "客户邮件改单：螺栓减至80件，取消扳手，新增10支6mm钻头",
            "lines": [
                {"productId": "HW-BOLT-M8X30", "quantity": "80", "uom": "件", "rate": "0.90"},
                {"productId": "HW-DRILL-6MM", "quantity": "10", "uom": "支", "rate": "9.00"},
            ],
        },
    )
    assert good_apply.status_code == 200
    applied = good_apply.json()["data"]
    assert applied["order"]["revision"] == 2
    assert applied["order"]["grandTotal"] == "162.00"  # 80*0.90 + 10*9.00 = 72 + 90
    assert applied["order"]["lines"][0]["shippedQty"] == "60"
    assert applied["order"]["lines"][0]["remainingQty"] == "20"
    assert len(applied["amendmentHistory"]) == 1
