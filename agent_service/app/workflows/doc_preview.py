"""v2-Batch 1 Offline Multi-Format Document Preview & Access-Controlled File Aggregator.
Supports PDF, Excel (.xlsx/.csv), Word (.docx), plain text (.txt), and Images (.png/.jpg/.webp)
100% locally offline (zero third-party cloud viewer, strict role-based read permission check,
and sandboxed path validation).
"""

from __future__ import annotations

import csv
import io
import json
import mimetypes
import re
import xml.etree.ElementTree as ET
import zipfile
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import quote
from xml.sax.saxutils import escape as xml_escape

import httpx
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from ..agent.permissions import require_tool
from ..erp.port import ErpAdapterError
from ..agent.registry import DOC_ROLES
from ..auth import ADMIN_ROLES, actor_roles, get_current_actor_context
from ..erp.synthetic import normalize_role
from ..storage import AgentStore

_PDF_FONT_REGISTERED = False


def _ensure_pdf_cjk_font() -> str:
    global _PDF_FONT_REGISTERED
    if not _PDF_FONT_REGISTERED:
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        _PDF_FONT_REGISTERED = True
    return "STSong-Light"


ALLOWED_ERP_DOCTYPES: dict[str, dict[str, str]] = {
    "Quotation": {"label": "销售报价单", "partner_field": "party_name", "partner_label": "客户", "date_field": "transaction_date", "due_field": "valid_till"},
    "Sales Order": {"label": "销售订单", "partner_field": "customer_name", "partner_label": "客户", "date_field": "transaction_date", "due_field": "delivery_date"},
    "Purchase Order": {"label": "采购订单", "partner_field": "supplier_name", "partner_label": "供应商", "date_field": "transaction_date", "due_field": "schedule_date"},
    "Delivery Note": {"label": "销售出库单", "partner_field": "customer_name", "partner_label": "客户", "date_field": "posting_date", "due_field": "posting_date"},
    "Purchase Receipt": {"label": "采购入库单", "partner_field": "supplier_name", "partner_label": "供应商", "date_field": "posting_date", "due_field": "posting_date"},
    "Sales Invoice": {"label": "销售发票", "partner_field": "customer_name", "partner_label": "客户", "date_field": "posting_date", "due_field": "due_date"},
    "Purchase Invoice": {"label": "采购发票", "partner_field": "supplier_name", "partner_label": "供应商", "date_field": "posting_date", "due_field": "due_date"},
    "Payment Entry": {"label": "收付款单", "partner_field": "party_name", "partner_label": "往来单位", "date_field": "posting_date", "due_field": "reference_date"},
    "Stock Entry": {"label": "库存移库单", "partner_field": "stock_entry_type", "partner_label": "业务类型", "date_field": "posting_date", "due_field": "posting_date"},
    "Stock Reconciliation": {"label": "库存盘点单", "partner_field": "purpose", "partner_label": "盘点目的", "date_field": "posting_date", "due_field": "posting_date"},
}

ERP_STATUS_ZH: dict[str, str] = {
    "Draft": "草稿",
    "Submitted": "已提交",
    "Cancelled": "已撤销",
    "To Deliver and Bill": "待发货并开票",
    "To Bill": "待开票",
    "To Deliver": "待发货",
    "To Receive and Bill": "待收货并开票",
    "To Receive": "待收货",
    "Completed": "已完成",
    "Closed": "已关闭",
    "Paid": "已付款",
    "Unpaid": "未付",
    "Partly Paid": "部分付款",
    "Overdue": "已逾期",
    "Return": "退货",
    "Return Issued": "已退货",
    "Open": "进行中",
    "Ordered": "已转订单",
    "Lost": "已流失",
    "Expired": "已过期",
}

# Role read-permission matrix per document domain
DOC_READ_ROLES = DOC_ROLES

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
    if not actor_roles(role).intersection(allowed or set()):
        raise ErpAdapterError(
            403,
            "FORBIDDEN",
            f"当前角色「{canonical}」无权预览{DOC_TYPE_LABELS.get(doc_type, doc_type)}文件。",
        )


def _check_file_scope(doc):
    permissions = (get_current_actor_context() or {}).get("_permissions")
    if not permissions:
        return
    scopes = permissions["scopes"]
    company = doc.get("companyId") or doc.get("company")
    warehouses = {row.get("warehouse") or row.get("warehouseId") for row in
                  (doc.get("items") or doc.get("lines") or [doc])}
    if ((scopes["companies"] is not None and company not in scopes["companies"])
            or (scopes["warehouses"] is not None and not warehouses.issubset(scopes["warehouses"]))
            or permissions["blockedFields"]):
        raise ErpAdapterError(403, "FORBIDDEN", "无法确认文件全部内容在授权范围内。")


