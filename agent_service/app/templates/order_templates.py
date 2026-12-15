"""Fixed-format Bilingual Sales Order & Purchase Order renderers (.xlsx & .pdf).

Key invariants:
1. Sales Order item name column is ALWAYS fixed bilingual (Standard Chinese Name + Standard English Name from inventory master).
2. Courier company and tracking numbers are STRICTLY excluded from printed/exported Sales Order templates.
3. All arithmetic uses deterministic Decimal math (zero LLM math).
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

_FONT_REGISTERED = False


def _ensure_cjk_font() -> str:
    global _FONT_REGISTERED
    if not _FONT_REGISTERED:
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        _FONT_REGISTERED = True
    return "STSong-Light"


def render_order_xlsx(order: dict[str, Any], output_path: Path) -> Path:
    """Render fixed-template Sales Order (mandatory bilingual item column) or Purchase Order (.xlsx)."""
    is_so = order.get("orderType") == "sales_order"
    wb = Workbook()
    ws = wb.active
    ws.title = "固定中英对照销售单" if is_so else "采购订单"

    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    header_fill = PatternFill(start_color="0F294A" if is_so else "1E3A5F", end_color="0F294A" if is_so else "1E3A5F", fill_type="solid")
    sub_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    total_fill = PatternFill(start_color="EFF6FF", end_color="EFF6FF", fill_type="solid")

    title_font = Font(name="Microsoft YaHei", size=16, bold=True, color="0F172A")
    subtitle_font = Font(name="Microsoft YaHei", size=10, color="475569")
    label_font = Font(name="Microsoft YaHei", size=10, bold=True, color="1E293B")
    value_font = Font(name="Microsoft YaHei", size=10, color="0F172A")
    th_font = Font(name="Microsoft YaHei", size=10, bold=True, color="FFFFFF")
    total_font = Font(name="Microsoft YaHei", size=11, bold=True, color="1E3A8A")

    doc_title = "销售订单（中英对照固定模板 / SALES ORDER）" if is_so else "采购订单（PURCHASE ORDER）"
    ws.merge_cells("A1:I1")
    ws["A1"] = f"{order.get('companyId', '')} — {doc_title}"
    ws["A1"].font = title_font
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 30

    ws.merge_cells("A2:I2")
    ws["A2"] = (
        f"单据编号：{order['id']}  |  版本：v{order.get('revision', 1)}  |  状态：{order.get('status', 'draft')}"
        f"  |  客户原单号：{order.get('externalPoNo') or '-'}"
    )
    ws["A2"].font = subtitle_font
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20

    partner_label = "客户名称" if is_so else "供应商名称"
    meta_rows = [
        (partner_label, order.get("partnerName", ""), "客户/外部单号", order.get("externalPoNo") or "-", "下单日期", order.get("transactionDate", "")),
        ("价格体系", order.get("priceList", ""), "承诺交期/到货日", order.get("deliveryDate") or "-", "结算币种", order.get("currency", "CNY")),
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

    header_row = 7
    headers = [
        "序号",
        "库存商品编号",
        "商品名（中英对照 / Bilingual Name）",
        "规格型号",
        "单位",
        "数量",
        "单价",
        "金额小计",
        "英文特殊要求 / 备注",
    ]
    ws.row_dimensions[header_row].height = 26
    for col_idx, text in enumerate(headers, start=1):
        cell = ws.cell(row=header_row, column=col_idx, value=text)
        cell.font = th_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border

    row_cursor = header_row + 1
    computed_total = Decimal("0.00")
    for idx, line in enumerate(order.get("lines") or [], start=1):
        qty_dec = Decimal(str(line.get("quantity") or "0"))
        rate_dec = Decimal(str(line.get("rate") or "0"))
        amount_dec = (qty_dec * rate_dec).quantize(Decimal("0.01"))
        computed_total += amount_dec

        zh_name = line.get("productName") or line.get("productId", "")
        en_name = (line.get("englishName") or "").strip()
        bilingual = f"{zh_name}\n{en_name}" if en_name else zh_name
        spec_model = " / ".join(p for p in [line.get("specification", ""), line.get("model", "")] if p)
        note_parts = [p for p in [line.get("englishRequirement", ""), line.get("remark", "")] if p]

        values = [
            idx,
            line.get("productId", ""),
            bilingual,
            spec_model,
            line.get("uom", ""),
            float(qty_dec),
            float(rate_dec),
            float(amount_dec),
            " | ".join(note_parts),
        ]
        ws.row_dimensions[row_cursor].height = 30 if en_name else 22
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

    ws.row_dimensions[row_cursor].height = 26
    ws.merge_cells(f"A{row_cursor}:G{row_cursor}")
    ws[f"A{row_cursor}"] = f"订单合计（{order.get('currency', 'CNY')}）"
    ws[f"A{row_cursor}"].font = total_font
    ws[f"A{row_cursor}"].alignment = Alignment(horizontal="right", vertical="center")
    ws[f"H{row_cursor}"] = float(computed_total)
    ws[f"H{row_cursor}"].font = total_font
    ws[f"H{row_cursor}"].number_format = "#,##0.00"
    ws[f"H{row_cursor}"].alignment = Alignment(horizontal="right", vertical="center")
    ws[f"I{row_cursor}"] = "确定性后端核算（不含快递信息）"
    ws[f"I{row_cursor}"].font = subtitle_font
    for col in "ABCDEFGHI":
        ws[f"{col}{row_cursor}"].fill = total_fill
        ws[f"{col}{row_cursor}"].border = border

    sign_row = row_cursor + 2
    ws.merge_cells(f"A{sign_row}:D{sign_row}")
    ws[f"A{sign_row}"] = f"制单人：{order.get('createdBy', '')}  |  提交人：{order.get('submittedBy', '') or '-'}"
    ws[f"A{sign_row}"].font = value_font
    ws.merge_cells(f"E{sign_row}:I{sign_row}")
    ws[f"E{sign_row}"] = f"审批确认人：{order.get('confirmedBy', '') or '待确认'}"
    ws[f"E{sign_row}"].font = value_font

    for col, width in {"A": 7, "B": 18, "C": 40, "D": 20, "E": 8, "F": 11, "G": 12, "H": 14, "I": 28}.items():
        ws.column_dimensions[col].width = width

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


def render_order_pdf(order: dict[str, Any], output_path: Path) -> Path:
    """Render fixed-template Bilingual Sales Order or Purchase Order (.pdf)."""
    is_so = order.get("orderType") == "sales_order"
    font_name = _ensure_cjk_font()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"{'销售订单' if is_so else '采购订单'} {order['id']}",
    )

    title_style = ParagraphStyle("TitleCN", fontName=font_name, fontSize=14.5, leading=20, alignment=1, textColor=colors.HexColor("#0F172A"))
    sub_style = ParagraphStyle("SubCN", fontName=font_name, fontSize=8.5, leading=13, alignment=1, textColor=colors.HexColor("#475569"))
    cell_style = ParagraphStyle("CellCN", fontName=font_name, fontSize=8.2, leading=11, textColor=colors.HexColor("#0F172A"))
    cell_right = ParagraphStyle("CellRightCN", parent=cell_style, alignment=2)
    cell_center = ParagraphStyle("CellCenterCN", parent=cell_style, alignment=1)
    th_style = ParagraphStyle("ThCN", fontName=font_name, fontSize=8.2, leading=11, alignment=1, textColor=colors.white)

    doc_title = "销售订单（中英对照固定模板 / SALES ORDER）" if is_so else "采购订单（PURCHASE ORDER）"
    story = [
        Paragraph(f"{order.get('companyId', '')} — {doc_title}", title_style),
        Spacer(1, 3),
        Paragraph(
            f"单号：{order['id']} ｜ 版本：v{order.get('revision', 1)} ｜ 状态：{order.get('status', 'draft')} ｜ 外部单号：{order.get('externalPoNo') or '-'}",
            sub_style,
        ),
        Spacer(1, 8),
    ]

    partner_label = "客户名称" if is_so else "供应商名称"
    meta_table = Table(
        [
            [
                Paragraph(partner_label, cell_style),
                Paragraph(str(order.get("partnerName", "")), cell_style),
                Paragraph("价格体系", cell_style),
                Paragraph(str(order.get("priceList", "")), cell_style),
            ],
            [
                Paragraph("下单日期", cell_style),
                Paragraph(str(order.get("transactionDate", "")), cell_style),
                Paragraph("承诺交期", cell_style),
                Paragraph(str(order.get("deliveryDate", "") or "-"), cell_style),
            ],
        ],
        colWidths=[24 * mm, 66 * mm, 24 * mm, 68 * mm],
    )
    meta_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F1F5F9")),
                ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#F1F5F9")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.extend([meta_table, Spacer(1, 8)])

    rows = [
        [
            Paragraph("序号", th_style),
            Paragraph("库存编号", th_style),
            Paragraph("商品名（中英对照）", th_style),
            Paragraph("规格型号", th_style),
            Paragraph("单位", th_style),
            Paragraph("数量", th_style),
            Paragraph("单价", th_style),
            Paragraph("小计", th_style),
        ]
    ]
    computed_total = Decimal("0.00")
    for idx, line in enumerate(order.get("lines") or [], start=1):
        qty = Decimal(str(line.get("quantity") or "0"))
        rate = Decimal(str(line.get("rate") or "0"))
        amount = (qty * rate).quantize(Decimal("0.01"))
        computed_total += amount
        zh = str(line.get("productName") or line.get("productId", ""))
        en = (line.get("englishName") or "").strip()
        bilingual = f"{zh}<br/>{en}" if en else zh
        spec_model = " / ".join(p for p in [line.get("specification", ""), line.get("model", "")] if p)
        rows.append(
            [
                Paragraph(str(idx), cell_center),
                Paragraph(str(line.get("productId", "")), cell_style),
                Paragraph(bilingual, cell_style),
                Paragraph(spec_model, cell_style),
                Paragraph(str(line.get("uom", "")), cell_center),
                Paragraph(format(qty.normalize(), "f"), cell_right),
                Paragraph(format(rate.quantize(Decimal("0.01")), "f"), cell_right),
                Paragraph(format(amount, "f"), cell_right),
            ]
        )

    rows.append(
        [
            Paragraph("", cell_style),
            Paragraph("", cell_style),
            Paragraph(f"订单合计（{order.get('currency', 'CNY')}）", cell_right),
            Paragraph("", cell_style),
            Paragraph("", cell_style),
            Paragraph("", cell_style),
            Paragraph("", cell_style),
            Paragraph(format(computed_total, "f"), cell_right),
        ]
    )

    item_table = Table(rows, colWidths=[10 * mm, 26 * mm, 56 * mm, 25 * mm, 13 * mm, 14 * mm, 18 * mm, 20 * mm], repeatRows=1)
    last = len(rows) - 1
    item_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F294A" if is_so else "#1E3A5F")),
                ("BACKGROUND", (0, last), (-1, last), colors.HexColor("#EFF6FF")),
                ("SPAN", (0, last), (6, last)),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.extend([item_table, Spacer(1, 10)])
    story.append(
        Paragraph(
            f"制单人：{order.get('createdBy', '')} ｜ 提交人：{order.get('submittedBy', '') or '-'} ｜ 确认人：{order.get('confirmedBy', '') or '待确认'}",
            cell_style,
        )
    )
    doc.build(story)
    return output_path
