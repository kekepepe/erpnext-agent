"""v2-Batch 1 Offline Multi-Format Document Preview & Access-Controlled File Aggregator.
Supports PDF, Excel (.xlsx/.csv), Word (.docx), plain text (.txt), and Images (.png/.jpg/.webp)
100% locally offline (zero third-party cloud viewer, strict role-based read permission check,
and sandboxed path validation).
"""

from __future__ import annotations

import csv
import io
import mimetypes
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

import openpyxl

from ..erp.port import ErpAdapterError
from ..erp.synthetic import normalize_role
from ..storage import AgentStore

# Role read-permission matrix per document domain
DOC_READ_ROLES: dict[str, set[str]] = {
    "quotation": {"R1销售经办", "R1销售经理", "R1业务负责人", "System Manager"},
    "sales_order": {"R1销售经办", "R1销售经理", "R1库存经办", "R1业务负责人", "System Manager"},
    "purchase_order": {"R1采购经办", "R1采购经理", "R1库存经办", "R1业务负责人", "System Manager"},
    "screenshot_purchase": {"R1采购经办", "R1采购经理", "R1库存经办", "R1业务负责人", "System Manager"},
    "shipment": {"R1销售经办", "R1销售经理", "R1库存经办", "R1业务负责人", "System Manager"},
    "computer_use_artifact": {
        "R1销售经办",
        "R1销售经理",
        "R1采购经办",
        "R1采购经理",
        "R1库存经办",
        "R1业务负责人",
        "System Manager",
    },
}

DOC_TYPE_LABELS: dict[str, str] = {
    "quotation": "报价单",
    "sales_order": "销售订单",
    "purchase_order": "采购订单",
    "screenshot_purchase": "淘宝截图采购单",
    "shipment": "分批发货装箱单",
    "computer_use_artifact": "受控沙盒抓取产物",
}


def infer_doc_type(doc_id: str, explicit_type: str | None = None) -> str:
    raw_type = (explicit_type or "").strip().lower()
    if raw_type in DOC_READ_ROLES:
        return raw_type
    upper = (doc_id or "").strip().upper()
    if upper.startswith("SAL-QTN-"):
        return "quotation"
    if upper.startswith("SAL-ORD-"):
        return "sales_order"
    if upper.startswith("PUR-ORD-"):
        return "purchase_order"
    if upper.startswith("TB-"):
        return "screenshot_purchase"
    if upper.startswith("SHP-"):
        return "shipment"
    if upper.startswith("CU-"):
        return "computer_use_artifact"
    return raw_type or "sales_order"


def _assert_read_permission(doc_type: str, operator: str, role: str) -> None:
    if not operator or operator == "Guest":
        raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录后再预览单据文件。")
    canonical = normalize_role(role)
    allowed = DOC_READ_ROLES.get(doc_type)
    if allowed is not None and canonical not in allowed:
        raise ErpAdapterError(
            403,
            "FORBIDDEN",
            f"当前角色「{canonical}」无权预览{DOC_TYPE_LABELS.get(doc_type, doc_type)}文件。",
        )


def _detect_preview_kind(path: Path) -> str:
    ext = path.suffix.lower().lstrip(".")
    if ext == "pdf":
        return "pdf"
    if ext in ("xlsx", "xlsm", "csv"):
        return "xlsx"
    if ext == "docx":
        return "docx"
    if ext in ("png", "jpg", "jpeg", "webp", "gif"):
        return "image"
    return "text"


def _safe_existing_path(raw_path: str | None, allowed_root: Path) -> Path | None:
    if not raw_path:
        return None
    try:
        p = Path(raw_path).resolve()
        root = allowed_root.resolve()
        if not p.is_file():
            return None
        if not p.is_relative_to(root):
            return None
        return p
    except Exception:
        return None