def check_legacy_read(request, actor, store):
    """Use the same document guard for direct V1 links as the preview modal."""
    path, params = request.url.path, request.path_params
    record = None
    if path.startswith("/api/v1/quotations"):
        domain = "quotation"
        if "quotation_id" in params:
            record = store.get_quotation_record(params["quotation_id"])
    elif path.startswith("/api/v1/orders"):
        if "order_id" in params:
            record = store.get_order_record(params["order_id"])
        domain = (record or {}).get("orderType")
    elif path.startswith("/api/v1/screenshot-purchases"):
        domain = "screenshot_purchase"
        if "record_id" in params:
            record = store.get_screenshot_purchase(params["record_id"])
    elif path.startswith("/api/v1/shipments"):
        domain = "shipment"
    else:
        return
    require_tool(actor["_permissions"], "read_document")
    if domain:
        _assert_read_permission(domain, actor["operator"], actor["role"])
    _check_file_scope((record or {}).get("payload") or record or {})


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
        _check_file_scope(rec.get("payload") or {})
        pkg = store.get_approval_package(rec["erpQuotationId"]) or {}
        partner_name = rec.get("customerName", "")
        status_text = pkg.get("stage") or rec.get("status", "")
        _add("formal_pdf", "正式报价单 (PDF)", pkg.get("exportPdfPath"), f"{rec['erpQuotationId']}.pdf")
        _add("fixed_xlsx", "固定表格报价单 (Excel)", rec.get("exportXlsxPath"), f"{rec['erpQuotationId']}.xlsx")

    elif eff_type in ("sales_order", "purchase_order"):
        rec = store.get_order_record(doc_id)
        if not rec:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到订单：{doc_id}")
        _check_file_scope(rec.get("payload") or {})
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
        _check_file_scope(rec)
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
        _check_file_scope(sh)
        partner_name = sh.get("salesOrderId", "")
        status_text = f"第{sh.get('batchNo', 1)}批发货"
        _add("pack_pdf", "随箱分批装箱单 (PDF)", sh.get("packingListPdfPath"), f"装箱单-{sh['id']}.pdf")
        _add("pack_xlsx", "随箱分批装箱单 (Excel)", sh.get("packingListXlsxPath"), f"装箱单-{sh['id']}.xlsx")

    elif eff_type == "computer_use_artifact":
        task = store.get_computer_use_task(doc_id)
        if not task:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到受控沙盒任务：{doc_id}")
        if task["operator"] != operator and not actor_roles(role).intersection(ADMIN_ROLES):
            raise ErpAdapterError(403, "FORBIDDEN", "受控浏览器沙盒产物仅限任务发起人或管理员预览。")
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


def _parse_xlsx_bytes_preview(raw_bytes: bytes, filename: str = "sheet.xlsx") -> dict[str, Any]:
    if filename.lower().endswith(".csv"):
        text = raw_bytes.decode("utf-8-sig", errors="replace")
        rows = list(csv.reader(io.StringIO(text)))[:200]
        max_cols = max((len(r) for r in rows), default=0)
        return {
            "kind": "xlsx",
            "sheets": [{"name": "CSV 表格", "rows": rows, "maxCols": max_cols, "mergedRanges": []}],
        }

    wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True)
    sheets_out: list[dict[str, Any]] = []
    for name in wb.sheetnames[:10]:
        ws = wb[name]
        rows: list[list[str]] = []
        max_cols = 0
        for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
            if r_idx >= 200:
                break
            vals = ["" if v is None else str(v) for v in row]
            while vals and vals[-1] == "":
                vals.pop()
            if vals:
                max_cols = max(max_cols, len(vals))
            rows.append(vals)
        while rows and not rows[-1]:
            rows.pop()
        aligned = [r + [""] * (max_cols - len(r)) for r in rows]
        merged = [str(rng) for rng in ws.merged_cells.ranges]
        sheets_out.append({"name": name, "rows": aligned, "maxCols": max_cols, "mergedRanges": merged})
    return {"kind": "xlsx", "sheets": sheets_out}


def _parse_xlsx_preview(path: Path) -> dict[str, Any]:
    return _parse_xlsx_bytes_preview(path.read_bytes(), path.name)


def _parse_docx_bytes_preview(raw_bytes: bytes) -> dict[str, Any]:
    """Offline, zero-XSS structured Word (.docx) preview extracting headings, paragraphs, and tables."""
    blocks: list[dict[str, Any]] = []
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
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


def _parse_docx_preview(path: Path) -> dict[str, Any]:
    return _parse_docx_bytes_preview(path.read_bytes())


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


# ---------------------------------------------------------------------------
# Live ERPNext Document Multi-Format Offline Preview (V2-REQ-02 Top-Right View)
# ---------------------------------------------------------------------------


def _has_valid_sid_cookie(cookie_header: str | None) -> bool:
    if not cookie_header:
        return False
    for part in cookie_header.split(";"):
        k, _, v = part.strip().partition("=")
        if k.strip() == "sid" and v.strip() and v.strip().lower() != "guest":
            return True
    return False


def _validate_erp_doctype_and_name(doctype: str, docname: str) -> dict[str, str]:
    dt = (doctype or "").strip()
    dn = (docname or "").strip()
    meta = ALLOWED_ERP_DOCTYPES.get(dt)
    if not meta:
        raise ErpAdapterError(400, "INVALID_DOCTYPE", f"暂不支持预览该单据类型：{dt}")
    if not dn or ".." in dn or "/" in dn or "\\" in dn or "\r" in dn or "\n" in dn:
        raise ErpAdapterError(400, "INVALID_DOCNAME", "单据号格式不合法。")
    return meta


def _strip_html(raw: Any) -> str:
    text = str(raw or "")
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return " / ".join(lines)


