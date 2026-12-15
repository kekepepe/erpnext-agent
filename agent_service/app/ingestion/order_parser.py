"""Multi-format customer PO & supplier order parser (Profile-first + PDF/XLSX/CSV/TXT + English/Chinese)."""

from __future__ import annotations

import csv
import io
import re
import xml.etree.ElementTree as ET
import zipfile
from decimal import Decimal, InvalidOperation
from typing import Any

import openpyxl

try:
    import pdfplumber
except ImportError:  # pragma: no cover
    pdfplumber = None  # type: ignore[assignment]


PO_NO_RE = re.compile(
    r"(?:P\.?O\.?\s*(?:No\.?|Number|#)|Purchase\s+Order\s*(?:No\.?|#)|Order\s*No\.?|采购单号|客户单号|订单编号)\s*[:：#]?\s*([A-Za-z0-9][A-Za-z0-9\-_/]{2,40})",
    re.IGNORECASE,
)
DATE_RE = re.compile(r"\b(20\d{2}[-/.]\d{1,2}[-/.]\d{1,2})\b")

DYNAMIC_HEADER_ALIASES = {
    "rawText": (
        "part description",
        "item description",
        "product description",
        "description",
        "item name",
        "product name",
        "goods",
        "item",
        "part",
        "品名",
        "商品名称",
        "物料名称",
        "商品",
        "名称",
    ),
    "spec": ("spec", "specification", "size", "dimension", "model", "part no", "part#", "规格", "型号", "尺寸", "图号"),
    "quantity": ("order qty", "quantity", "qty", "pcs", "count", "数量", "订购量", "采购量"),
    "uom": ("uom", "unit", "pkg", "单位", "计量单位"),
    "rate": ("unit price", "price", "rate", "单价", "含税单价", "未税单价"),
    "englishReq": ("special note", "requirement", "packing", "mark", "shipping mark", "英文要求", "唛头", "包装要求"),
    "remark": ("remark", "note", "notes", "comment", "备注", "说明"),
}


def _clean_decimal_str(raw: Any, default: str = "") -> str:
    text = str(raw or "").strip().replace(",", "")
    text = re.sub(r"[¥$€£￥RMBUSDrbm\s]+", "", text, flags=re.IGNORECASE)
    m = re.search(r"\d+(?:\.\d+)?", text)
    if not m:
        return default
    try:
        dec = Decimal(m.group(0))
        if dec < 0:
            return default
        norm = dec.normalize()
        return str(norm.quantize(Decimal("1"))) if norm == norm.to_integral() else format(norm, "f")
    except InvalidOperation:
        return default


def _detect_language(text: str) -> str:
    zh = len(re.findall(r"[\u4e00-\u9fff]", text or ""))
    en = len(re.findall(r"[A-Za-z]", text or ""))
    if zh == 0 and en > 0:
        return "en"
    if en == 0 and zh > 0:
        return "zh"
    return "mixed" if (zh > 0 and en > 0) else "unknown"


def _extract_metadata(full_text: str) -> dict[str, str]:
    po_m = PO_NO_RE.search(full_text or "")
    ext_po = po_m.group(1).strip() if po_m else ""
    currency = "USD" if re.search(r"\bUSD\b|\$", full_text or "") else "CNY"
    dates = DATE_RE.findall(full_text or "")
    delivery = dates[-1].replace("/", "-").replace(".", "-") if len(dates) >= 2 else ""
    return {
        "externalPoNo": ext_po,
        "currency": currency,
        "deliveryDate": delivery,
        "detectedLanguage": _detect_language(full_text),
    }


def _match_profile_columns(headers: list[str], profile: dict[str, Any]) -> dict[str, int] | None:
    col_map = profile.get("columnMap") or {}
    if not col_map:
        return None
    norm_headers = [(h or "").strip().lower() for h in headers]
    resolved: dict[str, int] = {}
    for field, target_header in col_map.items():
        if not target_header:
            continue
        needle = str(target_header).strip().lower()
        for idx, h in enumerate(norm_headers):
            if h == needle or (needle and needle in h):
                resolved[field] = idx
                break
    if "rawText" in resolved and "quantity" in resolved:
        return resolved
    return None


def _detect_dynamic_columns(headers: list[str]) -> tuple[dict[str, int], dict[str, str]]:
    resolved: dict[str, int] = {}
    raw_names: dict[str, str] = {}
    for idx, raw_h in enumerate(headers):
        norm = (raw_h or "").strip().lower()
        if not norm:
            continue
        for field, aliases in DYNAMIC_HEADER_ALIASES.items():
            if field in resolved:
                continue
            if any(alias == norm or alias in norm for alias in aliases):
                resolved[field] = idx
                raw_names[field] = (raw_h or "").strip()
                break
    return resolved, raw_names


