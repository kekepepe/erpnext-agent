"""Deterministic Batch Packing List renderer (.xlsx & .pdf): shows both shipped items in this batch AND remaining backorders to ship later."""

from __future__ import annotations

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


def _ensure_font() -> str:
    global _FONT_REGISTERED
    if not _FONT_REGISTERED:
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        _FONT_REGISTERED = True
    return "STSong-Light"


def render_packing_list_xlsx(
    *,
    order: dict[str, Any],
    shipment: dict[str, Any],
    open_backorders: list[dict[str, Any]],
    output_path: Path,
) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = f"第{shipment['batchNo']}批装箱单"

    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    hdr_fill = PatternFill(start_color="0F294A", end_color="0F294A", fill_type="solid")
    warn_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    th_font = Font(name="Microsoft YaHei", size=10, bold=True, color="FFFFFF")
    title_font = Font(name="Microsoft YaHei", size=15, bold=True, color="0F172A")
    sub_font = Font(name="Microsoft YaHei", size=10, color="475569")
    val_font = Font(name="Microsoft YaHei", size=10, color="0F172A")

    ws.merge_cells("A1:G1")
    ws["A1"] = f"{order.get('companyId', '')} — 随箱分批装箱单 / PACKING LIST (第 {shipment['batchNo']} 批)"
    ws["A1"].font = title_font
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    ws.merge_cells("A2:G2")
    ws["A2"] = (
        f"销售单号：{order['id']}  |  客户：{order['partnerName']}  |  批次单号：{shipment['id']}"
        f"  |  发货日期：{shipment['shipDate']}"
    )
    ws["A2"].font = sub_font
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("A4:G4")
    ws["A4"] = "一、本批实发商品明细（本次装箱寄出）"
    ws["A4"].font = Font(name="Microsoft YaHei", size=11, bold=True, color="0F294A")

    headers1 = ["序号", "商品编号", "中英对照品名", "规格型号", "单位", "本批实发", "累计已发 / 下单总数"]
    for col, text in enumerate(headers1, start=1):
        c = ws.cell(row=5, column=col, value=text)
        c.font = th_font
        c.fill = hdr_fill
        c.border = border
        c.alignment = Alignment(horizontal="center", vertical="center")

    r = 6
    for idx, it in enumerate(shipment.get("items") or [], start=1):
        bilingual = f"{it.get('productName', '')}\n{it.get('englishName', '')}".strip()
        vals = [
            idx,
            it.get("productId", ""),
            bilingual,
            it.get("specification", ""),
            it.get("uom", ""),
            it.get("shipQty", "0"),
            f"{it.get('totalShippedQty', '')} / {it.get('orderedQty', '')}",
        ]
        ws.row_dimensions[r].height = 28
        for col, v in enumerate(vals, start=1):
            c = ws.cell(row=r, column=col, value=v)
            c.font = val_font
            c.border = border
            c.alignment = Alignment(horizontal="center" if col in (1, 5, 6, 7) else "left", vertical="center", wrap_text=True)
        r += 1

    r += 1
    ws.merge_cells(f"A{r}:G{r}")
    ws[f"A{r}"] = f"二、原单尚欠待补发明细（共 {len(open_backorders)} 项，补货到仓后第一时间发出）"
    ws[f"A{r}"].font = Font(name="Microsoft YaHei", size=11, bold=True, color="92400E")
    r += 1

    headers2 = ["序号", "商品编号", "中英对照品名", "单位", "尚欠待补数", "预计补发日", "欠货说明"]
    for col, text in enumerate(headers2, start=1):
        c = ws.cell(row=r, column=col, value=text)
        c.font = Font(name="Microsoft YaHei", size=10, bold=True, color="92400E")
        c.fill = warn_fill
        c.border = border
        c.alignment = Alignment(horizontal="center", vertical="center")
    r += 1

    if not open_backorders:
        ws.merge_cells(f"A{r}:G{r}")
        ws[f"A{r}"] = "本销售单已全部发齐，无尚欠待补发商品。"
        ws[f"A{r}"].font = sub_font
        ws[f"A{r}"].border = border
    else:
        for idx, bo in enumerate(open_backorders, start=1):
            bilingual = f"{bo.get('productName', '')}\n{bo.get('englishName', '')}".strip()
            vals = [
                idx,
                bo.get("productId", ""),
                bilingual,
                bo.get("uom", ""),
                bo.get("backorderQty", "0"),
                bo.get("expectedReshipDate", "") or "待补货通知",
                bo.get("shortageReason", ""),
            ]
            ws.row_dimensions[r].height = 28
            for col, v in enumerate(vals, start=1):
                c = ws.cell(row=r, column=col, value=v)
                c.font = val_font
                c.border = border
                c.alignment = Alignment(horizontal="center" if col in (1, 4, 5, 6) else "left", vertical="center", wrap_text=True)
            r += 1

    for col, width in {"A": 7, "B": 18, "C": 38, "D": 16, "E": 12, "F": 14, "G": 26}.items():
        ws.column_dimensions[col].width = width

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