def _fmt_money(value: Any, currency: str = "CNY") -> str:
    try:
        dec = Decimal(str(value if value not in (None, "") else "0")).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return str(value or "0.00")
    formatted = f"{dec:,.2f}"
    cur = (currency or "CNY").strip().upper()
    if cur == "USD":
        return f"${formatted}"
    if cur in ("EUR",):
        return f"€{formatted}"
    if cur in ("GBP",):
        return f"£{formatted}"
    # User rule: Chinese orders show plain numeric amount without "人民币" prefix
    return formatted


def _fmt_num(value: Any) -> str:
    try:
        dec = Decimal(str(value if value not in (None, "") else "0"))
        norm = dec.normalize()
        txt = format(norm, "f")
        return txt[:-2] if txt.endswith(".0") else txt
    except (InvalidOperation, ValueError):
        return str(value or "0")


def fetch_live_erp_doc(
    *,
    erpnext_base_url: str,
    doctype: str,
    docname: str,
    cookie_header: str | None,
    http_client: Any = None,
) -> dict[str, Any]:
    """Fetch a live ERPNext document forwarding the caller's real Frappe sid Cookie for RBAC."""
    _validate_erp_doctype_and_name(doctype, docname)
    if not _has_valid_sid_cookie(cookie_header):
        raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录 ERP 系统后再预览单据。")

    actor = get_current_actor_context()
    if actor:
        domain = {
            "Quotation": "quotation", "Sales Order": "sales_order", "Purchase Order": "purchase_order",
            "Delivery Note": "shipment", "Sales Invoice": "quotation", "Purchase Receipt": "purchase_order",
            "Purchase Invoice": "purchase_order",
        }.get(doctype)
        if domain:
            _assert_read_permission(domain, actor["operator"], actor["role"])

    url = f"{erpnext_base_url.rstrip('/')}/api/resource/{quote(doctype, safe='')}/{quote(docname, safe='')}"
    headers = {"Accept": "application/json", "Cookie": str(cookie_header)}
    try:
        if http_client is not None:
            resp = http_client.get(url, headers=headers, timeout=8.0)
        else:
            with httpx.Client(timeout=8.0) as client:
                resp = client.get(url, headers=headers)
    except Exception:
        raise ErpAdapterError(502, "ERP_UNREACHABLE", "连接 ERPNext 读取单据失败。") from None

    if resp.status_code == 401:
        raise ErpAdapterError(401, "UNAUTHORIZED", "ERP 登录会话已失效，请重新登录。")
    if resp.status_code == 403:
        raise ErpAdapterError(403, "FORBIDDEN", f"当前登录账号无权查看单据 {docname}。")
    if resp.status_code == 404:
        raise ErpAdapterError(404, "NOT_FOUND", f"未找到单据 {doctype} / {docname}。")
    if resp.status_code >= 400:
        raise ErpAdapterError(502, "ERP_UPSTREAM_ERROR", f"读取单据失败（HTTP {resp.status_code}）。")

    body = resp.json()
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, dict):
        raise ErpAdapterError(502, "ERP_INVALID_PAYLOAD", "ERP 返回单据数据格式异常。")
    _check_file_scope(data)
    return data


def fetch_live_erp_attachments(
    *,
    erpnext_base_url: str,
    doctype: str,
    docname: str,
    cookie_header: str | None,
    http_client: Any = None,
) -> list[dict[str, Any]]:
    """List authorized ERPNext File attachments bound to a live document."""
    _validate_erp_doctype_and_name(doctype, docname)
    if not _has_valid_sid_cookie(cookie_header):
        return []

    fields = json.dumps(["name", "file_name", "file_url", "file_size", "is_private"])
    filters = json.dumps([["attached_to_doctype", "=", doctype], ["attached_to_name", "=", docname]])
    url = (
        f"{erpnext_base_url.rstrip('/')}/api/resource/File"
        f"?fields={quote(fields, safe='')}&filters={quote(filters, safe='')}&limit_page_length=50"
    )
    headers = {"Accept": "application/json", "Cookie": str(cookie_header)}
    try:
        if http_client is not None:
            resp = http_client.get(url, headers=headers, timeout=6.0)
        else:
            with httpx.Client(timeout=6.0) as client:
                resp = client.get(url, headers=headers)
        if resp.status_code != 200:
            return []
        rows = (resp.json() or {}).get("data") or []
    except Exception:
        return []

    out: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        furl = str(row.get("file_url") or "").strip()
        if not _is_safe_erp_file_url(furl):
            continue
        fname = str(row.get("file_name") or Path(furl).name or "attachment")
        kind = _detect_preview_kind(Path(fname))
        mime, _ = mimetypes.guess_type(fname)
        out.append(
            {
                "name": str(row.get("name") or ""),
                "fileName": fname,
                "fileUrl": furl,
                "kind": kind,
                "mimeType": mime or "application/octet-stream",
                "sizeBytes": int(row.get("file_size") or 0),
                "isPrivate": bool(row.get("is_private")),
            }
        )
    return out


def _is_safe_erp_file_url(file_url: str) -> bool:
    furl = (file_url or "").strip()
    if not (furl.startswith("/files/") or furl.startswith("/private/files/")):
        return False
    if ".." in furl or "\\" in furl or "://" in furl or "\r" in furl or "\n" in furl:
        return False
    return True


