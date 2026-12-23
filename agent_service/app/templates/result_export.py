"""Local result templates, with no formulas, remote resources or input-controlled paths."""

from decimal import Decimal
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A3, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer


def _display(value):
    if value is None:
        return "待核"
    if isinstance(value, list):
        return "、".join(map(str, value))
    return str(value)


def render_result(path, result, columns):
    meta = [result["title"], "数据来源  " + result["sourceLabel"], "覆盖范围  " + result["coverage"],
            "查询时点  " + result["asOf"]]
    if result["warnings"]:
        meta[2] += " · " + "，".join(result["warnings"])
    rows = [[col["label"] for col in columns]]
    rows.extend([_display(row.get(col["key"])) for col in columns] for row in result["rows"])
    if path.suffix == ".xlsx":
        book = Workbook()
        sheet = book.active
        sheet.title = "核对明细"
        sheet.freeze_panes = "B6"
        for i, line in enumerate([[s] for s in meta] + rows, 1):
            if i < 5 and len(columns) > 1:
                sheet.merge_cells(start_row=i, end_row=i, start_column=1, end_column=len(columns))
            for j, value in enumerate(line, 1):
                if i > 5 and columns[j - 1]["align"] == "right" and value != "待核" and len(value) <= 15:
                    cell = sheet.cell(i, j, Decimal(value))
                else:
                    cell = sheet.cell(i, j, value)
                    cell.data_type = "s"  # Literal data, including leading '=' and identifiers with zeroes.
                cell.font = Font(name="Microsoft YaHei", size=14 if i == 1 else 10, bold=i in (1, 5),
                                 color="FFFFFF" if i in (1, 5) else "163249")
                cell.fill = PatternFill("solid", fgColor="165A73" if i in (1, 5) else ("EFF6F7" if i % 2 else "FFFFFF"))
                cell.alignment = Alignment(vertical="center", wrap_text=True)
            sheet.row_dimensions[i].height = 34 if i < 5 else 30
        for j, col in enumerate(columns, 1):
            sheet.column_dimensions[get_column_letter(j)].width = 34 if col["align"] == "left" else 17
        sheet.auto_filter.ref = f"A5:{get_column_letter(len(columns))}{len(rows) + 4}"
        book.save(path)
        return

    font = "STSong-Light"
    pdfmetrics.registerFont(UnicodeCIDFont(font))
    pdf = SimpleDocTemplate(str(path), pagesize=landscape(A3), leftMargin=28, rightMargin=28,
                            topMargin=32, bottomMargin=32, title=result["title"])
    style = ParagraphStyle("detail", fontName=font, fontSize=9, leading=12, wordWrap="CJK")
    story = [Paragraph(escape(s), ParagraphStyle("meta", parent=style, fontSize=16 if i == 0 else 10,
                                               leading=23 if i == 0 else 15)) for i, s in enumerate(meta)]
    story.append(Spacer(1, 12))
    cells = [[Paragraph(escape(value), style) for value in row] for row in rows]
    story.append(LongTable(cells, colWidths=[(pdf.width - 14) / len(columns)] * len(columns), repeatRows=1,
                           style=[("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#C5E5EB")),
                                  ("GRID", (0, 0), (-1, -1), .3, colors.lightgrey),
                                  ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    pdf.build(story)