def collect_document_files(
    *,
    doc_type: str,
    doc_id: str,
    operator: str,
    role: str,
    store: AgentStore,
    data_dir: Path,
) -> dict[str, Any]:
    """Collect all authorized previewable files attached to or generated for a business document."""
    eff_type = infer_doc_type(doc_id, doc_type)
    _assert_read_permission(eff_type, operator, role)

    entries: list[dict[str, Any]] = []
    title = f"{DOC_TYPE_LABELS.get(eff_type, eff_type)} {doc_id}"
    partner_name = ""
    status_text = ""

    def _add(file_key: str, label: str, raw_path: str | None, display_filename: str = "") -> None:
        p = _safe_existing_path(raw_path, data_dir)
        if not p:
            return
        kind = _detect_preview_kind(p)
        fname = display_filename or p.name
        mime, _ = mimetypes.guess_type(fname)
        entries.append(
            {
                "fileKey": file_key,
                "label": label,
                "filename": fname,
                "kind": kind,
                "mimeType": mime or "application/octet-stream",
                "sizeBytes": p.stat().st_size,
                "path": p,  # stripped before returning to client
                "streamUrl": f"/api/v2/documents/{eff_type}/{doc_id}/files/{file_key}/stream",
                "downloadUrl": f"/api/v2/documents/{eff_type}/{doc_id}/files/{file_key}/stream?download=1",
                "previewDataUrl": f"/api/v2/documents/{eff_type}/{doc_id}/files/{file_key}/preview",
            }
        )

    if eff_type == "quotation":
        rec = store.get_quotation_record(doc_id)
        if not rec:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到报价单：{doc_id}")
        pkg = store.get_approval_package(rec["erpQuotationId"]) or {}
        partner_name = rec.get("customerName", "")
        status_text = pkg.get("stage") or rec.get("status", "")
        _add("formal_pdf", "正式报价单 (PDF)", pkg.get("exportPdfPath"), f"{rec['erpQuotationId']}.pdf")
        _add("fixed_xlsx", "固定表格报价单 (Excel)", rec.get("exportXlsxPath"), f"{rec['erpQuotationId']}.xlsx")

    elif eff_type in ("sales_order", "purchase_order"):
        rec = store.get_order_record(doc_id)
        if not rec:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到订单：{doc_id}")
        eff_type = rec["orderType"]
        _assert_read_permission(eff_type, operator, role)
        title = f"{DOC_TYPE_LABELS.get(eff_type, eff_type)} {rec['erpOrderId']}"
        pkg = store.get_order_approval_package(rec["erpOrderId"]) or {}
        partner_name = rec.get("partnerName", "")
        status_text = pkg.get("stage") or rec.get("status", "")
        pdf_label = "中英对照销售单 (PDF)" if eff_type == "sales_order" else "正式采购单 (PDF)"
        xlsx_label = "中英对照销售单 (Excel)" if eff_type == "sales_order" else "固定采购单 (Excel)"
        _add("formal_pdf", pdf_label, rec.get("exportPdfPath"), f"{rec['erpOrderId']}.pdf")
        _add("fixed_xlsx", xlsx_label, rec.get("exportXlsxPath"), f"{rec['erpOrderId']}.xlsx")
        if rec.get("sourceAttachmentPath"):
            src_name = rec.get("sourceFilename") or Path(rec["sourceAttachmentPath"]).name
            _add("source_attachment", f"客户原始来单 ({Path(src_name).suffix.lstrip('.').upper() or '文件'})", rec.get("sourceAttachmentPath"), src_name)
        if eff_type == "sales_order":
            for sh in store.list_shipments(sales_order_id=rec["erpOrderId"]):
                bno = sh.get("batchNo", 1)
                _add(f"pack_{sh['id']}_pdf", f"第{bno}批装箱单 (PDF)", sh.get("packingListPdfPath"), f"装箱单-{sh['id']}.pdf")
                _add(f"pack_{sh['id']}_xlsx", f"第{bno}批装箱单 (Excel)", sh.get("packingListXlsxPath"), f"装箱单-{sh['id']}.xlsx")
        else:
            # Also attach linked Taobao screenshot if this PO came from screenshot purchase
            for sc in store.list_screenshot_purchases(limit=100):
                if sc.get("linkedPoId") == rec["erpOrderId"] and sc.get("imagePath"):
                    _add(f"screenshot_{sc['id']}", "原始采购截图", sc.get("imagePath"), sc.get("imageFilename") or f"{sc['id']}.png")

    elif eff_type == "screenshot_purchase":
        rec = store.get_screenshot_purchase(doc_id)
        if not rec:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到淘宝截图采购单：{doc_id}")
        partner_name = rec.get("shopName") or rec.get("platform", "")
        status_text = rec.get("status", "")
        _add("screenshot_img", "原始采购截图", rec.get("imagePath"), rec.get("imageFilename") or f"{rec['id']}.png")
        if rec.get("linkedPoId"):
            po_rec = store.get_order_record(rec["linkedPoId"])
            if po_rec:
                _add("linked_po_pdf", f"关联采购单 {po_rec['erpOrderId']} (PDF)", po_rec.get("exportPdfPath"), f"{po_rec['erpOrderId']}.pdf")
                _add("linked_po_xlsx", f"关联采购单 {po_rec['erpOrderId']} (Excel)", po_rec.get("exportXlsxPath"), f"{po_rec['erpOrderId']}.xlsx")

    elif eff_type == "shipment":
        shipments = [s for s in store.list_shipments() if s["id"] == doc_id]
        if not shipments:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到发货单：{doc_id}")
        sh = shipments[0]
        partner_name = sh.get("salesOrderId", "")
        status_text = f"第{sh.get('batchNo', 1)}批发货"
        _add("pack_pdf", "随箱分批装箱单 (PDF)", sh.get("packingListPdfPath"), f"装箱单-{sh['id']}.pdf")
        _add("pack_xlsx", "随箱分批装箱单 (Excel)", sh.get("packingListXlsxPath"), f"装箱单-{sh['id']}.xlsx")

    elif eff_type == "computer_use_artifact":
        task = store.get_computer_use_task(doc_id)
        if not task:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到受控沙盒任务：{doc_id}")
        canonical = normalize_role(role)
        if task["operator"] != operator and canonical not in {"R1业务负责人", "R1销售经理", "R1采购经理", "System Manager"}:
            raise ErpAdapterError(403, "FORBIDDEN", "受控浏览器沙盒产物仅限任务发起人或老板/经理预览。")
        partner_name = task.get("targetHost", "")
        status_text = task.get("status", "")
        for art in task.get("artifacts") or []:
            _add(art["fileKey"], art["label"], art.get("filePath"), art.get("filename") or f"{doc_id}.xlsx")
        for snap in task.get("snapshots") or []:
            _add(f"snap_{snap['stepNo']}", snap["label"], snap.get("filePath"), f"{doc_id}-step{snap['stepNo']}.png")

    store.record_audit(
        operator=operator,
        role=role,
        action="preview_document_file",
        target_type=eff_type,
        target_id=doc_id,
        status="OK",
        detail={"fileCount": len(entries)},
    )

    return {
        "docType": eff_type,
        "docTypeLabel": DOC_TYPE_LABELS.get(eff_type, eff_type),
        "docId": doc_id,
        "title": title,
        "partnerName": partner_name,
        "status": status_text,
        "files": [{k: v for k, v in e.items() if k != "path"} for e in entries],
        "_internalFiles": {e["fileKey"]: e for e in entries},
    }