def _extract_rows_from_table(
    table: list[list[Any]],
    profiles: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], str, str, dict[str, Any] | None]:
    non_empty = [row for row in table if any(str(c or "").strip() for c in row)]
    if not non_empty:
        return [], "rule_fallback", "", None

    # 1. Try matching any saved Customer Order Profile first (Profile-First!)
    for prof in profiles:
        hint = max(0, int(prof.get("headerRowHint") or 0))
        search_order = [hint] + [i for i in range(min(10, len(non_empty))) if i != hint]
        for row_idx in search_order:
            if row_idx >= len(non_empty):
                continue
            headers = [str(c or "") for c in non_empty[row_idx]]
            matched = _match_profile_columns(headers, prof)
            if matched:
                items = _build_items_with_map(non_empty[row_idx + 1 :], matched)
                if items:
                    return items, "profile_exact", prof["id"], None

    # 2. Dynamic header recognition across first 10 rows
    best_row_idx = -1
    best_map: dict[str, int] = {}
    best_names: dict[str, str] = {}
    for idx, row in enumerate(non_empty[:10]):
        headers = [str(c or "") for c in row]
        cmap, rnames = _detect_dynamic_columns(headers)
        if "rawText" in cmap and "quantity" in cmap and len(cmap) > len(best_map):
            best_row_idx = idx
            best_map = cmap
            best_names = rnames

    if best_row_idx >= 0:
        items = _build_items_with_map(non_empty[best_row_idx + 1 :], best_map)
        suggested = {
            "headerRowHint": best_row_idx,
            "columnMap": best_names,
        }
        return items, "dynamic_table", "", suggested

    return [], "rule_fallback", "", None


