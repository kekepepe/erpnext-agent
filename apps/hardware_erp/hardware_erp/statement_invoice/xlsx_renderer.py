"""Render an invoice using the supplied private workbook."""

from copy import copy
from io import BytesIO
from math import ceil
from unicodedata import combining, east_asian_width

from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment

from .models import money
from .statement import open_xlsx


def shift_images_below_row(sheet, inserted_at_row, line_count):
    for image in sheet._images:
        anchor = image.anchor
        if hasattr(anchor, "_from") and anchor._from.row >= inserted_at_row - 1:
            anchor._from.row += line_count
            if hasattr(anchor, "to"):
                anchor.to.row += line_count


def row_height(description, wrap_width):
    lines = sum(max(1, ceil(sum(0 if combining(c) else 2 if east_asian_width(c) in "FW" else 1
                                 for c in line) / wrap_width)) for line in description.split("\n"))
    return min(400, max(18, lines * 16.5))


def set_text(cell, value):
    cell.value = ILLEGAL_CHARACTERS_RE.sub("", str(value))
    cell.data_type = "s"


def shifted_total_row(rules, line_count):
    return rules["insertAtRow"] + line_count


def render(template, order, invoice_date, invoice_no, profile):
    rules = profile["templateRules"]
    book = open_xlsx(template)
    output = BytesIO()
    try:
        sheet = book.active
        if not sheet or sheet.max_row > 5000 or sheet.max_column > 256:
            raise ValueError("template sheet capacity exceeded")
        first, at = rules["firstItemRow"], rules["insertAtRow"]
        n = len(order.lines)
        dimensions = [(index, copy(dim)) for index, dim in sheet.row_dimensions.items() if index >= at]
        for index, _ in dimensions:
            del sheet.row_dimensions[index]
        # openpyxl moves cells when inserting rows, while merged ranges and drawings need explicit updates.
        merges = [copy(rng) for rng in sheet.merged_cells.ranges if rng.min_row >= at]
        if any(rng.min_row < at <= rng.max_row for rng in sheet.merged_cells.ranges):
            raise ValueError("template merge crosses insertion row")
        for rng in merges:
            sheet.unmerge_cells(str(rng))
        sheet.insert_rows(at, n)
        for rng in merges:
            rng.shift(row_shift=n)
            sheet.merge_cells(str(rng))
        for index, dim in dimensions:
            dim.index = index + n
            sheet.row_dimensions[index + n] = dim
        shift_images_below_row(sheet, at, n)
        for key, value in (("dateCell", invoice_date), ("invoiceNoCell", invoice_no), ("vesselCell", order.vessel), ("poCell", order.po)):
            set_text(sheet[rules[key]], value)
        styles = [copy(sheet.cell(first, col)._style) for col in range(1, 7)]
        for row, line in enumerate(order.lines, first):
            values = (line.number, line.description, line.unit, line.quantity, line.price, line.amount)
            for col, value in enumerate(values, 1):
                cell = sheet.cell(row, col)
                cell._style = copy(styles[col - 1])
                if isinstance(value, str):
                    set_text(cell, value)
                else:
                    cell.value = value
                    cell.number_format = "#,##0.00"
            desc = sheet.cell(row, 2)
            alignment = copy(desc.alignment) if desc.has_style else Alignment()
            alignment.wrap_text = True
            desc.alignment = alignment
            sheet.row_dimensions[row].height = row_height(line.description, rules["descriptionWrapWidth"])
        total_row = shifted_total_row(rules, n)
        set_text(sheet.cell(total_row, rules["totalLabelCol"]), rules["totalLabelText"])
        total = sheet.cell(total_row, rules["totalAmountCol"])
        total.value = money(sum(line.amount for line in order.lines))
        total.number_format = "#,##0.00"
        for col, width in rules["columnWidths"].items():
            sheet.column_dimensions[col].width = width
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        sheet.print_title_rows = rules["printTitleRows"]
        drawing_rows = [getattr(im.anchor, "to", im.anchor._from).row + 1
                        for im in sheet._images if hasattr(im.anchor, "_from")]
        last = max([sheet.max_row, *drawing_rows])
        sheet.print_area = f"A1:F{last}"
        book.save(output)
    finally:
        book.close()
    return output.getvalue()