def render_packing_list_pdf(
    *,
    order: dict[str, Any],
    shipment: dict[str, Any],
    open_backorders: list[dict[str, Any]],
    output_path: Path,
) -> Path:
    font_name = _ensure_font()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"装箱单 {shipment['id']}",
    )
    title_s = ParagraphStyle("PT", fontName=font_name, fontSize=14, leading=19, alignment=1)
    sub_s = ParagraphStyle("PS", fontName=font_name, fontSize=8.5, leading=13, alignment=1, textColor=colors.HexColor("#475569"))
    sec_s = ParagraphStyle("PSEC", fontName=font_name, fontSize=10, leading=14, textColor=colors.HexColor("#0F294A"))
    cell_s = ParagraphStyle("PC", fontName=font_name, fontSize=8.2, leading=11)
    th_s = ParagraphStyle("PTH", fontName=font_name, fontSize=8.2, leading=11, alignment=1, textColor=colors.white)

    story = [
        Paragraph(f"{order.get('companyId', '')} — 随箱分批装箱单 / PACKING LIST (第 {shipment['batchNo']} 批)", title_s),
        Spacer(1, 3),
        Paragraph(
            f"销售单号：{order['id']} ｜ 客户：{order['partnerName']} ｜ 发货批次：{shipment['id']} ｜ 发货日：{shipment['shipDate']}",
            sub_s,
        ),
        Spacer(1, 8),
        Paragraph("一、本批实发明细", sec_s),
        Spacer(1, 4),
    ]

    rows1 = [
        [Paragraph(h, th_s) for h in ("序号", "商品编号", "中英对照品名", "单位", "本批实发", "累计/下单")]
    ]
    for idx, it in enumerate(shipment.get("items") or [], start=1):
        bilingual = f"{it.get('productName', '')}<br/>{it.get('englishName', '')}" if it.get("englishName") else it.get("productName", "")
        rows1.append(
            [
                Paragraph(str(idx), cell_s),
                Paragraph(str(it.get("productId", "")), cell_s),
                Paragraph(bilingual, cell_s),
                Paragraph(str(it.get("uom", "")), cell_s),
                Paragraph(str(it.get("shipQty", "0")), cell_s),
                Paragraph(f"{it.get('totalShippedQty', '')}/{it.get('orderedQty', '')}", cell_s),
            ]
        )
    t1 = Table(rows1, colWidths=[11 * mm, 30 * mm, 82 * mm, 14 * mm, 20 * mm, 25 * mm])
    t1.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F294A")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    story.extend([t1, Spacer(1, 10), Paragraph(f"二、尚欠待补发明细（共 {len(open_backorders)} 项，后续补货发出）", sec_s), Spacer(1, 4)])

    if not open_backorders:
        story.append(Paragraph("本单已全部发齐，无欠货。", cell_s))
    else:
        rows2 = [[Paragraph(h, th_s) for h in ("序号", "商品编号", "中英对照品名", "尚欠数", "预计补发", "备注原因")]]
        for idx, bo in enumerate(open_backorders, start=1):
            bilingual = f"{bo.get('productName', '')}<br/>{bo.get('englishName', '')}" if bo.get("englishName") else bo.get("productName", "")
            rows2.append(
                [
                    Paragraph(str(idx), cell_s),
                    Paragraph(str(bo.get("productId", "")), cell_s),
                    Paragraph(bilingual, cell_s),
                    Paragraph(f"{bo.get('backorderQty', '0')} {bo.get('uom', '')}", cell_s),
                    Paragraph(str(bo.get("expectedReshipDate", "") or "待定"), cell_s),
                    Paragraph(str(bo.get("shortageReason", "")), cell_s),
                ]
            )
        t2 = Table(rows2, colWidths=[11 * mm, 28 * mm, 64 * mm, 18 * mm, 22 * mm, 39 * mm])
        t2.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#92400E")),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ]
            )
        )
        story.append(t2)

    doc.build(story)
    return output_path
