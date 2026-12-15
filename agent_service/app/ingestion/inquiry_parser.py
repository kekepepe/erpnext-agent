"""Deterministic customer inquiry file parser (.xlsx, .csv, .txt)."""

from __future__ import annotations

import csv
import io
import re
from decimal import Decimal, InvalidOperation
from typing import Any

import openpyxl

HEADER_MAP = {
    "rawText": ("品名", "商品", "物料", "名称", "描述", "item", "product", "description", "part", "name"),
    "spec": ("规格", "型号", "尺寸", "spec", "specification", "model", "size"),
    "quantity": ("数量", "采购量", "询价量", "qty", "quantity", "count"),
    "uom": ("单位", "计量单位", "uom", "unit"),
    "targetPrice": ("目标价", "期望价", "参考单价", "target", "target_price"),
    "remark": ("备注", "说明", "要求", "remark", "note", "notes"),
}


def _clean_qty(raw: Any) -> str:
    text = str(raw or "").strip().replace(",", "")
    m = re.search(r"\d+(?:\.\d+)?", text)
    if not m:
        return "1"
    try:
        dec = Decimal(m.group(0))
        if dec > 0:
            norm = dec.normalize()
            return str(norm.quantize(Decimal("1"))) if norm == norm.to_integral() else format(norm, "f")
    except InvalidOperation:
        pass
    return "1"


def _detect_columns(headers: list[str]) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for idx, col in enumerate(headers):
        norm = (col or "").strip().lower()
        if not norm:
            continue
        for field, aliases in HEADER_MAP.items():
            if field in mapping:
                continue
            if any(alias in norm for alias in aliases):
                mapping[field] = idx
                break
    return mapping


def _rows_from_table(table: list[list[Any]]) -> list[dict[str, Any]]:
    non_empty = [row for row in table if any(str(c or "").strip() for c in row)]
    if not non_empty:
        return []

    # Find header row within first 5 rows
    header_idx = 0
    col_map: dict[str, int] = {}
    for idx, row in enumerate(non_empty[:5]):
        cand = _detect_columns([str(c or "") for c in row])
        if "rawText" in cand and ("quantity" in cand or len(cand) >= 2):
            header_idx = idx
            col_map = cand
            break

    items: list[dict[str, Any]] = []
    start_row = header_idx + 1 if col_map else 0
    for row in non_empty[start_row:]:
        cells = [str(c or "").strip() for c in row]
        if col_map:
            name = cells[col_map["rawText"]] if col_map["rawText"] < len(cells) else ""
            spec = cells[col_map["spec"]] if "spec" in col_map and col_map["spec"] < len(cells) else ""
            qty = _clean_qty(cells[col_map["quantity"]]) if "quantity" in col_map and col_map["quantity"] < len(cells) else "1"
            uom = cells[col_map["uom"]] if "uom" in col_map and col_map["uom"] < len(cells) else ""
            remark = cells[col_map["remark"]] if "remark" in col_map and col_map["remark"] < len(cells) else ""
        else:
            name = cells[0] if len(cells) > 0 else ""
            spec = ""
            qty = _clean_qty(cells[1]) if len(cells) > 1 else "1"
            uom = cells[2] if len(cells) > 2 else ""
            remark = cells[3] if len(cells) > 3 else ""

        combined = f"{name} {spec}".strip()
        if not combined or any(skip in combined.lower() for skip in ("合计", "总计", "total", "subtotal")):
            continue
        items.append(
            {
                "rawText": combined,
                "quantity": qty,
                "uom": uom,
                "remark": remark,
            }
        )
    return items


def parse_inquiry_file(filename: str, content: bytes) -> dict[str, Any]:
    """Parse uploaded .xlsx, .csv, or .txt customer inquiry into structured line items."""
    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "").lower()

    if ext in ("xlsx", "xlsm"):
        wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
        ws = wb.active
        table = [list(row) for row in ws.iter_rows(values_only=True)]
        items = _rows_from_table(table)
        return {"sourceType": "xlsx", "filename": filename, "items": items}

    if ext == "csv":
        decoded = content.decode("utf-8-sig", errors="replace")
        reader = csv.reader(io.StringIO(decoded))
        items = _rows_from_table(list(reader))
        return {"sourceType": "csv", "filename": filename, "items": items}

    # Plain text / pasted table fallback
    decoded = content.decode("utf-8-sig", errors="replace")
    lines = [ln.strip() for ln in decoded.splitlines() if ln.strip()]
    items = []
    for ln in lines:
        # Handle tab/comma/pipe separated lines first
        if "\t" in ln or "|" in ln:
            parts = [p.strip() for p in re.split(r"[\t|]+", ln) if p.strip()]
            if len(parts) >= 2 and re.search(r"\d", parts[1]):
                items.append(
                    {
                        "rawText": parts[0],
                        "quantity": _clean_qty(parts[1]),
                        "uom": parts[2] if len(parts) > 2 else "",
                        "remark": parts[3] if len(parts) > 3 else "",
                    }
                )
                continue
        qty_m = re.search(r"(?:x|×|\*|数量[:：]?)?\s*(\d+(?:\.\d+)?)\s*(件|个|把|支|盒|箱|套|包|pcs|boxes?|sets?|ctn)?\b", ln, flags=re.IGNORECASE)
        qty = _clean_qty(qty_m.group(1)) if qty_m else "10"
        uom = (qty_m.group(2) or "") if qty_m else ""
        items.append({"rawText": ln, "quantity": qty, "uom": uom, "remark": ""})

    return {"sourceType": ext or "txt", "filename": filename, "items": items}