def _parse_xlsx_preview(path: Path) -> dict[str, Any]:
    if path.suffix.lower() == ".csv":
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        rows = list(csv.reader(io.StringIO(text)))[:200]
        max_cols = max((len(r) for r in rows), default=0)
        return {
            "kind": "xlsx",
            "sheets": [{"name": "CSV 表格", "rows": rows, "maxCols": max_cols, "mergedRanges": []}],
        }

    wb = openpyxl.load_workbook(str(path), data_only=True)
    sheets_out: list[dict[str, Any]] = []
    for name in wb.sheetnames[:10]:
        ws = wb[name]
        rows: list[list[str]] = []
        max_cols = 0
        for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
            if r_idx >= 200:
                break
            vals = ["" if v is None else str(v) for v in row]
            # Trim trailing empty cells per row
            while vals and vals[-1] == "":
                vals.pop()
            if vals:
                max_cols = max(max_cols, len(vals))
            rows.append(vals)
        # Drop trailing completely empty rows
        while rows and not rows[-1]:
            rows.pop()
        # Pad rows to max_cols for aligned grid rendering
        aligned = [r + [""] * (max_cols - len(r)) for r in rows]
        merged = [str(rng) for rng in ws.merged_cells.ranges]
        sheets_out.append({"name": name, "rows": aligned, "maxCols": max_cols, "mergedRanges": merged})
    return {"kind": "xlsx", "sheets": sheets_out}