def _extract_erp_doc_summary(doctype: str, doc: dict[str, Any]) -> dict[str, Any]:
    meta = ALLOWED_ERP_DOCTYPES.get(doctype, {"label": doctype, "partner_field": "party_name", "partner_label": "往来方", "date_field": "posting_date", "due_field": "due_date"})
    docname = str(doc.get("name") or "")
    docstatus = int(doc.get("docstatus") or 0)
    raw_status = str(doc.get("workflow_state") or doc.get("status") or ("Cancelled" if docstatus == 2 else "Submitted" if docstatus == 1 else "Draft"))
    status_zh = "已撤销" if docstatus == 2 else ERP_STATUS_ZH.get(raw_status, raw_status)
    partner = str(
        doc.get(meta["partner_field"])
        or doc.get("customer_name")
        or doc.get("supplier_name")
        or doc.get("party_name")
        or doc.get("customer")
        or doc.get("supplier")
        or "-"
    )
    doc_date = str(doc.get(meta["date_field"]) or doc.get("transaction_date") or doc.get("posting_date") or "-")
    due_date = str(doc.get(meta.get("due_field", "")) or doc.get("delivery_date") or doc.get("schedule_date") or doc.get("due_date") or doc.get("valid_till") or "")
    currency = str(doc.get("currency") or "CNY").strip() or "CNY"
    company = str(doc.get("company") or "")
    address_display = _strip_html(doc.get("address_display") or doc.get("shipping_address") or doc.get("supplier_address") or doc.get("customer_address") or "")
    contact_parts = [
        str(doc.get("contact_display") or "").strip(),
        str(doc.get("contact_mobile") or "").strip(),
        str(doc.get("contact_phone") or "").strip(),
    ]
    contact_display = " / ".join(p for p in contact_parts if p)

    raw_items = doc.get("items") or []
    items: list[dict[str, Any]] = []
    if isinstance(raw_items, list) and raw_items:
        for idx, row in enumerate(raw_items, start=1):
            if not isinstance(row, dict):
                continue
            item_code = str(row.get("item_code") or "")
            item_name = str(row.get("item_name") or row.get("description") or item_code)
            desc = _strip_html(row.get("description") or "")
            spec = desc if desc and desc != item_name else ""
            qty = row.get("qty") if row.get("qty") is not None else row.get("quantity")
            uom = str(row.get("uom") or row.get("stock_uom") or "")
            rate = row.get("rate") if row.get("rate") is not None else row.get("valuation_rate")
            amount = row.get("amount") if row.get("amount") is not None else (Decimal(str(qty or 0)) * Decimal(str(rate or 0)))
            items.append(
                {
                    "idx": idx,
                    "code": item_code,
                    "name": item_name,
                    "spec": spec[:120],
                    "uom": uom,
                    "qty": _fmt_num(qty),
                    "rate": _fmt_money(rate, currency),
                    "amount": _fmt_money(amount, currency),
                }
            )
    elif doctype == "Payment Entry":
        for idx, ref in enumerate(doc.get("references") or [], start=1):
            if not isinstance(ref, dict):
                continue
            items.append(
                {
                    "idx": idx,
                    "code": str(ref.get("reference_doctype") or ""),
                    "name": str(ref.get("reference_name") or ""),
                    "spec": f"应结：{_fmt_money(ref.get('total_amount'), currency)}",
                    "uom": "-",
                    "qty": "1",
                    "rate": _fmt_money(ref.get("outstanding_amount"), currency),
                    "amount": _fmt_money(ref.get("allocated_amount"), currency),
                }
            )

    grand_total = doc.get("grand_total")
    if grand_total is None:
        grand_total = doc.get("paid_amount") if doctype == "Payment Entry" else doc.get("total")
    if grand_total is None:
        grand_total = doc.get("total_amount") or 0

    return {
        "doctype": doctype,
        "docTypeLabel": meta["label"],
        "docId": docname,
        "title": f"{meta['label']} {docname}",
        "company": company,
        "partnerLabel": meta["partner_label"],
        "partnerName": partner,
        "docDate": doc_date,
        "dueDate": due_date,
        "currency": currency,
        "docstatus": docstatus,
        "statusText": status_zh,
        "addressDisplay": address_display or "-",
        "contactDisplay": contact_display or "-",
        "grandTotalText": _fmt_money(grand_total, currency),
        "owner": str(doc.get("owner") or "-"),
        "modifiedBy": str(doc.get("modified_by") or "-"),
        "remarks": _strip_html(doc.get("remarks") or doc.get("terms") or ""),
        "items": items,
    }


