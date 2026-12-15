"""Deterministic fixed-template Quotation PDF renderer using ReportLab STSong-Light CJK CIDFont."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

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


def render_quotation_pdf(quotation: dict[str, Any], output_path: Path) -> Path:
    """Render a clean, fixed-layout Chinese/English Quotation PDF with deterministic Decimal totals."""
    font_name = _ensure_cjk_font()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"报价单 {quotation['id']}",
    )

    title_style = ParagraphStyle("TitleCN", fontName=font_name, fontSize=15, leading=20, alignment=1, textColor=colors.HexColor("#0F172A"))
    sub_style = ParagraphStyle("SubCN", fontName=font_name, fontSize=9, leading=13, alignment=1, textColor=colors.HexColor("#475569"))
    cell_style = ParagraphStyle("CellCN", fontName=font_name, fontSize=8.5, leading=11.5, textColor=colors.HexColor("#0F172A"))
    cell_right = ParagraphStyle("CellRightCN", parent=cell_style, alignment=2)
    cell_center = ParagraphStyle("CellCenterCN", parent=cell_style, alignment=1)
    th_style = ParagraphStyle("ThCN", fontName=font_name, fontSize=8.5, leading=11, alignment=1, textColor=colors.white)

    story = [
        Paragraph(f"{quotation.get('companyId', '')} — 客户正式报价单 (QUOTATION)", title_style),
        Spacer(1, 3),
        Paragraph(
            f"报价单号：{quotation['id']} ｜ 状态：{quotation.get('status', 'draft')} ｜ 审批方式：模式{quotation.get('approvalMode', 1)}",
            sub_style,
        ),
        Spacer(1, 8),
    ]

    meta_data = [
        [
            Paragraph("<b>客户名称</b>", cell_style),
            Paragraph(str(quotation.get("customerName", "")), cell_style),
            Paragraph("<b>价格档位</b>", cell_style),
            Paragraph(str(quotation.get("priceList", "")), cell_style),
        ],
        [
            Paragraph("<b>报价日期</b>", cell_style),
            Paragraph(str(quotation.get("transactionDate", "")), cell_style),
            Paragraph("<b>有效期至</b>", cell_style),
            Paragraph(str(quotation.get("validTill", "") or "-"), cell_style),
        ],
    ]
    meta_table = Table(meta_data, colWidths=[24 * mm, 66 * mm, 24 * mm, 68 * mm])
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
    story.extend([meta_table, Spacer(1, 8)])

    table_rows = [
        [
            Paragraph("序号", th_style),
            Paragraph("商品编号", th_style),
            Paragraph("中英文品名", th_style),
            Paragraph("规格型号", th_style),
            Paragraph("单位", th_style),
            Paragraph("数量", th_style),
            Paragraph("单价", th_style),
            Paragraph("金额小计", th_style),
        ]
    ]
    computed_total = Decimal("0.00")
    for idx, line in enumerate(quotation.get("lines") or [], start=1):
        qty = Decimal(str(line.get("quantity") or "0"))
        rate = Decimal(str(line.get("rate") or "0"))
        amount = (qty * rate).quantize(Decimal("0.01"))
        computed_total += amount
        bilingual = str(line.get("productName") or line.get("productId", ""))
        en = (line.get("englishName") or "").strip()
        if en:
            bilingual = f"{bilingual}<br/>{en}"
        spec_model = " / ".join(p for p in [line.get("specification", ""), line.get("model", "")] if p)
        uom_text = str(line.get("uom", ""))
        conv = str(line.get("conversionFactor") or "1")
        if conv != "1":
            uom_text = f"{uom_text}({conv}{line.get('stockUom', '')})"
        table_rows.append(
            [
                Paragraph(str(idx), cell_center),
                Paragraph(str(line.get("productId", "")), cell_style),
                Paragraph(bilingual, cell_style),
                Paragraph(spec_model, cell_style),
                Paragraph(uom_text, cell_center),
                Paragraph(format(qty.normalize(), "f"), cell_right),
                Paragraph(format(rate.quantize(Decimal("0.01")), "f"), cell_right),
                Paragraph(format(amount, "f"), cell_right),
            ]
        )

    table_rows.append(
        [
            Paragraph("", cell_style),
            Paragraph("", cell_style),
            Paragraph(f"报价合计（{quotation.get('currency', 'CNY')}）", cell_right),
            Paragraph("", cell_style),
            Paragraph("", cell_style),
            Paragraph("", cell_style),
            Paragraph("", cell_style),
            Paragraph(format(computed_total, "f"), cell_right),
        ]
    )

    item_table = Table(
        table_rows,
        colWidths=[10 * mm, 27 * mm, 52 * mm, 26 * mm, 16 * mm, 14 * mm, 17 * mm, 20 * mm],
        repeatRows=1,
    )
    last_row = len(table_rows) - 1
    item_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A5F")),
                ("BACKGROUND", (0, last_row), (-1, last_row), colors.HexColor("#EFF6FF")),
                ("SPAN", (0, last_row), (6, last_row)),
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
            "条款说明：1. 本报价单在有效期内有效；2. 如需含税专票或特殊包装请确认前注明；3. 金额全部由确定性后端核算。",
            cell_style,
        )
    )
    story.append(Spacer(1, 6))
    story.append(
        Paragraph(
            f"制单人：{quotation.get('createdBy', '')}    ｜    提交人：{quotation.get('submittedBy', '') or '-'}    ｜    审批确认人：{quotation.get('confirmedBy', '') or '待确认'}",
            cell_style,
        )
    )

    doc.build(story)
    return output_path
