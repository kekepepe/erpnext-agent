"""Deterministic fixed-template Quotation Excel renderer (zero LLM arithmetic)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side


def render_quotation_xlsx(quotation: dict[str, Any], output_path: Path) -> Path:
    """Render a clean, fixed-layout company quotation workbook (.xlsx)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "正式报价单"

    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    header_fill = PatternFill(start_color="1E3A5F", end_color="1E3A5F", fill_type="solid")
    sub_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    total_fill = PatternFill(start_color="EFF6FF", end_color="EFF6FF", fill_type="solid")

    title_font = Font(name="Microsoft YaHei", size=16, bold=True, color="0F172A")
    subtitle_font = Font(name="Microsoft YaHei", size=10, color="475569")
    label_font = Font(name="Microsoft YaHei", size=10, bold=True, color="1E293B")
    value_font = Font(name="Microsoft YaHei", size=10, color="0F172A")
    th_font = Font(name="Microsoft YaHei", size=10, bold=True, color="FFFFFF")
    total_font = Font(name="Microsoft YaHei", size=11, bold=True, color="1E3A8A")

    # Title block
    ws.merge_cells("A1:I1")
    ws["A1"] = f"{quotation.get('companyId', '')} — 客户正式报价单 (QUOTATION)"
    ws["A1"].font = title_font
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 30

    ws.merge_cells("A2:I2")
    mode_labels = {1: "模式1（纯人工确认）", 2: "模式2（Agent建议+人工确认）", 3: "模式3（Agent辅助决策+人工确认）"}
    mode_text = mode_labels.get(int(quotation.get("approvalMode", 1)), "模式1（纯人工确认）")
    ws["A2"] = f"报价单号：{quotation['id']}    |    状态：{quotation.get('status', 'draft')}    |    审批方式：{mode_text}"
    ws["A2"].font = subtitle_font
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20

    # Metadata block
    meta_rows = [
        ("客户名称", quotation.get("customerName", ""), "客户编号", quotation.get("customerId", ""), "报价日期", quotation.get("transactionDate", "")),
        ("价格档位", quotation.get("priceList", ""), "报价有效期", quotation.get("validTill", ""), "结算币种", quotation.get("currency", "CNY")),
    ]
    for offset, (k1, v1, k2, v2, k3, v3) in enumerate(meta_rows, start=4):
        ws.row_dimensions[offset].height = 22
        ws[f"A{offset}"] = k1
        ws[f"A{offset}"].font = label_font
        ws[f"A{offset}"].fill = sub_fill
        ws.merge_cells(f"B{offset}:C{offset}")
        ws[f"B{offset}"] = v1
        ws[f"B{offset}"].font = value_font

        ws[f"D{offset}"] = k2
        ws[f"D{offset}"].font = label_font
        ws[f"D{offset}"].fill = sub_fill
        ws.merge_cells(f"E{offset}:F{offset}")
        ws[f"E{offset}"] = v2
        ws[f"E{offset}"].font = value_font

        ws[f"G{offset}"] = k3
        ws[f"G{offset}"].font = label_font
        ws[f"G{offset}"].fill = sub_fill
        ws.merge_cells(f"H{offset}:I{offset}")
        ws[f"H{offset}"] = v3
        ws[f"H{offset}"].font = value_font

        for col in "ABCDEFGHI":
            ws[f"{col}{offset}"].border = border
            ws[f"{col}{offset}"].alignment = Alignment(vertical="center")

    # Table header
    header_row = 7
    headers = [
        "序号",
        "商品编号",
        "中文品名 / 英文名称",
        "规格型号",
        "单位",
        "数量",
        "单价",
        "金额小计",
        "取价来源 / 备注",
    ]
    ws.row_dimensions[header_row].height = 26
    for col_idx, text in enumerate(headers, start=1):
        cell = ws.cell(row=header_row, column=col_idx, value=text)
        cell.font = th_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border

    # Deterministic line rendering + sum recomputation
    row_cursor = header_row + 1
    computed_total = Decimal("0.00")
    for idx, line in enumerate(quotation.get("lines") or [], start=1):
        qty_dec = Decimal(str(line.get("quantity") or "0"))
        rate_dec = Decimal(str(line.get("rate") or "0"))
        amount_dec = (qty_dec * rate_dec).quantize(Decimal("0.01"))
        computed_total += amount_dec

        bilingual = line.get("productName") or line.get("productId", "")
        en = (line.get("englishName") or "").strip()
        if en:
            bilingual = f"{bilingual}\n{en}"
        spec_model = " / ".join(p for p in [line.get("specification", ""), line.get("model", "")] if p)
        note = " | ".join(p for p in [line.get("priceSource", ""), line.get("remark", "")] if p)

        values = [
            idx,
            line.get("productId", ""),
            bilingual,
            spec_model,
            line.get("uom", ""),
            float(qty_dec),
            float(rate_dec),
            float(amount_dec),
            note,
        ]
        ws.row_dimensions[row_cursor].height = 30 if en else 22
        for col_idx, val in enumerate(values, start=1):
            cell = ws.cell(row=row_cursor, column=col_idx, value=val)
            cell.font = value_font
            cell.border = border
            if col_idx in (1, 5):
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif col_idx in (6, 7, 8):
                cell.alignment = Alignment(horizontal="right", vertical="center")
                cell.number_format = "#,##0.00" if col_idx in (7, 8) else "#,##0.##"
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        row_cursor += 1

    # Grand total row
    ws.row_dimensions[row_cursor].height = 26
    ws.merge_cells(f"A{row_cursor}:G{row_cursor}")
    ws[f"A{row_cursor}"] = f"报价合计（{quotation.get('currency', 'CNY')}）"
    ws[f"A{row_cursor}"].font = total_font
    ws[f"A{row_cursor}"].alignment = Alignment(horizontal="right", vertical="center")
    ws[f"H{row_cursor}"] = float(computed_total)
    ws[f"H{row_cursor}"].font = total_font
    ws[f"H{row_cursor}"].number_format = "#,##0.00"
    ws[f"H{row_cursor}"].alignment = Alignment(horizontal="right", vertical="center")
    ws[f"I{row_cursor}"] = "金额由确定性引擎核算"
    ws[f"I{row_cursor}"].font = subtitle_font
    ws[f"I{row_cursor}"].alignment = Alignment(horizontal="left", vertical="center")
    for col in "ABCDEFGHI":
        ws[f"{col}{row_cursor}"].fill = total_fill
        ws[f"{col}{row_cursor}"].border = border

    # Footer / Terms block
    footer_row = row_cursor + 2
    ws.merge_cells(f"A{footer_row}:I{footer_row}")
    ws[f"A{footer_row}"] = "条款说明：1. 本报价单在有效期内有效；2. 如需含税专票或特殊包装请确认前注明；3. 正式确认后可一键转销售订单。"
    ws[f"A{footer_row}"].font = subtitle_font

    sign_row = footer_row + 1
    ws.merge_cells(f"A{sign_row}:D{sign_row}")
    ws[f"A{sign_row}"] = f"制单人：{quotation.get('createdBy', '')}"
    ws[f"A{sign_row}"].font = value_font
    ws.merge_cells(f"E{sign_row}:I{sign_row}")
    ws[f"E{sign_row}"] = f"审批确认人：{quotation.get('confirmedBy', '') or '待人工确认'}"
    ws[f"E{sign_row}"].font = value_font

    widths = {
        "A": 7,
        "B": 18,
        "C": 36,
        "D": 20,
        "E": 8,
        "F": 11,
        "G": 12,
        "H": 14,
        "I": 28,
    }
    for col, width in widths.items():
        ws.column_dimensions[col].width = width

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path