def _build_items_with_map(rows: list[list[Any]], col_map: dict[str, int]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for row in rows:
        cells = [str(c or "").strip() for c in row]

        def _val(key: str) -> str:
            idx = col_map.get(key)
            return cells[idx] if (idx is not None and idx < len(cells)) else ""

        name = _val("rawText")
        spec = _val("spec")
        qty_raw = _val("quantity")
        uom = _val("uom")
        rate_raw = _val("rate")
        eng_req = _val("englishReq")
        remark = _val("remark")

        combined = f"{name} {spec}".strip()
        if not combined:
            continue
        low = combined.lower()
        if any(skip in low for skip in ("total", "subtotal", "grand total", "合计", "总计", "小计", "authorized signature")):
            continue
        qty = _clean_decimal_str(qty_raw, default="")
        if not qty or Decimal(qty) <= 0:
            continue
        rate = _clean_decimal_str(rate_raw, default="")
        items.append(
            {
                "rawText": combined,
                "quantity": qty,
                "uom": uom,
                "rate": rate if rate else None,
                "englishRequirement": eng_req,
                "remark": remark,
            }
        )
    return items


def _parse_freeform_text(text: str) -> list[dict[str, Any]]:
    """Parse pasted email PO body or PDF text lines without structured table borders."""
    items: list[dict[str, Any]] = []
    for raw_line in (text or "").splitlines():
        ln = raw_line.strip()
        if not ln or len(ln) < 4:
            continue
        low = ln.lower()
        if any(
            skip in low
            for skip in (
                "purchase order",
                "po no",
                "po#",
                "buyer:",
                "vendor:",
                "customer:",
                "ship to",
                "delivery date",
                "total",
                "subtotal",
                "regards",
                "please confirm",
                "dear ",
                "hi ",
                "合计",
                "总计",
            )
        ):
            continue

        # Pipe or tab delimited line
        if "|" in ln or "\t" in ln:
            parts = [p.strip() for p in re.split(r"[\t|]+", ln) if p.strip()]
            if len(parts) >= 2:
                # Skip header-like line
                if any(h in parts[0].lower() for h in ("item", "desc", "part", "品名", "序号")) and not re.search(r"\d", parts[1]):
                    continue
                # Handle leading line number column like "1 | Bolt M8x30 | 100 | pcs"
                offset = 1 if re.fullmatch(r"\d+\.?", parts[0]) and len(parts) >= 3 else 0
                desc = parts[offset]
                qty = _clean_decimal_str(parts[offset + 1] if offset + 1 < len(parts) else "", default="")
                if desc and qty:
                    uom = parts[offset + 2] if offset + 2 < len(parts) else ""
                    rate = _clean_decimal_str(parts[offset + 3] if offset + 3 < len(parts) else "", default="")
                    items.append(
                        {
                            "rawText": desc,
                            "quantity": qty,
                            "uom": uom if not re.fullmatch(r"[\d.$¥]+", uom) else "",
                            "rate": rate or None,
                            "englishRequirement": "",
                            "remark": "",
                        }
                    )
                    continue

        # Bulleted / numbered / dash-separated email PO line:
        # e.g. "1. 304 Hex Socket Bolt M8x30 - 200 pcs" (never hijack conversational "采购 500件 螺栓 和 1000件 螺母")
        if re.search(r"^(?:[\-\*]|\d+[\.\)])\s+", ln) or re.search(r"\s[-–—:]\s*\d+", ln):
            m = re.search(
                r"(?:^[\-\*\d\.\)\s]+)?(.+?)\s*(?:[-–—:,×x]\s*|\s+)(\d+(?:\.\d+)?)\s*(pcs|pc|pieces?|boxes?|box|ctn|cartons?|sets?|set|ea|件|个|盒|箱|把|支|套)\b(.*)$",
                ln,
                flags=re.IGNORECASE,
            )
            if m:
                desc = m.group(1).strip(" -:：,，")
                qty = _clean_decimal_str(m.group(2), default="1")
                uom = m.group(3).strip()
                tail = m.group(4).strip(" ()（）-:：,，")
                rate_m = re.search(r"(?:@|USD|CNY|RMB|¥|\$)\s*(\d+(?:\.\d+)?)", tail, flags=re.IGNORECASE)
                rate = rate_m.group(1) if rate_m else None
                if desc:
                    items.append(
                        {
                            "rawText": desc,
                            "quantity": qty,
                            "uom": uom,
                            "rate": rate,
                            "englishRequirement": tail if _detect_language(tail) == "en" else "",
                            "remark": tail if _detect_language(tail) != "en" else "",
                        }
                    )
    return items


def parse_customer_order_file(
    *,
    filename: str,
    content: bytes,
    profiles: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Parse multi-format customer PO (.xlsx, .csv, .pdf, .txt) using Profile-First + dynamic fallback."""
    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "").lower()
    prof_list = profiles or []
    full_text = ""
    table: list[list[Any]] = []

    if ext in ("xlsx", "xlsm"):
        wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
        ws = wb.active
        table = [list(row) for row in ws.iter_rows(values_only=True)]
        full_text = "\n".join(" ".join(str(c or "") for c in row) for row in table)
    elif ext == "csv":
        full_text = content.decode("utf-8-sig", errors="replace")
        table = list(csv.reader(io.StringIO(full_text)))
    elif ext == "pdf":
        if pdfplumber is None:
            raise RuntimeError("未安装 pdfplumber，无法解析 PDF 订单。")
        texts: list[str] = []
        tables: list[list[Any]] = []
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            for page in pdf.pages:
                t = page.extract_text() or ""
                if t:
                    texts.append(t)
                for tbl in page.extract_tables() or []:
                    tables.extend(tbl)
        full_text = "\n".join(texts)
        table = tables
    elif ext == "docx":
        texts = []
        tables = []
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        body = root.find("w:body", ns)
        if body is not None:
            for child in list(body):
                tag = child.tag.rsplit("}", 1)[-1]
                if tag == "p":
                    p_txt = "".join(t.text or "" for t in child.findall(".//w:t", ns)).strip()
                    if p_txt:
                        texts.append(p_txt)
                elif tag == "tbl":
                    for tr in child.findall("w:tr", ns):
                        row_cells = [
                            "".join(t.text or "" for t in tc.findall(".//w:t", ns)).strip()
                            for tc in tr.findall("w:tc", ns)
                        ]
                        if any(row_cells):
                            tables.append(row_cells)
                            texts.append(" | ".join(row_cells))
        full_text = "\n".join(texts)
        table = tables
    else:
        full_text = content.decode("utf-8-sig", errors="replace")

    meta = _extract_metadata(full_text)
    items: list[dict[str, Any]] = []
    parse_mode = "rule_fallback"
    matched_profile_id = ""
    suggested_profile: dict[str, Any] | None = None

    if table:
        items, parse_mode, matched_profile_id, suggested_profile = _extract_rows_from_table(table, prof_list)

    if not items and full_text.strip():
        items = _parse_freeform_text(full_text)
        parse_mode = "text_structured"

    return {
        "sourceType": ext or "txt",
        "filename": filename,
        "parseMode": parse_mode,
        "matchedProfileId": matched_profile_id,
        "suggestedProfile": suggested_profile,
        "rawTextPreview": full_text[:2000],
        "externalPoNo": meta["externalPoNo"],
        "currency": meta["currency"],
        "deliveryDate": meta["deliveryDate"],
        "detectedLanguage": meta["detectedLanguage"],
        "items": items,
    }
