"""Reconcile the statement, source PDF and saved workbook."""

import re
import shutil
import subprocess
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

from openpyxl import load_workbook

from .models import money
from .pdf_parser import parse_order, parse_pdf
from .profiles import output_names, po_tokens
from .xlsx_renderer import render, shifted_total_row

STATUSES = ("OK", "CHECK_REQUIRED", "SKIPPED", "MISSING_PDF", "SKIPPED_NOT_IN_STATEMENT")
PDF_ERRORS = {"PO_MISMATCH", "VESSEL_MISSING", "TOTAL_MISSING", "INVALID_PDF", "PAGE_LIMIT"}


def collapsed(text):
    return " ".join(text.split()).casefold()


def read_output(data, order, profile):
    rules = profile["templateRules"]
    workbook = load_workbook(BytesIO(data), data_only=False, read_only=True)
    try:
        sheet = workbook.active
        first = rules["firstItemRow"]
        rows = list(sheet.iter_rows(min_row=first, max_row=first + len(order.lines) - 1, max_col=6, values_only=True))
        total = money(sheet.cell(shifted_total_row(rules, len(order.lines)), rules["totalAmountCol"]).value)
        po = str(sheet[rules["poCell"]].value or "").strip().lower()
        unsafe = any(cell.data_type in ("f", "e") for ws in workbook for row in ws for cell in row)
        return po, total, rows, unsafe
    finally:
        workbook.close()


def reconcile(entry, order, data, profile):
    po, total, rows, unsafe = read_output(data, order, profile)
    notes = []
    line_total = money(sum(line.amount for line in order.lines))
    if line_total != order.total or order.total != order.currency_total:
        notes.append("PDF_TOTAL")
    if po != order.po or total != line_total or total != sum(money(row[5]) for row in rows):
        notes.append("XLSX_TOTAL")
    if unsafe:
        notes.append("XLSX_UNSAFE")
    if entry.amount is not None and entry.amount != order.total:
        notes.append("STATEMENT_TOTAL")
    if collapsed(entry.vessel) != collapsed(order.vessel):
        notes.append("VESSEL_MISMATCH")
    if any(money(line.quantity * line.price * (1 - line.discount)) != line.amount for line in order.lines):
        notes.append("LINE_ARITHMETIC")
    return notes, total, rows


def independent_order(source, filename, profile):
    executable = shutil.which("pdftotext")
    if not executable:
        return None
    with TemporaryDirectory() as directory:
        path = Path(directory) / "source.pdf"
        path.write_bytes(source)
        def read(mode):
            return subprocess.run([executable, mode, str(path), "-"], capture_output=True,
                                  check=True, timeout=35).stdout

        box = ElementTree.fromstring(read("-bbox-layout"))
        text = read("-layout").decode("utf-8")
    margin = profile["pdfRules"]["footerMarginPt"]
    pages = []
    for page in box.iterfind(".//{*}page"):
        words = [dict(text=element.text or "", x0=float(element.get("xMin")),
                      x1=float(element.get("xMax")), top=float(element.get("yMin")))
                 for element in page.iterfind(".//{*}word") if float(element.get("yMin")) < float(page.get("height")) - margin]
        pages.append(words)
    return parse_order(text, pages, filename, profile)


def dual_verify(source, filename, profile, rows):
    try:
        order = independent_order(source, filename, profile)
    except (ValueError, ElementTree.ParseError, subprocess.SubprocessError, OSError):
        return "DIFF", [{"field": "source", "reason": "INDEPENDENT_PARSE"}]
    if order is None:
        return "SKIPPED", []
    differences = []
    if len(order.lines) != len(rows):
        differences.append({"field": "lineCount", "pdf": len(order.lines), "xlsx": len(rows)})
    for index, (line, row) in enumerate(zip(order.lines, rows), 1):
        expected = (line.number, re.sub(r"\s+", "", line.description), line.unit, line.quantity, line.price, line.amount)
        actual = (str(row[0]), re.sub(r"\s+", "", str(row[1])), row[2], money(row[3]), money(row[4]), money(row[5]))
        for field, left, right in zip(("line", "description", "unit", "quantity", "price", "amount"), expected, actual):
            if left != right:
                differences.append(dict(row=index, field=field, pdf=str(left), xlsx=str(right)))
    return ("DIFF" if differences else "PASSED"), differences


def prepare(entries, sources, profile, prefix, batch_tag):
    by_po = {}
    for filename, source in sources:
        tokens = po_tokens(filename, profile)
        for token in tokens:
            by_po.setdefault(token, []).append((filename, source))
    plan, names, numbers = [], set(), set()
    for entry in entries:
        name, number = output_names(entry, profile, prefix, batch_tag)
        if name.lower() in names or number.lower() in numbers:
            raise ValueError("OUTPUT_COLLISION")
        names.add(name.lower())
        numbers.add(number.lower())
        plan.append((entry, name, number, by_po.get(entry.po, [])))
    return plan


def outside_items(entries, sources, profile):
    matched = {entry.po for entry in entries}
    for index, (filename, _) in enumerate(sources, 1):
        tokens = po_tokens(filename, profile)
        if not matched.intersection(tokens):
            yield dict(sort_order=10**9 + index, pdf_filename=filename,
                       po_no=tokens[0][:64] if len(tokens) == 1 else None, notes=[],
                       status="SKIPPED_NOT_IN_STATEMENT", dual_verify_status="SKIPPED")


def convert(entry, name, number, sources, template, profile, date, verify):
    result = dict(sort_order=entry.sort_order, statement_sequence=entry.sequence, po_no=entry.po,
                  invoice_no=number, statement_total=entry.amount, vessel=entry.vessel[:255],
                  dual_verify_status="SKIPPED", notes=["NO_SPLIT_AMOUNT"] if entry.sub and entry.amount is None else [])
    if not sources:
        return dict(result, status="MISSING_PDF"), None, []
    if len(sources) > 1:
        result["notes"].append("DUPLICATE_PDF")
        return dict(result, status="SKIPPED"), None, []
    filename, source = sources[0]
    result["pdf_filename"] = filename
    try:
        order = parse_pdf(source, filename, profile)
    except Exception as error:
        code = str(error) if type(error) is ValueError and str(error) in PDF_ERRORS else "PDF_PARSE"
        result["notes"].append(code)
        return dict(result, status="SKIPPED"), None, []
    data = render(template, order, date, number, profile)
    notes, total, rows = reconcile(entry, order, data, profile)
    dual_status, differences = dual_verify(source, filename, profile, rows) if verify else ("SKIPPED", [])
    if dual_status == "DIFF":
        notes.append("INDEPENDENT_DIFF")
    if "XLSX_UNSAFE" in notes:
        data = None
    result.update(pdf_total=order.total, xlsx_total=total, vessel=order.vessel[:255], line_count=len(order.lines),
                  output_filename=name if data else None, status="CHECK_REQUIRED" if notes else "OK",
                  dual_verify_status=dual_status, notes=result["notes"] + notes)
    return result, data, differences
