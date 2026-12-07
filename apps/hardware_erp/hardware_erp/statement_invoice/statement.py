"""Read bounded XLSX uploads and map every statement sequence to its PO."""

from decimal import InvalidOperation
from io import BytesIO
from pathlib import PurePosixPath
from zipfile import ZipFile
import re
import stat
import zlib

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from xml.etree.ElementTree import ParseError

from .models import Entry, money
from .profiles import po_tokens

MAX_REQUEST = 64 * 1024 * 1024
MAX_PDF = 10 * 1024 * 1024
MAX_XLSX = 12 * 1024 * 1024
MAX_PDFS = 500
MAX_EXPANDED = 200 * 1024 * 1024


def archive_entries(archive, max_entries, max_file, max_total):
    entries = archive.infolist()
    if len(entries) > max_entries or sum(entry.file_size for entry in entries) > max_total:
        raise ValueError("archive capacity exceeded")
    seen = set()
    for entry in entries:
        path = PurePosixPath(entry.filename)
        name = entry.filename.rstrip("/").casefold()
        if (path.is_absolute() or ".." in path.parts or "\\" in entry.filename or ":" in entry.filename
                or stat.S_ISLNK(entry.external_attr >> 16) or entry.flag_bits & 1
                or entry.file_size > max_file or name in seen):
            raise ValueError("invalid archive member")
        seen.add(name)
    return entries


def pdf_uploads(files):
    outputs = {}
    if not files or len(files) > MAX_PDFS:
        raise ValueError("invalid number of PDF uploads")
    if len(files) == 1 and files[0][0].lower().endswith(".zip"):
        with ZipFile(BytesIO(files[0][1])) as archive:
            inputs = []
            for entry in archive_entries(archive, MAX_PDFS * 4, MAX_PDF, MAX_EXPANDED):
                path = PurePosixPath(entry.filename)
                if not entry.is_dir() and path.suffix.lower() == ".pdf" and not any(
                    part.startswith(".") or part == "__MACOSX" for part in path.parts
                ):
                    try:
                        data = archive.read(entry)
                    except (NotImplementedError, RuntimeError, zlib.error) as error:
                        raise ValueError("invalid archive compression") from error
                    inputs.append((path.name, data))
    else:
        inputs = files
    if not 1 <= len(inputs) <= MAX_PDFS:
        raise ValueError("invalid number of PDFs")
    for name, data in inputs:
        key = name.casefold()
        if (not name.lower().endswith(".pdf") or not data or len(data) > MAX_PDF or len(name) > 180
                or re.search(r'[\\/:<>|"*?\x00-\x1f\x7f]', name) or name.startswith(".") or key in outputs):
            raise ValueError("invalid or duplicate PDF filename")
        # Keep malformed PDFs so parsing can report a skipped statement sequence.
        outputs[key] = (name, data)
    return outputs


def open_xlsx(source, **kwargs):
    if len(source) > MAX_XLSX or not source.startswith(b"PK\x03\x04"):
        raise ValueError("invalid XLSX upload")
    with ZipFile(BytesIO(source)) as archive:
        archive_entries(archive, 2000, 24 * 1024 * 1024, 64 * 1024 * 1024)
        if "xl/workbook.xml" not in archive.namelist():
            raise ValueError("missing XLSX workbook")
    try:
        return load_workbook(BytesIO(source), keep_links=False, **kwargs)
    except (InvalidFileException, ParseError, OSError) as error:
        raise ValueError("invalid workbook") from error


def parse_statement(source, profile):
    rules = profile["statementRules"]
    book = open_xlsx(source, read_only=True, data_only=True)
    try:
        sheet = book.active
        if not sheet or (sheet.max_row or 0) > 10000:
            raise ValueError("statement row limit exceeded")
        rows = list(sheet.iter_rows(min_row=1, max_row=sheet.max_row or 10001, max_col=max(rules.values()), values_only=True))
        if len(rows) > 10000:
            raise ValueError("statement row limit exceeded")
    finally:
        book.close()

    def value(row, field):
        column = rules[field]
        return row[column - 1] if column else None

    def amount(row, field):
        raw = value(row, field)
        return money(raw) if raw is not None and str(raw).strip() else None

    breakdown = {}
    for row in rows:
        pos = po_tokens(str(value(row, "breakdownPoCol") or ""), profile, "statementPoTokenPattern")
        if len(pos) != 1:
            continue
        try:
            number = amount(row, "breakdownAmountCol")
        except (ValueError, InvalidOperation):
            continue
        if number is not None:
            breakdown.setdefault(pos[0], set()).add(number)

    entries, blanks = [], []
    for row in rows:
        raw = str(value(row, "sequenceCol") or "").strip()
        if not re.fullmatch(r"[0-9]{1,7}(?:\.0+)?", raw):
            continue
        seq = int(raw.split(".")[0])
        if not 0 < seq <= 999999:
            raise ValueError("invalid statement sequence")
        text = str(value(row, "poCol") or "").strip()
        if not text:
            blanks.append(seq)
            continue
        pos = po_tokens(text, profile, "statementPoTokenPattern")
        if not pos or len(pos) > MAX_PDFS or any(len(po) > 64 for po in pos):
            raise ValueError("invalid statement PO")
        vessel = str(value(row, "vesselCol") or "").strip()
        for index, po in enumerate(pos, 1):
            matches = breakdown.get(po, set())
            single = amount(row, "amountCol") if len(pos) == 1 else next(iter(matches)) if len(matches) == 1 else None
            entries.append(Entry(seq, po, vessel, single, index if len(pos) > 1 else 0))
    if not entries or len(entries) > 5000:
        raise ValueError("invalid statement entry count")
    return sorted(entries, key=lambda entry: entry.sort_order), sorted(set(blanks))
