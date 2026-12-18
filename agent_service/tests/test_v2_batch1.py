"""v2-Batch 1 tests:
1. Single-entry semantic router (`POST /api/v2/chat/dispatch`) routing into all 5+ dynamic canvases:
   quotation, sales order (including Word .docx upload!), purchase order, operational Q&A/fulfillment,
   Taobao screenshot, proactive alerts, and direct doc preview.
2. Offline multi-format document preview API (`PDF`, `Excel .xlsx`, `Word .docx`, `Image .png`)
   with strict role-based read permission enforcement (403 on cross-domain clerk access) & zero path leakage.
"""

from __future__ import annotations

import io
import zipfile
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


def _make_minimal_docx_bytes() -> bytes:
    """Create a real, standards-compliant minimal Word .docx containing a heading, paragraph, and PO table."""
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>"
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>PURCHASE ORDER PO-DOCX-2026-88</w:t></w:r></w:p>'
        "<w:p><w:r><w:t>Customer: Customer A (East China Precision)</w:t></w:r></w:p>"
        "<w:tbl>"
        "<w:tr>"
        "<w:tc><w:p><w:r><w:t>Item Description</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>Qty</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>UOM</w:t></w:r></w:p></w:tc>"
        "</w:tr>"
        "<w:tr>"
        "<w:tc><w:p><w:r><w:t>304 Stainless Hex Socket Cap Bolt M8x30</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>120</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>pcs</w:t></w:r></w:p></w:tc>"
        "</w:tr>"
        "</w:tbl>"
        "</w:body></w:document>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", doc_xml)
    return buf.getvalue()


