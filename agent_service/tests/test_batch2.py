"""Batch 2 comprehensive tests: file upload, SKU alias flywheel, UOM conversion, quick SKU, inline edit + Diff, 3-mode approval, configurable 2-stage flow, and PDF/XLSX export."""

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


def _make_inquiry_xlsx_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["品名", "规格型号", "数量", "单位", "备注"])
    ws.append(["客户定制暗黑六角螺丝", "M8*30", 2, "盒", "按盒报价测试"])
    ws.append(["未知新型钛合金垫片", "TI-W10", 50, "件", "未建档商品"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_batch2_file_upload_uom_alias_flywheel_and_quick_product(tmp_path: Path):
    app = create_app(settings=_make_settings(tmp_path), erp_adapter=SyntheticErpAdapter())
    client = TestClient(app)

    # 1. Upload Excel inquiry for Customer A (2 boxes of M8*30 bolt + 1 unmatched titanium washer)
    resp = client.post(
        "/api/v1/chat/quotation/upload",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk", "Idempotency-Key": "b2-file-1"},
        files={"file": ("cust_a_rfq.xlsx", _make_inquiry_xlsx_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"message": "客户A发来的询价单", "customerId": "CUST-A", "approvalMode": "0"},
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    qid = data["erpQuotationId"]
    # Auto-routed to Mode 3 because of unmatched item
    assert data["approvalMode"] == 3
    assert len(data["unmatchedItems"]) == 1
    assert "钛合金垫片" in data["unmatchedItems"][0]["rawText"]

    # Check box UOM conversion: 2 boxes * 50 pcs/box = 100 pcs; tier-2 stock rate 0.90 -> 45.00/box -> total 90.00
    line0 = data["quotation"]["lines"][0]
    assert line0["productId"] == "HW-BOLT-M8X30"
    assert line0["uom"] == "盒"
    assert line0["conversionFactor"] == "50"
    assert line0["rate"] == "45.00"
    assert line0["amount"] == "90.00"

    # 2. Inline quick-create the unmatched product & bind its raw alias
    qp = client.post(
        "/api/v1/erp/products/quick",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
        json={
            "id": "HW-WASHER-TI10",
            "label": "钛合金平垫片 M10",
            "englishName": "Titanium Flat Washer M10",
            "specification": "M10",
            "model": "TI-W10",
            "uom": "件",
            "tier2Price": "3.50",
            "minimumSale": "2.80",
            "stockQty": "500",
            "bindAliasRawText": data["unmatchedItems"][0]["rawText"],
            "bindCustomerId": "CUST-A",
        },
    )
    assert qp.status_code == 200
    assert qp.json()["data"]["product"]["id"] == "HW-WASHER-TI10"
    assert qp.json()["data"]["alias"]["productId"] == "HW-WASHER-TI10"

    # 3. Operator manually edits draft: adds the newly created product + keeps original rawText -> writes back aliases
    upd = client.put(
        f"/api/v1/quotations/{qid}",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
        json={
            "revision": 1,
            "customerId": "CUST-A",
            "approvalMode": 2,
            "lines": [
                {
                    "productId": "HW-BOLT-M8X30",
                    "quantity": "2",
                    "uom": "盒",
                    "rate": "45.00",
                    "rawText": "客户定制暗黑六角螺丝 M8*30",
                    "remark": "按盒核对",
                },
                {
                    "productId": "HW-WASHER-TI10",
                    "quantity": "50",
                    "uom": "件",
                    "rate": "3.50",
                    "rawText": "未知新型钛合金垫片 TI-W10",
                    "remark": "快捷建品新增",
                },
            ],
        },
    )
    assert upd.status_code == 200
    upd_data = upd.json()["data"]
    assert upd_data["quotation"]["grandTotal"] == "265.00"  # 90 + 175
    assert any(d["field"] == "lineAdded" for d in upd_data["humanDiff"])

    # 4. Alias flywheel verification: next inquiry with same weird phrasing hits Layer 2 alias_memory directly!
    second = client.post(
        "/api/v1/chat/quotation",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk", "Idempotency-Key": "b2-alias-hit"},
        json={"message": "客户定制暗黑六角螺丝 M8*30 3盒", "customerId": "CUST-A", "approvalMode": 2},
    )
    assert second.status_code == 200
    hit_line = second.json()["data"]["quotation"]["lines"][0]
    assert hit_line["productId"] == "HW-BOLT-M8X30"
    assert hit_line["matchSource"] == "alias_memory"
    assert hit_line["matchConfidence"] == 0.95


def test_batch2_three_modes_inline_edit_diff_two_stage_and_toggle(tmp_path: Path):
    app = create_app(settings=_make_settings(tmp_path), erp_adapter=SyntheticErpAdapter())
    client = TestClient(app)

    # Create Mode 2 quotation first
    r = client.post(
        "/api/v1/chat/quotation",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk", "Idempotency-Key": "b2-m3-1"},
        json={"message": "给客户A报价 100件 M8x30内六角螺栓，10把 14mm梅花扳手", "approvalMode": 0},
    )
    assert r.status_code == 200
    data = r.json()["data"]
    qid = data["erpQuotationId"]
    assert data["approvalMode"] == 2
    assert data["advisory"]["recommendation"] == "APPROVE"

    # Operator manually cuts wrench price below minimum sale (15.00 < 22.00) -> triggers belowMinimumSale + Mode 3 floor-fix option!
    cut = client.put(
        f"/api/v1/quotations/{qid}",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
        json={
            "revision": 1,
            "customerId": "CUST-A",
            "approvalMode": 3,
            "lines": [
                {"productId": "HW-BOLT-M8X30", "quantity": "100", "uom": "件", "rate": "0.90"},
                {"productId": "HW-WRENCH-14", "quantity": "10", "uom": "把", "rate": "15.00"},
            ],
        },
    )
    assert cut.status_code == 200
    cut_data = cut.json()["data"]
    assert cut_data["approvalMode"] == 3
    assert cut_data["advisory"]["recommendation"] == "REJECT"
    assert any(d["field"] == "rate" and d["before"] == "27.50" and d["after"] == "15.00" for d in cut_data["humanDiff"])
    opt_ids = [o["id"] for o in cut_data["decisionOptions"]]
    assert "opt_floor_fix" in opt_ids

    # Apply Mode 3 decision option "opt_floor_fix" -> restores wrench rate to 22.00 (minimumSale), total = 90 + 220 = 310.00
    applied = client.post(
        f"/api/v1/quotations/{qid}/approval-mode",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
        json={"approvalMode": 3, "selectedOptionId": "opt_floor_fix"},
    )
    assert applied.status_code == 200
    app_data = applied.json()["data"]
    assert app_data["selectedOptionId"] == "opt_floor_fix"
    assert app_data["quotation"]["grandTotal"] == "310.00"
    assert app_data["advisory"]["recommendation"] == "APPROVE"

    # Strict 2-stage: manager cannot confirm before clerk submits when requireSubmittedStage=True
    premature = client.post(
        f"/api/v1/quotations/{qid}/confirm",
        headers={"X-Operator": "sales_mgr_01", "X-Role": "sales_manager"},
        json={"confirmNote": "提前确认应被拒", "requireSubmittedStage": True},
    )
    assert premature.status_code == 409

    # Stage 1: Clerk submits to manager -> locks draft
    sub = client.post(
        f"/api/v1/quotations/{qid}/submit",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
        json={"submitNote": "已套用模式3合规方案，请经理复核"},
    )
    assert sub.status_code == 200
    assert sub.json()["data"]["stage"] == "pending_manager"

    # Editing a pending_manager quotation is blocked (409 DRAFT_LOCKED)
    locked_edit = client.put(
        f"/api/v1/quotations/{qid}",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
        json={
            "customerId": "CUST-A",
            "lines": [{"productId": "HW-BOLT-M8X30", "quantity": "100", "uom": "件", "rate": "0.90"}],
        },
    )
    assert locked_edit.status_code == 409

    # Stage 2a: Manager rejects back to clerk with reason -> unlocks draft
    rej = client.post(
        f"/api/v1/quotations/{qid}/reject",
        headers={"X-Operator": "sales_mgr_01", "X-Role": "sales_manager"},
        json={"reason": "请把螺栓数量改为120件后重提"},
    )
    assert rej.status_code == 200
    assert rej.json()["data"]["stage"] == "draft"
    assert "120件" in rej.json()["data"]["rejectReason"]

    # Clerk updates quantity to 120 and re-submits
    re_edit = client.put(
        f"/api/v1/quotations/{qid}",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
        json={
            "customerId": "CUST-A",
            "approvalMode": 3,
            "lines": [
                {"productId": "HW-BOLT-M8X30", "quantity": "120", "uom": "件", "rate": "0.90"},
                {"productId": "HW-WRENCH-14", "quantity": "10", "uom": "把", "rate": "22.00"},
            ],
        },
    )
    assert re_edit.status_code == 200
    assert re_edit.json()["data"]["quotation"]["grandTotal"] == "328.00"

    sub2 = client.post(
        f"/api/v1/quotations/{qid}/submit",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
        json={"submitNote": "已按经理意见改为120件"},
    )
    assert sub2.status_code == 200

    # Self-approval still blocked
    self_ok = client.post(
        f"/api/v1/quotations/{qid}/confirm",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_manager"},
        json={"confirmNote": "自批", "requireSubmittedStage": True},
    )
    assert self_ok.status_code == 403

    # Stage 2b: Manager confirms -> confirmed + PDF & XLSX both valid
    conf = client.post(
        f"/api/v1/quotations/{qid}/confirm",
        headers={"X-Operator": "sales_mgr_01", "X-Role": "sales_manager"},
        json={"confirmNote": "同意", "requireSubmittedStage": True},
    )
    assert conf.status_code == 200
    assert conf.json()["data"]["stage"] == "confirmed"

    pdf_resp = client.get(f"/api/v1/quotations/{qid}/export.pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.content.startswith(b"%PDF-")
    assert len(pdf_resp.content) > 1500

    # Policy Toggle test: switch requireManagerApproval=False -> clerk can self-confirm directly from draft!
    pol = client.put(
        "/api/v1/policies/approval",
        headers={"X-Operator": "sales_mgr_01", "X-Role": "sales_manager"},
        json={"requireManagerApproval": False},
    )
    assert pol.status_code == 200
    assert pol.json()["data"]["requireManagerApproval"] is False

    r2 = client.post(
        "/api/v1/chat/quotation",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk", "Idempotency-Key": "b2-self-confirm"},
        json={"message": "给客户B报价 200件 M8六角螺母", "approvalMode": 1},
    )
    assert r2.status_code == 200
    q2 = r2.json()["data"]["erpQuotationId"]
    self_confirm_ok = client.post(
        f"/api/v1/quotations/{q2}/confirm",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
        json={"confirmNote": "单人自确认定稿", "requireSubmittedStage": True},
    )
    assert self_confirm_ok.status_code == 200
    assert self_confirm_ok.json()["data"]["stage"] == "confirmed"
    assert self_confirm_ok.json()["data"]["confirmedBy"] == "sales_clerk_01"


def test_mode3_option_isolation_no_compound_discount(tmp_path: Path) -> None:
    """Switching back and forth between Option A and Option B must NEVER compound 95% discounts."""
    client = TestClient(create_app(settings=_make_settings(tmp_path), erp_adapter=SyntheticErpAdapter()))
    clerk = {"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"}

    resp = client.post(
        "/api/v1/chat/quotation",
        headers={**clerk, "Idempotency-Key": "b2-iso-1"},
        json={"message": "客户A询价 100件 M8x30内六角螺栓 和 10把 14mm梅花扳手", "approvalMode": 3},
    )
    assert resp.status_code == 200, resp.text
    d0 = resp.json()["data"]
    qid = d0["erpQuotationId"]

    opt_a0 = next(o for o in d0["decisionOptions"] if o["id"] == "opt_current")
    opt_b0 = next(o for o in d0["decisionOptions"] if o["id"] == "opt_safe_discount")
    base_total = opt_a0["grandTotal"]
    disc_total = opt_b0["grandTotal"]
    assert base_total == "365.00"
    assert disc_total != base_total

    # Toggle B -> A -> B -> A -> B repeatedly
    for target_opt, expected_total in [
        ("opt_safe_discount", disc_total),
        ("opt_current", base_total),
        ("opt_safe_discount", disc_total),
        ("opt_safe_discount", disc_total),  # idempotent repeat
        ("opt_current", base_total),
        ("opt_safe_discount", disc_total),
    ]:
        sw = client.post(
            f"/api/v1/quotations/{qid}/approval-mode",
            headers=clerk,
            json={"approvalMode": 3, "selectedOptionId": target_opt},
        )
        assert sw.status_code == 200, sw.text
        sd = sw.json()["data"]
        assert sd["quotation"]["grandTotal"] == expected_total
        assert sd["selectedOptionId"] == target_opt
        # Frozen option prices MUST remain identical every single time!
        cur_a = next(o for o in sd["decisionOptions"] if o["id"] == "opt_current")
        cur_b = next(o for o in sd["decisionOptions"] if o["id"] == "opt_safe_discount")
        assert cur_a["grandTotal"] == base_total
        assert cur_b["grandTotal"] == disc_total

    # Mode switch (3 -> 2 -> 3) must also preserve frozen options without re-discounting!
    m2 = client.post(f"/api/v1/quotations/{qid}/approval-mode", headers=clerk, json={"approvalMode": 2})
    assert m2.status_code == 200
    m3 = client.post(f"/api/v1/quotations/{qid}/approval-mode", headers=clerk, json={"approvalMode": 3})
    assert m3.status_code == 200
    assert next(o for o in m3.json()["data"]["decisionOptions"] if o["id"] == "opt_safe_discount")["grandTotal"] == disc_total

    # Manual human edit cleanly re-anchors decision options to the new manual baseline and clears selectedOptionId
    edit = client.put(
        f"/api/v1/quotations/{qid}",
        headers=clerk,
        json={
            "customerId": "CUST-A",
            "approvalMode": 3,
            "lines": [
                {"productId": "HW-BOLT-M8X30", "quantity": "100", "uom": "件", "rate": "1.00"},
                {"productId": "HW-WRENCH-14", "quantity": "10", "uom": "把", "rate": "30.00"},
            ],
        },
    )
    assert edit.status_code == 200, edit.text
    ed = edit.json()["data"]
    assert ed["selectedOptionId"] == ""
    assert next(o for o in ed["decisionOptions"] if o["id"] == "opt_current")["grandTotal"] == "400.00"
    assert next(o for o in ed["decisionOptions"] if o["id"] == "opt_safe_discount")["grandTotal"] == "380.00"