def _parse_docx_preview(path: Path) -> dict[str, Any]:
    """Offline, zero-XSS structured Word (.docx) preview extracting headings, paragraphs, and tables."""
    blocks: list[dict[str, Any]] = []
    with zipfile.ZipFile(str(path)) as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    body = root.find("w:body", ns)
    if body is not None:
        for child in list(body):
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "p":
                text = "".join(t.text or "" for t in child.findall(".//w:t", ns)).strip()
                if not text:
                    continue
                pstyle_el = child.find("w:pPr/w:pStyle", ns)
                style_val = pstyle_el.attrib.get(f"{{{ns['w']}}}val", "") if pstyle_el is not None else ""
                if style_val.lower().startswith("heading") or style_val.lower() == "title":
                    blocks.append({"type": "heading", "text": text, "style": style_val})
                else:
                    blocks.append({"type": "paragraph", "text": text})
            elif tag == "tbl":
                tbl_rows: list[list[str]] = []
                for tr in child.findall("w:tr", ns):
                    row_cells = [
                        "".join(t.text or "" for t in tc.findall(".//w:t", ns)).strip()
                        for tc in tr.findall("w:tc", ns)
                    ]
                    if any(row_cells):
                        tbl_rows.append(row_cells)
                if tbl_rows:
                    max_c = max(len(r) for r in tbl_rows)
                    aligned = [r + [""] * (max_c - len(r)) for r in tbl_rows]
                    blocks.append({"type": "table", "rows": aligned})
    return {"kind": "docx", "blocks": blocks}


def build_file_preview_payload(
    *,
    doc_type: str,
    doc_id: str,
    file_key: str,
    operator: str,
    role: str,
    store: AgentStore,
    data_dir: Path,
) -> dict[str, Any]:
    bundle = collect_document_files(
        doc_type=doc_type,
        doc_id=doc_id,
        operator=operator,
        role=role,
        store=store,
        data_dir=data_dir,
    )
    entry = bundle["_internalFiles"].get(file_key)
    if not entry:
        raise ErpAdapterError(404, "FILE_NOT_FOUND", f"单据 {doc_id} 中找不到文件：{file_key}")

    path: Path = entry["path"]
    kind = entry["kind"]
    meta = {k: v for k, v in entry.items() if k != "path"}

    if kind == "xlsx":
        parsed = _parse_xlsx_preview(path)
        return {**meta, **parsed}
    if kind == "docx":
        parsed = _parse_docx_preview(path)
        return {**meta, **parsed}
    if kind == "pdf":
        return {**meta, "kind": "pdf"}
    if kind == "image":
        return {**meta, "kind": "image"}
    content = path.read_text(encoding="utf-8-sig", errors="replace")[:50000]
    return {**meta, "kind": "text", "content": content}


def resolve_authorized_file_path(
    *,
    doc_type: str,
    doc_id: str,
    file_key: str,
    operator: str,
    role: str,
    store: AgentStore,
    data_dir: Path,
) -> tuple[Path, str, str]:
    bundle = collect_document_files(
        doc_type=doc_type,
        doc_id=doc_id,
        operator=operator,
        role=role,
        store=store,
        data_dir=data_dir,
    )
    entry = bundle["_internalFiles"].get(file_key)
    if not entry:
        raise ErpAdapterError(404, "FILE_NOT_FOUND", f"单据 {doc_id} 中找不到文件：{file_key}")
    return entry["path"], entry["filename"], entry["mimeType"]