def render_erp_doc_pdf_bytes(doctype: str, doc: dict[str, Any]) -> bytes:
    """Render any ERPNext business document (Draft / Submitted / Cancelled) into an offline CJK PDF."""
    font_name = _ensure_pdf_cjk_font()
    summary = _extract_erp_doc_summary(doctype, doc)
    buf = io.BytesIO()
    pdf_doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=summary["title"],
    )

    title_style = ParagraphStyle("ErpTitleCN", fontName=font_name, fontSize=15, leading=20, alignment=1, textColor=colors.HexColor("#0F172A"))
    sub_style = ParagraphStyle("ErpSubCN", fontName=font_name, fontSize=9, leading=13, alignment=1, textColor=colors.HexColor("#475569"))
    cancel_style = ParagraphStyle("ErpCancelCN", fontName=font_name, fontSize=9.5, leading=13, alignment=1, textColor=colors.HexColor("#B91C1C"))
    cell_style = ParagraphStyle("ErpCellCN", fontName=font_name, fontSize=8.5, leading=11.5, textColor=colors.HexColor("#0F172A"))
    cell_right = ParagraphStyle("ErpCellRightCN", parent=cell_style, alignment=2)
    cell_center = ParagraphStyle("ErpCellCenterCN", parent=cell_style, alignment=1)
    th_style = ParagraphStyle("ErpThCN", fontName=font_name, fontSize=8.5, leading=11, alignment=1, textColor=colors.white)

    header_title = f"{summary['company']} — {summary['docTypeLabel']}" if summary["company"] else summary["docTypeLabel"]
    story: list[Any] = [
        Paragraph(xml_escape(header_title), title_style),
        Spacer(1, 3),
        Paragraph(
            xml_escape(f"单据号：{summary['docId']} ｜ 状态：{summary['statusText']} ｜ 币种：{summary['currency']}"),
            sub_style,
        ),
    ]
    if summary["docstatus"] == 2:
        story.append(Spacer(1, 3))
        story.append(Paragraph(xml_escape("【已撤销单据 · 仅供归档与核查】"), cancel_style))
    story.append(Spacer(1, 8))

    meta_rows = [
        [
            Paragraph(f"<b>{xml_escape(summary['partnerLabel'])}</b>", cell_style),
            Paragraph(xml_escape(summary["partnerName"]), cell_style),
            Paragraph("<b>单据日期</b>", cell_style),
            Paragraph(xml_escape(summary["docDate"]), cell_style),
        ],
        [
            Paragraph("<b>到期/交期</b>", cell_style),
            Paragraph(xml_escape(summary["dueDate"] or "-"), cell_style),
            Paragraph("<b>单据总额</b>", cell_style),
            Paragraph(xml_escape(summary["grandTotalText"]), cell_style),
        ],
        [
            Paragraph("<b>地址信息</b>", cell_style),
            Paragraph(xml_escape(summary["addressDisplay"]), cell_style),
            Paragraph("<b>联系方式</b>", cell_style),
            Paragraph(xml_escape(summary["contactDisplay"]), cell_style),
        ],
    ]
    meta_table = Table(meta_rows, colWidths=[24 * mm, 67 * mm, 24 * mm, 67 * mm])
    meta_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F1F5F9")),
                ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#F1F5F9")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.extend([meta_table, Spacer(1, 9)])

    item_rows: list[list[Any]] = [
        [
            Paragraph("序号", th_style),
            Paragraph("编码", th_style),
            Paragraph("品名 / 说明", th_style),
            Paragraph("单位", th_style),
            Paragraph("数量", th_style),
            Paragraph("单价", th_style),
            Paragraph("金额", th_style),
        ]
    ]
    if summary["items"]:
        for it in summary["items"]:
            desc_html = xml_escape(it["name"])
            if it["spec"]:
                desc_html += f"<br/><font color='#64748B' size='7.5'>{xml_escape(it['spec'])}</font>"
            item_rows.append(
                [
                    Paragraph(str(it["idx"]), cell_center),
                    Paragraph(xml_escape(it["code"]), cell_style),
                    Paragraph(desc_html, cell_style),
                    Paragraph(xml_escape(it["uom"] or "-"), cell_center),
                    Paragraph(xml_escape(it["qty"]), cell_right),
                    Paragraph(xml_escape(it["rate"]), cell_right),
                    Paragraph(xml_escape(it["amount"]), cell_right),
                ]
            )
    else:
        item_rows.append(
            [
                Paragraph("-", cell_center),
                Paragraph("-", cell_center),
                Paragraph("本单无商品明细行", cell_style),
                Paragraph("-", cell_center),
                Paragraph("-", cell_center),
                Paragraph("-", cell_center),
                Paragraph(xml_escape(summary["grandTotalText"]), cell_right),
            ]
        )

    item_rows.append(
        [
            Paragraph("", cell_style),
            Paragraph("", cell_style),
            Paragraph(xml_escape(f"单据合计（{summary['currency']}）"), cell_right),
            Paragraph("", cell_style),
            Paragraph("", cell_style),
            Paragraph("", cell_style),
            Paragraph(xml_escape(summary["grandTotalText"]), cell_right),
        ]
    )

    items_table = Table(
        item_rows,
        colWidths=[11 * mm, 29 * mm, 66 * mm, 16 * mm, 16 * mm, 21 * mm, 23 * mm],
        repeatRows=1,
    )
    last_row = len(item_rows) - 1
    items_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A5F")),
                ("BACKGROUND", (0, last_row), (-1, last_row), colors.HexColor("#EFF6FF")),
                ("SPAN", (0, last_row), (5, last_row)),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.extend([items_table, Spacer(1, 10)])

    if summary["remarks"]:
        story.append(Paragraph(xml_escape(f"备注说明：{summary['remarks'][:400]}"), cell_style))
        story.append(Spacer(1, 6))
    story.append(
        Paragraph(
            xml_escape(f"创建人：{summary['owner']}    ｜    最近操作人：{summary['modifiedBy']}    ｜    离线预览生成"),
            cell_style,
        )
    )

    pdf_doc.build(story)
    return buf.getvalue()


