"""Render authorized, normalized compatibility report values to XLSX bytes."""

from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from math import isfinite
from typing import Iterable, Mapping, Optional

from xlsxwriter import Workbook
from xlsxwriter.utility import xl_cell_to_rowcol

from .export_layouts_v1 import LAYOUTS_V1


DISPLAY_FORMAT = {
    "text": "@",
    "integer": "0",
    "quantity": "0.########",
    "money": "#,##0.00",
    "date": "yyyy-mm-dd",
    "datetime": "yyyy-mm-dd hh:mm:ss",
}


def _formats(book):
    base = {"font_name": "Noto Sans CJK SC", "font_size": 11, "valign": "vcenter"}
    body = dict(base, border=1, text_wrap=True)
    snapshot = dict(base, align="left", text_wrap=True)
    return {
        "title": book.add_format(dict(base, align="center", bold=True, font_size=16)),
        "header": book.add_format(dict(body, align="center", bold=True, bg_color="#E7E6E6")),
        "label": book.add_format(dict(snapshot, bold=True, font_size=12)),
        "snapshot": {
            kind: book.add_format(dict(snapshot, num_format=number_format))
            for kind, number_format in DISPLAY_FORMAT.items()
        },
        "body": {
            kind: book.add_format(dict(body, num_format=number_format))
            for kind, number_format in DISPLAY_FORMAT.items()
        },
        "total": {
            kind: book.add_format(dict(body, bold=True, num_format=number_format))
            for kind, number_format in DISPLAY_FORMAT.items()
        },
    }


def _write_value(sheet, row, col, value, kind, formats, key):
    if value is None or (kind == "text" and value == ""):
        sheet.write_blank(row, col, None, formats[kind])
        return

    if kind == "text":
        if not isinstance(value, str):
            raise TypeError(f"{key}: expected text")
        # Explicit text also prevents automatic hyperlinks and preserves identifiers.
        if sheet.write_string(row, col, value, formats[kind]) != 0:
            raise ValueError(f"{key}: text exceeds XLSX cell limits")
        return

    if kind in ("date", "datetime"):
        if not isinstance(value, date) or (kind == "datetime" and not isinstance(value, datetime)):
            raise TypeError(f"{key}: expected {kind}")
        calendar_day = value.date() if isinstance(value, datetime) else value
        if calendar_day < date(1900, 1, 1):
            raise ValueError(f"{key}: dates must be on or after 1900-01-01")
        if isinstance(value, datetime):
            if value.tzinfo is not None:
                raise ValueError(f"{key}: provide a timezone-free datetime in the report timezone")
            kind = "datetime"
        # XlsxWriter treats the first Excel datetime as time-only and uses a
        # different leap-day threshold for time values on 1900-02-28.
        if calendar_day < date(1900, 3, 1):
            serial = (calendar_day - date(1899, 12, 31)).days
            if isinstance(value, datetime):
                midnight = datetime.combine(calendar_day, datetime.min.time())
                serial += (value - midnight).total_seconds() / 86400
            sheet.write_number(row, col, serial, formats[kind])
        else:
            sheet.write_datetime(row, col, value, formats[kind])
        return

    if kind == "integer":
        if type(value) is not int:
            raise TypeError(f"{key}: expected an integer")
    elif isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise TypeError(f"{key}: expected a number")
    try:
        number = float(value)
    except (OverflowError, ValueError):
        raise ValueError(f"{key}: expected a finite Excel number") from None
    if not isfinite(number) or (number == 0 and value != 0):
        raise ValueError(f"{key}: expected a finite Excel number")
    sheet.write_number(row, col, number, formats[kind])


def _validate_keys(values, allowed, section):
    if values.keys() - allowed:
        raise ValueError(f"{section}: values include keys outside the layout")


def _write_snapshot(sheet, layout, snapshot, formats):
    for field in layout.snapshot:
        sheet.set_row(xl_cell_to_rowcol(field.label_cell)[0], 34)
        sheet.write_string(field.label_cell, field.label, formats["label"])
        start, separator, _ = field.value_range.partition(":")
        if separator:
            sheet.merge_range(field.value_range, "", formats["snapshot"][field.kind])
        row, col = xl_cell_to_rowcol(start)
        _write_value(sheet, row, col, snapshot.get(field.key), field.kind, formats["snapshot"], field.key)