def test_v2_single_entry_router_and_multi_canvas_dispatch(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    sales = {"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"}
    buyer = {"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk"}

    # 1. Workflows registry endpoint
    wf = client.get("/api/v2/workflows")
    assert wf.status_code == 200
    assert len(wf.json()["data"]["workflows"]) >= 6

    # 2. Quotation dispatch -> mounts quotation canvas + returns clickable docLink
    r_q = client.post(
        "/api/v2/chat/dispatch",
        headers=sales,
        data={"message": "给客户A报价 100件 M8x30内六角螺栓，10把 14mm梅花扳手", "approvalMode": "2"},
    )
    assert r_q.status_code == 200, r_q.text
    dq = r_q.json()["data"]
    assert dq["workflowId"] == "wf.sales.quotation"
    assert dq["canvas"]["widget"] == "quotation"
    qid = dq["docLinks"][0]["docId"]
    assert qid.startswith("SAL-QTN-")

    # 3. Direct preview intent -> returns previewDoc trigger
    r_prev = client.post(
        "/api/v2/chat/dispatch",
        headers=sales,
        data={"message": f"帮我预览报价单 {qid} 的 PDF 和 Excel"},
    )
    assert r_prev.status_code == 200
    assert r_prev.json()["data"]["workflowId"] == "wf.erp.doc_preview"
    assert r_prev.json()["data"]["previewDoc"]["docId"] == qid

    # 4. Operational Q&A dispatch -> mounts fulfillment canvas
    r_qa = client.post(
        "/api/v2/chat/dispatch",
        headers=sales,
        data={"message": "查一下最近哪些订单有欠货准备后续再发"},
    )
    assert r_qa.status_code == 200
    assert r_qa.json()["data"]["canvas"]["widget"] == "fulfillment"

    # 5. Proactive alerts dispatch -> scans and mounts alerts canvas
    r_alt = client.post(
        "/api/v2/chat/dispatch",
        headers=buyer,
        data={"message": "立即执行一次热销低库存和超时订单巡检"},
    )
    assert r_alt.status_code == 200
    assert r_alt.json()["data"]["workflowId"] == "wf.alerts.proactive"
    assert r_alt.json()["data"]["canvas"]["widget"] == "alerts"

    # 6. Taobao screenshot text dispatch -> mounts screenshot canvas
    r_tb = client.post(
        "/api/v2/chat/dispatch",
        headers=buyer,
        data={"message": "打开淘宝截图转采购入库工作台"},
    )
    assert r_tb.status_code == 200
    assert r_tb.json()["data"]["canvas"]["widget"] == "screenshot"

    # 7. Unmatched intent routes into L2 Dynamic Planner (or clarifying mode) cleanly
    r_un = client.post(
        "/api/v2/chat/dispatch",
        headers=sales,
        data={"message": "帮我把全公司去年每个月的毛利按区域画个三维雷达图"},
    )
    assert r_un.status_code == 200
    assert r_un.json()["data"]["matchType"] in ("unmatched", "dynamic_plan", "clarifying")


def test_v2_offline_preview_docx_xlsx_pdf_and_role_guards(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    sales = {"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"}
    buyer = {"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk"}

    # Upload a real Word .docx English customer PO via single-entry v2 chat!
    docx_bytes = _make_minimal_docx_bytes()
    r_so = client.post(
        "/api/v2/chat/dispatch",
        headers=sales,
        data={"message": "客户A发来的Word采购单，转中英对照销售单", "customerId": "CUST-A"},
        files={
            "file": (
                "CustomerA_PO.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert r_so.status_code == 200, r_so.text
    dso = r_so.json()["data"]
    assert dso["workflowId"] == "wf.sales.po_to_bilingual_so"
    assert dso["canvas"]["widget"] == "orders"
    so_id = dso["docLinks"][0]["docId"]
    assert so_id.startswith("SAL-ORD-")

    # 1. Sales clerk lists all aggregated files for this Sales Order -> PDF + Excel + original Word .docx!
    files_r = client.get(f"/api/v2/documents/sales_order/{so_id}/files", headers=sales)
    assert files_r.status_code == 200, files_r.text
    files = files_r.json()["data"]["files"]
    kinds = {f["kind"] for f in files}
    assert {"pdf", "xlsx", "docx"}.issubset(kinds)
    # Must NEVER expose server absolute path
    assert "path" not in files[0]

    # 2. Preview Word .docx offline structured blocks (heading + paragraph + table!)
    docx_key = next(f["fileKey"] for f in files if f["kind"] == "docx")
    docx_prev = client.get(f"/api/v2/documents/sales_order/{so_id}/files/{docx_key}/preview", headers=sales)
    assert docx_prev.status_code == 200, docx_prev.text
    blocks = docx_prev.json()["data"]["blocks"]
    assert any(b["type"] == "heading" and "PO-DOCX-2026-88" in b["text"] for b in blocks)
    assert any(b["type"] == "table" and len(b["rows"]) == 2 for b in blocks)

    # 3. Preview Excel .xlsx offline multi-sheet JSON
    xlsx_key = next(f["fileKey"] for f in files if f["kind"] == "xlsx")
    xlsx_prev = client.get(f"/api/v2/documents/sales_order/{so_id}/files/{xlsx_key}/preview", headers=sales)
    assert xlsx_prev.status_code == 200, xlsx_prev.text
    sheets = xlsx_prev.json()["data"]["sheets"]
    assert len(sheets) >= 1
    assert any("M8" in " ".join(r) for r in sheets[0]["rows"])

    # 4. Stream inline PDF bytes
    pdf_key = next(f["fileKey"] for f in files if f["kind"] == "pdf")
    pdf_stream = client.get(f"/api/v2/documents/sales_order/{so_id}/files/{pdf_key}/stream", headers=sales)
    assert pdf_stream.status_code == 200
    assert pdf_stream.content.startswith(b"%PDF-")
    assert "inline;" in pdf_stream.headers.get("content-disposition", "")

    # 5. Role permission guard: purchase_clerk CANNOT preview a Sales Order's files (403 FORBIDDEN!)
    denied = client.get(f"/api/v2/documents/sales_order/{so_id}/files", headers=buyer)
    assert denied.status_code == 403
    denied_stream = client.get(f"/api/v2/documents/sales_order/{so_id}/files/{pdf_key}/stream", headers=buyer)
    assert denied_stream.status_code == 403


def test_v2_live_erp_doc_offline_renderers_and_guards(tmp_path: Path) -> None:
    from agent_service.app.workflows.doc_preview import (
        _parse_docx_bytes_preview,
        _parse_xlsx_bytes_preview,
        render_erp_doc_docx_bytes,
        render_erp_doc_pdf_bytes,
        render_erp_doc_xlsx_bytes,
    )

    sample_cancelled_pinv = {
        "name": "ACC-PINV-2026-00003",
        "company": "R1合成发布验证公司",
        "supplier_name": "R1合成供应商",
        "posting_date": "2026-10-12",
        "due_date": "2026-11-11",
        "currency": "CNY",
        "docstatus": 2,
        "status": "Cancelled",
        "workflow_state": "已拒绝",
        "grand_total": 10000.00,
        "owner": "finance_01",
        "modified_by": "finance_reviewer",
        "items": [
            {
                "item_code": "HW-BOLT-M8X30",
                "item_name": "304不锈钢内六角螺栓 M8x30",
                "description": "304 Stainless Socket Cap Bolt M8x30",
                "uom": "件",
                "qty": 1000,
                "rate": 10.0,
                "amount": 10000.0,
            }
        ],
    }

    # 1. Formal PDF works even on cancelled docs (docstatus=2) without ERPNext 403 print block
    pdf_bytes = render_erp_doc_pdf_bytes("Purchase Invoice", sample_cancelled_pinv)
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 1000

    # 2. Excel (.xlsx) bytes render & round-trip offline preview without "人民币" prefix
    xlsx_bytes = render_erp_doc_xlsx_bytes("Purchase Invoice", sample_cancelled_pinv)
    xlsx_prev = _parse_xlsx_bytes_preview(xlsx_bytes, "ACC-PINV-2026-00003.xlsx")
    assert xlsx_prev["kind"] == "xlsx"
    flat_xlsx = " ".join(" ".join(r) for r in xlsx_prev["sheets"][0]["rows"])
    assert "ACC-PINV-2026-00003" in flat_xlsx
    assert "10,000.00" in flat_xlsx
    assert "人民币" not in flat_xlsx

    # 3. Word (.docx) bytes render & round-trip offline structured zero-XSS preview
    docx_bytes = render_erp_doc_docx_bytes("Purchase Invoice", sample_cancelled_pinv)
    docx_prev = _parse_docx_bytes_preview(docx_bytes)
    assert docx_prev["kind"] == "docx"
    assert any(b["type"] == "heading" and "已撤销单据" in b["text"] for b in docx_prev["blocks"])
    assert any(b["type"] == "table" and any("HW-BOLT-M8X30" in " ".join(r) for r in b["rows"]) for b in docx_prev["blocks"])

    # 4. API guards: missing session -> 401; SSRF / external URL on attachment preview -> 403
    client = _make_client(tmp_path)
    no_cookie = client.get("/api/v2/documents/erp-doc/Purchase%20Invoice/ACC-PINV-2026-00003/bundle")
    assert no_cookie.status_code == 401
    bad_att = client.get("/api/v2/documents/erp-attachment/preview?fileUrl=http://169.254.169.254/latest")
    assert bad_att.status_code == 403
    bad_traversal = client.get("/api/v2/documents/erp-attachment/preview?fileUrl=/files/../etc/passwd")
    assert bad_traversal.status_code == 403