def render_erp_doc_xlsx_bytes(doctype: str, doc: dict[str, Any]) -> bytes:
    """Render any ERPNext business document into a styled offline Excel (.xlsx) workbook."""
    summary = _extract_erp_doc_summary(doctype, doc)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "单据明细"

    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    title_fill = PatternFill("solid", fgColor="1E3A5F")
    label_fill = PatternFill("solid", fgColor="F1F5F9")
    total_fill = PatternFill("solid", fgColor="EFF6FF")

    ws.merge_cells("A1:G1")
    ws["A1"] = f"{summary['company']} - {summary['docTypeLabel']} ({summary['docId']})" if summary["company"] else f"{summary['docTypeLabel']} ({summary['docId']})"
    ws["A1"].font = Font(bold=True, size=13, color="FFFFFF")
    ws["A1"].fill = title_fill
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    meta_pairs = [
        ("单据号", summary["docId"], "单据状态", summary["statusText"]),
        (summary["partnerLabel"], summary["partnerName"], "单据日期", summary["docDate"]),
        ("到期/交期", summary["dueDate"] or "-", "币种", summary["currency"]),
        ("地址信息", summary["addressDisplay"], "联系方式", summary["contactDisplay"]),
    ]
    for r_offset, (k1, v1, k2, v2) in enumerate(meta_pairs, start=2):
        ws.cell(r_offset, 1, k1).fill = label_fill
        ws.cell(r_offset, 1).font = Font(bold=True)
        ws.merge_cells(start_row=r_offset, start_column=2, end_row=r_offset, end_column=4)
        ws.cell(r_offset, 2, v1)
        ws.cell(r_offset, 5, k2).fill = label_fill
        ws.cell(r_offset, 5).font = Font(bold=True)
        ws.merge_cells(start_row=r_offset, start_column=6, end_row=r_offset, end_column=7)
        ws.cell(r_offset, 6, v2)
        for c in range(1, 8):
            ws.cell(r_offset, c).border = border
            ws.cell(r_offset, c).alignment = Alignment(vertical="center")

    header_row = 7
    headers = ["序号", "编码", "品名 / 说明", "单位", "数量", "单价", "金额"]
    for idx, text in enumerate(headers, start=1):
        cell = ws.cell(header_row, idx, text)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = title_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border

    cur_row = header_row + 1
    if summary["items"]:
        for it in summary["items"]:
            desc = f"{it['name']} ({it['spec']})" if it["spec"] else it["name"]
            vals = [it["idx"], it["code"], desc, it["uom"] or "-", it["qty"], it["rate"], it["amount"]]
            for c_idx, val in enumerate(vals, start=1):
                cell = ws.cell(cur_row, c_idx, val)
                cell.border = border
                cell.alignment = Alignment(
                    horizontal="right" if c_idx >= 5 else ("center" if c_idx in (1, 4) else "left"),
                    vertical="center",
                )
            cur_row += 1
    else:
        ws.cell(cur_row, 1, "-")
        ws.cell(cur_row, 3, "本单无商品明细行")
        ws.cell(cur_row, 7, summary["grandTotalText"])
        for c in range(1, 8):
            ws.cell(cur_row, c).border = border
        cur_row += 1

    ws.merge_cells(start_row=cur_row, start_column=1, end_row=cur_row, end_column=6)
    ws.cell(cur_row, 1, f"单据合计（{summary['currency']}）").alignment = Alignment(horizontal="right", vertical="center")
    ws.cell(cur_row, 1).font = Font(bold=True)
    ws.cell(cur_row, 7, summary["grandTotalText"]).alignment = Alignment(horizontal="right", vertical="center")
    ws.cell(cur_row, 7).font = Font(bold=True)
    for c in range(1, 8):
        ws.cell(cur_row, c).fill = total_fill
        ws.cell(cur_row, c).border = border

    col_widths = [8, 22, 42, 10, 12, 16, 18]
    for i, w in enumerate(col_widths, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _docx_paragraph_xml(text: str, style: str = "") -> str:
    ppr = f'<w:pPr><w:pStyle w:val="{xml_escape(style)}"/></w:pPr>' if style else ""
    return f"<w:p>{ppr}<w:r><w:t xml:space=\"preserve\">{xml_escape(text)}</w:t></w:r></w:p>"


def _docx_table_xml(rows: list[list[str]]) -> str:
    tr_xml: list[str] = []
    for row in rows:
        tc_xml = "".join(
            f"<w:tc><w:p><w:r><w:t xml:space=\"preserve\">{xml_escape(str(cell))}</w:t></w:r></w:p></w:tc>"
            for cell in row
        )
        tr_xml.append(f"<w:tr>{tc_xml}</w:tr>")
    tbl_pr = (
        "<w:tblPr><w:tblBorders>"
        '<w:top w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        '<w:left w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        '<w:right w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        "</w:tblBorders></w:tblPr>"
    )
    return f"<w:tbl>{tbl_pr}{''.join(tr_xml)}</w:tbl>"


def render_erp_doc_docx_bytes(doctype: str, doc: dict[str, Any]) -> bytes:
    """Render any ERPNext business document into a valid standalone OOXML Word (.docx) file."""
    summary = _extract_erp_doc_summary(doctype, doc)
    title_line = f"{summary['company']} — {summary['docTypeLabel']}" if summary["company"] else summary["docTypeLabel"]
    body_parts: list[str] = [
        _docx_paragraph_xml(title_line, "Title"),
        _docx_paragraph_xml(
            f"单据号：{summary['docId']} ｜ 状态：{summary['statusText']} ｜ 币种：{summary['currency']}"
        ),
    ]
    if summary["docstatus"] == 2:
        body_parts.append(_docx_paragraph_xml("【已撤销单据 · 仅供归档与核查】", "Heading2"))

    body_parts.append(_docx_paragraph_xml("一、单据基础信息", "Heading2"))
    body_parts.append(
        _docx_table_xml(
            [
                [summary["partnerLabel"], summary["partnerName"], "单据日期", summary["docDate"]],
                ["到期/交期", summary["dueDate"] or "-", "单据总额", summary["grandTotalText"]],
                ["地址信息", summary["addressDisplay"], "联系方式", summary["contactDisplay"]],
            ]
        )
    )

    body_parts.append(_docx_paragraph_xml("二、单据明细表", "Heading2"))
    detail_rows: list[list[str]] = [["序号", "编码", "品名 / 说明", "单位", "数量", "单价", "金额"]]
    if summary["items"]:
        for it in summary["items"]:
            desc = f"{it['name']} ({it['spec']})" if it["spec"] else it["name"]
            detail_rows.append([str(it["idx"]), it["code"], desc, it["uom"] or "-", it["qty"], it["rate"], it["amount"]])
    else:
        detail_rows.append(["-", "-", "本单无商品明细行", "-", "-", "-", summary["grandTotalText"]])
    detail_rows.append(["", "", f"单据合计（{summary['currency']}）", "", "", "", summary["grandTotalText"]])
    body_parts.append(_docx_table_xml(detail_rows))

    if summary["remarks"]:
        body_parts.append(_docx_paragraph_xml("三、备注与条款", "Heading2"))
        body_parts.append(_docx_paragraph_xml(summary["remarks"][:600]))

    body_parts.append(
        _docx_paragraph_xml(f"创建人：{summary['owner']} ｜ 最近操作人：{summary['modifiedBy']}")
    )

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(body_parts)}<w:sectPr/></w:body></w:document>"
    )
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml.encode("utf-8"))
        zf.writestr("_rels/.rels", rels_xml.encode("utf-8"))
        zf.writestr("word/document.xml", document_xml.encode("utf-8"))
    return buf.getvalue()