def _write_headers(sheet, layout, header):
    row = layout.header_row - 1
    grouped = set()
    sheet.set_row(row, 23)
    for start, end, label in layout.groups:
        sheet.merge_range(row, start, row, end, label, header)
        grouped.update(range(start, end + 1))
    if grouped:
        sheet.set_row(row + 1, 23)
    for col, column in enumerate(layout.columns):
        if col in grouped:
            sheet.write_string(row + 1, col, column.label, header)
        elif grouped:
            sheet.merge_range(row, col, row + 1, col, column.label, header)
        else:
            sheet.write_string(row, col, column.label, header)
    return row + (2 if grouped else 1)


def render_xlsx(
    layout_id: str,
    rows: Iterable[Mapping[str, object]],
    *,
    snapshot: Optional[Mapping[str, object]] = None,
    totals: Optional[Mapping[str, object]] = None,
    version: int = 1,
    notes: Optional[str] = None,
    units: Optional[Iterable[Mapping[str, str]]] = None,
) -> bytes:
    """Render v1 using precomputed rows, actual filters and optional precomputed totals.

    Omitted values and None become blank cells. Amounts, quantities and counts
    must be numeric. Purchase images are normalized PNG thumbnails.
    """
    if version != 1:
        raise ValueError("Unsupported compatibility layout version")
    layout = LAYOUTS_V1[layout_id]
    snapshot = {} if snapshot is None else snapshot
    totals = {} if totals is None else totals
    _validate_keys(snapshot, {field.key for field in layout.snapshot}, "snapshot")
    total_keys = set(layout.total_keys)
    _validate_keys(totals, total_keys, "totals")
    row_keys = {column.key for column in layout.columns}

    output = BytesIO()
    with Workbook(output, {"strings_to_formulas": False, "strings_to_urls": False}) as book:
        book.set_custom_property("ERP Export Layout", f"{layout_id}:v{version}")
        sheet = book.add_worksheet(layout.sheet)
        formats = _formats(book)
        sheet.set_row(0, 28)
        sheet.merge_range(0, 0, 0, layout.physical_columns - 1, layout.title, formats["title"])
        for col, column in enumerate(layout.columns):
            sheet.set_column(col, col, column.width)
        _write_snapshot(sheet, layout, snapshot, formats)
        if notes and layout_id == "sales_order_management":
            note_row = layout.header_row - 2
            sheet.write_string(note_row, 0, "生单、收款及完成金额待确认。口径见本格批注。")
            sheet.write_comment(note_row, 0, notes, {"width": 480, "height": 265})
        if notes and layout_id == "purchase_item_summary":
            note_row = layout.header_row - 2
            sheet.write_string(note_row, 0, "入库金额口径待确认，详见本格批注。")
            sheet.write_comment(note_row, 0, notes, {"width": 560, "height": 265})
        if notes and layout_id == "stock_movement_documents":
            note_row = layout.header_row - 2
            sheet.write_string(note_row, 0, "红冲及财务核算口径待确认，详见本格批注。")
            sheet.write_comment(note_row, 0, notes, {"width": 560, "height": 265})
        row = _write_headers(sheet, layout, formats["header"])
        last_row = 1048575
        last_data_row = last_row - (layout.total_gap + 1 if total_keys else 0)
        row_units = iter(units or ())
        for values in rows:
            if row > last_data_row:
                raise ValueError("Report exceeds the XLSX row limit")
            _validate_keys(values, row_keys, "body")
            metadata = next(row_units, {})
            for col, column in enumerate(layout.columns):
                value = values.get(column.key)
                if column.key == "image" and value is not None:
                    if not isinstance(value, bytes) or not value.startswith(b"\x89PNG\r\n\x1a\n"):
                        raise ValueError("Purchase image must be a normalized PNG thumbnail")
                    sheet.set_row(row, 48)
                    sheet.insert_image(row, col, "item.png", {
                        "image_data": BytesIO(value), "x_offset": 4, "y_offset": 4,
                        "object_position": 1, "description": values.get("item_name") or "商品图片",
                    })
                    value = None
                _write_value(sheet, row, col, value, column.kind, formats["body"], column.key)
                basis = {"money": "currency", "quantity": "quantity_unit"}.get(column.kind)
                if value is not None and basis and metadata.get(basis):
                    sheet.write_comment(row, col, metadata[basis])
            row += 1
        if total_keys:
            row += layout.total_gap
            sheet.write_string(row, 0, "合计", formats["total"]["text"])
            for col, column in enumerate(layout.columns[1:], 1):
                _write_value(sheet, row, col, totals.get(column.key), column.kind, formats["total"], column.key)
    return output.getvalue()