def collect_live_erp_document_bundle(
    *,
    erpnext_base_url: str,
    doctype: str,
    docname: str,
    cookie_header: str | None,
    operator: str,
    role: str,
    store: AgentStore,
    data_dir: Path,
    http_client: Any = None,
) -> dict[str, Any]:
    """Build a unified offline preview bundle for any live ERPNext business document."""
    doc = fetch_live_erp_doc(
        erpnext_base_url=erpnext_base_url,
        doctype=doctype,
        docname=docname,
        cookie_header=cookie_header,
        http_client=http_client,
    )
    summary = _extract_erp_doc_summary(doctype, doc)
    dt_q = quote(doctype, safe="")
    dn_q = quote(docname, safe="")

    files: list[dict[str, Any]] = [
        {
            "fileKey": "erp_pdf",
            "label": "正式单据 (PDF)",
            "filename": f"{docname}.pdf",
            "kind": "pdf",
            "mimeType": "application/pdf",
            "source": "erp_generated",
            "streamUrl": f"/agent-api/api/v2/documents/erp-doc/{dt_q}/{dn_q}/stream/pdf",
            "downloadUrl": f"/agent-api/api/v2/documents/erp-doc/{dt_q}/{dn_q}/stream/pdf?download=1",
            "previewDataUrl": "",
        },
        {
            "fileKey": "erp_xlsx",
            "label": "单据明细表 (Excel)",
            "filename": f"{docname}.xlsx",
            "kind": "xlsx",
            "mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "source": "erp_generated",
            "streamUrl": f"/agent-api/api/v2/documents/erp-doc/{dt_q}/{dn_q}/stream/xlsx",
            "downloadUrl": f"/agent-api/api/v2/documents/erp-doc/{dt_q}/{dn_q}/stream/xlsx?download=1",
            "previewDataUrl": f"/agent-api/api/v2/documents/erp-doc/{dt_q}/{dn_q}/preview/xlsx",
        },
        {
            "fileKey": "erp_docx",
            "label": "单据文档 (Word)",
            "filename": f"{docname}.docx",
            "kind": "docx",
            "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "source": "erp_generated",
            "streamUrl": f"/agent-api/api/v2/documents/erp-doc/{dt_q}/{dn_q}/stream/docx",
            "downloadUrl": f"/agent-api/api/v2/documents/erp-doc/{dt_q}/{dn_q}/stream/docx?download=1",
            "previewDataUrl": f"/agent-api/api/v2/documents/erp-doc/{dt_q}/{dn_q}/preview/docx",
        },
    ]

    # Attach real ERPNext File attachments bound to this document
    attachments = fetch_live_erp_attachments(
        erpnext_base_url=erpnext_base_url,
        doctype=doctype,
        docname=docname,
        cookie_header=cookie_header,
        http_client=http_client,
    )
    for idx, att in enumerate(attachments, start=1):
        ext_badge = Path(att["fileName"]).suffix.lstrip(".").upper() or "文件"
        files.append(
            {
                "fileKey": f"erp_att_{idx}",
                "label": f"附件：{att['fileName']} ({ext_badge})",
                "filename": att["fileName"],
                "kind": att["kind"],
                "mimeType": att["mimeType"],
                "sizeBytes": att["sizeBytes"],
                "source": "erp_attachment",
                "streamUrl": att["fileUrl"],
                "downloadUrl": att["fileUrl"],
                "previewDataUrl": (
                    f"/agent-api/api/v2/documents/erp-attachment/preview?fileUrl={quote(att['fileUrl'], safe='')}"
                    if att["kind"] in ("xlsx", "docx", "text")
                    else ""
                ),
            }
        )

    # Also merge any agent_service linked source files / packing lists / screenshots if present
    try:
        agent_bundle = collect_document_files(
            doc_type="",
            doc_id=docname,
            operator=operator,
            role=role,
            store=store,
            data_dir=data_dir,
        )
        for af in agent_bundle.get("files") or []:
            if af["fileKey"] in ("formal_pdf", "fixed_xlsx"):
                continue
            files.append(
                {
                    **af,
                    "source": "agent_attachment",
                    "streamUrl": f"/agent-api{af['streamUrl']}",
                    "downloadUrl": f"/agent-api{af['downloadUrl']}",
                    "previewDataUrl": f"/agent-api{af['previewDataUrl']}",
                }
            )
    except Exception:
        pass

    store.record_audit(
        operator=operator,
        role=role,
        action="preview_erp_document",
        target_type=doctype,
        target_id=docname,
        status="OK",
        detail={"fileCount": len(files), "attachmentCount": len(attachments)},
    )

    return {
        "doctype": doctype,
        "docTypeLabel": summary["docTypeLabel"],
        "docId": docname,
        "title": summary["title"],
        "partnerName": summary["partnerName"],
        "status": summary["statusText"],
        "docstatus": summary["docstatus"],
        "currency": summary["currency"],
        "grandTotalText": summary["grandTotalText"],
        "files": files,
    }


def fetch_and_preview_erp_attachment(
    *,
    erpnext_base_url: str,
    file_url: str,
    cookie_header: str | None,
    http_client: Any = None,
) -> dict[str, Any]:
    """Safely fetch an authorized ERPNext File attachment and parse it 100% locally offline."""
    furl = (file_url or "").strip()
    if not _is_safe_erp_file_url(furl):
        raise ErpAdapterError(403, "FORBIDDEN_FILE_URL", "仅允许预览本站 /files/ 或 /private/files/ 路径下的单据附件。")
    if not _has_valid_sid_cookie(cookie_header):
        raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录后再预览单据附件。")

    _check_file_scope({})
    url = f"{erpnext_base_url.rstrip('/')}{furl}"
    headers = {"Cookie": str(cookie_header)}
    try:
        if http_client is not None:
            resp = http_client.get(url, headers=headers, timeout=10.0)
        else:
            with httpx.Client(timeout=10.0, follow_redirects=False) as client:
                resp = client.get(url, headers=headers)
    except Exception:
        raise ErpAdapterError(502, "ATTACHMENT_FETCH_FAILED", "读取附件失败。") from None

    if resp.status_code == 401:
        raise ErpAdapterError(401, "UNAUTHORIZED", "登录会话已失效，请重新登录。")
    if resp.status_code == 403:
        raise ErpAdapterError(403, "FORBIDDEN", "当前账号无权预览该附件。")
    if resp.status_code == 404:
        raise ErpAdapterError(404, "NOT_FOUND", "附件文件不存在。")
    if resp.status_code >= 400:
        raise ErpAdapterError(502, "ATTACHMENT_UPSTREAM_ERROR", f"读取附件失败（HTTP {resp.status_code}）。")

    raw_bytes = resp.content
    if len(raw_bytes) > 20 * 1024 * 1024:
        raise ErpAdapterError(413, "FILE_TOO_LARGE", "附件超过 20MB 离线解析上限，请直接下载查看。")

    filename = Path(furl).name or "attachment"
    kind = _detect_preview_kind(Path(filename))
    mime, _ = mimetypes.guess_type(filename)
    meta = {
        "filename": filename,
        "kind": kind,
        "mimeType": mime or "application/octet-stream",
        "sizeBytes": len(raw_bytes),
        "streamUrl": furl,
        "downloadUrl": furl,
    }
    if kind == "xlsx":
        return {**meta, **_parse_xlsx_bytes_preview(raw_bytes, filename)}
    if kind == "docx":
        return {**meta, **_parse_docx_bytes_preview(raw_bytes)}
    if kind in ("pdf", "image"):
        return meta
    return {**meta, "kind": "text", "content": raw_bytes.decode("utf-8-sig", errors="replace")[:50000]}
