"""Offline statement conversion tests using generated workbooks and PDFs."""

import copy
import json
import shutil
import sys
import unittest
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
from unittest.mock import Mock, patch

from openpyxl import Workbook, load_workbook
from openpyxl.drawing.image import Image
from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, TwoCellAnchor
from openpyxl.styles import Border, Font, PatternFill, Side
from PIL import Image as Pixels

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "hardware_erp"))

from hardware_erp.patches import update_statement_invoice_po_patterns
from hardware_erp.statement_invoice.models import money
from hardware_erp.statement_invoice.pdf_parser import parse_pdf
from hardware_erp.statement_invoice.profiles import DEFAULT, normalize_po, output_names, validate_profile
from hardware_erp.statement_invoice.statement import MAX_PDF, open_xlsx, parse_statement, pdf_uploads
from hardware_erp.statement_invoice.validator import convert, dual_verify, outside_items, prepare
from hardware_erp.statement_invoice.xlsx_renderer import row_height

HEADERS = ["序号", "产品", "单位", "数量", "单价", "金额"]
VESSEL = "Synthetic Vessel"
POS = [f"syn-{number:07d}-1" for number in range(1, 9)]


def workbook_bytes(book):
    output = BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()


def statement_bytes(*, duplicate=False):
    book = Workbook()
    sheet = book.active
    for row in (
        [1, POS[0].upper(), VESSEL, None, "9072.00"],
        [2, f"_{POS[1].removesuffix('-1')} / {POS[2]}", VESSEL, None, "40.00"],
        [3, POS[3], "Synthetic Alternate", None, "99.99"],
        [4, POS[4], VESSEL, None, "18.00"],
        [5, POS[5], VESSEL, None, "18.00"],
        [6, None],
    ):
        sheet.append(row)
    if duplicate:
        sheet.append([7, POS[0], VESSEL, None, "9072.00"])
    for row, po, amount in ((10, POS[2], "18.00"), (11, POS[1], "18.00")):
        sheet.cell(row, 12, po)
        sheet.cell(row, 13, amount)
    return workbook_bytes(book)


def template_bytes():
    book = Workbook()
    sheet = book.active
    for column, header in enumerate(HEADERS, 1):
        sheet.cell(11, column, header)
    for col in range(1, 7):
        sheet.cell(12, col).font = Font(bold=True)
        sheet.cell(12, col).fill = PatternFill("solid", fgColor="DAEAFA")
        sheet.cell(12, col).border = Border(bottom=Side(style="thin"))
    sheet["E13"] = "合计："
    sheet["F13"] = 0
    sheet["A16"] = "Synthetic Signature"
    sheet.merge_cells("A16:B16")
    png = BytesIO()
    Pixels.new("RGB", (12, 8), "teal").save(png, format="PNG")
    png.seek(0)
    image = Image(png)
    image.anchor = TwoCellAnchor(_from=AnchorMarker(col=4, row=16), to=AnchorMarker(col=5, row=18))
    sheet.add_image(image)
    return workbook_bytes(book)


def pdf_bytes(po, *, large=False, amount=None, currency=None, total=None, fallback=False, two_lines=False):
    """Build a single page containing positioned, machine-readable synthetic words."""
    quantity = "1,008.00" if large else "2.00"
    amount = amount or ("9,072.00" if large else "18.00")
    total = total or ("36.00" if two_lines else amount)
    currency = currency or total
    words = [
        (24, 725, f"Purchase order: {po}"),
        (24, 680, f"Reference code: {POS[-1].removesuffix('-1')}"),
        (24, 705, "Customer name: Synthetic   Vessel Delivery address: Synthetic Place"),
        (26, 630, "1.00"), (205, 630, "Synthetic fastener"),
        (367 if large else 381, 630, quantity), (414, 630, "EA"),
        (455, 630, "10.00"), (488, 630, "-10%"), (540, 630, amount),
        (60, 615, "Note:"), (205, 615, "Pack marked TYPE A"), (467, 615, "lot note"),
        (205, 602, "Keep dry"),
    ]
    if two_lines:
        words += [(25, 580, "2.00"), (205, 580, "Synthetic washer"), (380, 580, "2.00"),
                  (415, 580, "EA"), (455, 580, "9.00"), (540, 580, "18.00")]
    words += [(450, 555, f"{'Document sum' if fallback else 'Total'} {total}"),
              (450, 540, f"{'Currency sum' if fallback else 'Amount CNY'} {currency}"),
              (205, 525, "Time of delivery: 14 days"), (205, 32, "Footer ignored")]
    content = b"\n".join(f"BT /F1 9 Tf 1 0 0 1 {x} {y} Tm ({value}) Tj ET".encode() for x, y, value in words)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 620 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
    ]
    result = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(result))
        result.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    start = len(result)
    result.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        result.extend(f"{offset:010d} 00000 n \n".encode())
    result.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode())
    return bytes(result)


def zip_bytes(files):
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for filename, data in files:
            archive.writestr(filename, data)
    return output.getvalue()


def initial_pdfs():
    return [(f"fixture_{po}.pdf", data) for po, data in (
        (POS[0], pdf_bytes(POS[0], large=True)), (POS[1], pdf_bytes(POS[1])),
        (POS[2], pdf_bytes(POS[2])), (POS[3], pdf_bytes(POS[3], amount="18.01", currency="18.02")),
        (POS[4], b"synthetic malformed PDF"), (POS[6], pdf_bytes(POS[6])),
    )]


class StatementInvoiceTests(unittest.TestCase):
    def setUp(self):
        self.profile = copy.deepcopy(DEFAULT)

    def test_revision_split_and_repeat(self):
        entries, blank = parse_statement(statement_bytes(duplicate=True), self.profile)
        self.assertEqual(blank, [6])
        self.assertEqual(entries[0].po, normalize_po(POS[0], self.profile))
        self.assertEqual(entries[-1].po, entries[0].po)
        self.assertEqual(normalize_po(entries[0].po + "-2", self.profile), entries[0].po + "-2")
        self.profile["stripBaseRevisionSuffix"] = ""
        self.assertEqual(normalize_po(POS[0], self.profile), POS[0])
        for index, entry in enumerate(entries[1:3], 1):
            self.assertEqual(entry.amount, Decimal("18.00"))
            self.assertEqual(entry.sort_order, 2000 + index)
            self.assertEqual(output_names(entry, self.profile, "209901", "01"),
                             (f"01--2-{index:02d}.xlsx", f"209901002-{index:02d}"))
        self.profile["statementRules"]["breakdownAmountCol"] = 0
        parsed, _ = parse_statement(statement_bytes(), self.profile)
        self.assertIsNone(parsed[1].amount)

    def test_coverage_excludes_outside_pdfs_and_keeps_revisions(self):
        entries, _ = parse_statement(statement_bytes(), self.profile)
        revision = POS[0].removesuffix("-1") + "-2"
        sources = initial_pdfs() + [(f"{revision}.pdf", pdf_bytes(revision))]
        outside = list(outside_items(entries, sources, self.profile))
        self.assertEqual([item["po_no"] for item in outside], [normalize_po(POS[6], self.profile), revision])
        self.assertTrue(all(item["status"] == "SKIPPED_NOT_IN_STATEMENT" and "output_filename" not in item
                            for item in outside))
        self.assertEqual(len(prepare(entries, sources, self.profile, "209901", "01")[0][3]), 1)

    def test_underscore_filename_and_revisionless_reference(self):
        entries, _ = parse_statement(statement_bytes(), self.profile)
        filename = f"fixture_{POS[1].upper()}.pdf"
        source = pdf_bytes(POS[1])
        plan = prepare(entries, [(filename, source)], validate_profile(self.profile), "209901", "01")
        self.assertEqual(plan[1][3], [(filename, source)])
        self.assertEqual(list(outside_items(entries, [(filename, source)], self.profile)), [])
        order = parse_pdf(source, filename, self.profile)
        self.assertEqual(order.po, entries[1].po)
        self.assertIn("Pack marked TYPE A lot note", order.lines[0].description)
        self.assertNotIn("Note:", order.lines[0].description)

    def test_default_pattern_migration_preserves_custom_profile_settings(self):
        migration = update_statement_invoice_po_patterns
        legacy = copy.deepcopy(self.profile)
        legacy.update(poPattern=migration.LEGACY_PATTERN, statementPoTokenPattern=migration.LEGACY_PATTERN)
        legacy["pdfRules"]["footerMarginPt"] = 52
        db = Mock()
        with patch.dict(sys.modules, {"frappe": Mock(db=db)}):
            db.sql.return_value = [(json.dumps(legacy),)]
            migration.execute()
            update = json.loads(db.sql.call_args.args[1][0])
            self.assertEqual(update["poPattern"], self.profile["poPattern"])
            self.assertEqual(update["statementPoTokenPattern"], self.profile["statementPoTokenPattern"])
            self.assertEqual(update["pdfRules"]["footerMarginPt"], 52)
            self.assertEqual(db.sql.call_count, 2)

            db.sql.reset_mock()
            legacy["poPattern"] = r"sample-[0-9]+-[0-9]+"
            db.sql.return_value = [(json.dumps(legacy),)]
            migration.execute()
            self.assertEqual(db.sql.call_count, 1)

    def test_fallback_and_coordinates(self):
        self.profile["pdfRules"]["skipLinePrefixes"].extend(["DOCUMENT SUM", "CURRENCY SUM"])
        order = parse_pdf(pdf_bytes(POS[0], large=True, fallback=True), f"{POS[0]}.pdf", self.profile)
        self.assertEqual(order.total, Decimal("9072.00"))
        self.assertEqual(order.lines[0].quantity, Decimal("1008.00"))
        self.assertEqual(order.lines[0].discount, Decimal("0.10"))
        self.assertEqual(order.lines[0].description, "Synthetic fastener\nPack marked TYPE A lot note\nKeep dry\nDiscount: -10%")
        self.assertEqual(order.vessel, VESSEL)
        with self.assertRaisesRegex(ValueError, "PO_MISMATCH"):
            parse_pdf(pdf_bytes(POS[1]), f"{POS[0]}.pdf", self.profile)

    def test_render_reconcile_and_image_anchors(self):
        entries, _ = parse_statement(statement_bytes(), self.profile)
        plan = prepare(entries, initial_pdfs(), self.profile, "209901", "01")
        output = [convert(*item, template_bytes(), self.profile, "20990115", False) for item in plan]
        self.assertEqual([item[0]["status"] for item in output],
                         ["OK", "OK", "OK", "CHECK_REQUIRED", "SKIPPED", "MISSING_PDF"])
        result, content, _ = output[0]
        self.assertEqual(result["xlsx_total"], money("9072"))
        self.assertEqual(output[4][0]["invoice_no"], "209901004")
        self.assertEqual(output[3][0]["notes"], ["PDF_TOTAL", "STATEMENT_TOTAL", "VESSEL_MISMATCH", "LINE_ARITHMETIC"])
        self.assertEqual(output[3][0]["xlsx_total"], money("18.01"))
        with BytesIO(content) as stream:
            book = load_workbook(stream)
            sheet = book.active
            self.assertEqual(sheet["F8"].value, "209901001")
            self.assertEqual(sheet["F9"].value, entries[0].po)
            self.assertEqual([cell.value for cell in sheet[11]], HEADERS)
            self.assertEqual((sheet["C12"].value, sheet["C12"].data_type), ("EA", "s"))
            self.assertEqual((sheet["D12"].value, sheet["D12"].data_type), (1008, "n"))
            self.assertEqual([cell.coordinate for row in sheet for cell in row if cell.value == "合计："], ["E14"])
            self.assertEqual(sheet["F14"].value, 9072)
            self.assertLess(14, sheet._images[0].anchor._from.row + 1)
            self.assertEqual((sheet._images[0].anchor._from.row, sheet._images[0].anchor.to.row), (17, 19))
            self.assertTrue(sheet.sheet_properties.pageSetUpPr.fitToPage)
            self.assertTrue(sheet["B12"].alignment.wrap_text)
            self.assertEqual(sheet["F12"].number_format, "#,##0.00")
            self.assertFalse(any(cell.data_type in ("f", "e") for row in sheet for cell in row))
            book.close()
        self.assertGreater(row_height("合成测试" * 4, 10), row_height("abcd" * 4, 10))

    def test_style_replication_and_formula_detection(self):
        entry = parse_statement(statement_bytes(), self.profile)[0][1]
        invoice = pdf_bytes(POS[1], two_lines=True)
        result, data, _ = convert(entry, "test.xlsx", "1", [(f"fixture_{POS[1]}.pdf", invoice)],
                                  template_bytes(), self.profile, "20990115", False)
        book = load_workbook(BytesIO(data))
        sheet = book.active
        self.assertEqual(sheet["B12"]._style, sheet["B13"]._style)
        self.assertEqual(sheet["A18"].value, "Synthetic Signature")
        self.assertEqual([cell.coordinate for row in sheet for cell in row if cell.value == "合计："], ["E15"])
        self.assertEqual(sheet["F15"].value, 36)
        self.assertEqual(sheet._images[0].anchor.to.row, 20)
        self.assertEqual(result["status"], "CHECK_REQUIRED")
        book.close()
        template = load_workbook(BytesIO(template_bytes()))
        template.active["A1"] = "=1+1"
        result, data, _ = convert(entry, "test.xlsx", "1", [(f"fixture_{POS[1]}.pdf", invoice)],
                                  workbook_bytes(template), self.profile, "20990115", False)
        self.assertIn("XLSX_UNSAFE", result["notes"])
        self.assertIsNone(data)

    def test_output_collision_and_profile_validation(self):
        self.assertEqual(validate_profile(self.profile), self.profile)
        entries = parse_statement(statement_bytes(), self.profile)[0]
        self.profile["namingRules"]["filePattern"] = "same.xlsx"
        with self.assertRaisesRegex(ValueError, "OUTPUT_COLLISION"):
            prepare(entries, [], self.profile, "209901", "01")
        self.profile["namingRules"]["filePattern"] = "{seq.__class__}.xlsx"
        with self.assertRaises(ValueError):
            validate_profile(self.profile)

    @unittest.skipUnless(shutil.which("pdftotext"), "Poppler unavailable")
    def test_poppler_independent_reconciliation(self):
        entries = parse_statement(statement_bytes(), self.profile)[0]
        items = prepare(entries, initial_pdfs(), self.profile, "209901", "01")
        result, _, differences = convert(*items[0], template_bytes(), self.profile, "20990115", True)
        self.assertEqual((result["dual_verify_status"], differences), ("PASSED", []))
        source = pdf_bytes(POS[0], large=True)
        status, findings = dual_verify(source, f"{POS[0]}.pdf", self.profile,
                                       [("1.00", "unexpected", "EA", 1008, 10, 9072)])
        self.assertEqual(status, "DIFF")
        self.assertEqual(findings[0]["field"], "description")

    def test_poppler_optional(self):
        with patch("hardware_erp.statement_invoice.validator.shutil.which", return_value=None):
            self.assertEqual(dual_verify(b"", "test.pdf", self.profile, []), ("SKIPPED", []))

    def test_archives(self):
        original = initial_pdfs()[0]
        files = [("nested/" + original[0], original[1]), ("__MACOSX/hidden.pdf", b"x"), (".hidden.pdf", b"x")]
        self.assertEqual(list(pdf_uploads([("orders.zip", zip_bytes(files))]).values()), [original])
        for name in ("../escape.pdf", "/absolute.pdf", "nested/../../escape.pdf", "nested\\escape.pdf"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                pdf_uploads([("orders.zip", zip_bytes([(name, b"x")]))])
        with self.assertRaises(ValueError):
            pdf_uploads([("orders.zip", zip_bytes([("oversize.pdf", b"0" * (MAX_PDF + 1))]))])
        with patch("hardware_erp.statement_invoice.statement.MAX_EXPANDED", 5), self.assertRaises(ValueError):
            pdf_uploads([("orders.zip", zip_bytes([("a.pdf", b"abc"), ("b.pdf", b"abc")]))])
        with self.assertRaises(ValueError):
            pdf_uploads([("orders.zip", zip_bytes([original, ("nested/" + original[0], original[1])]))])
        with self.assertRaises(ValueError):
            open_xlsx(zip_bytes([("arbitrary.txt", b"not a workbook")]))

    def test_decimal_rounding(self):
        self.assertEqual(money("1,001.005"), Decimal("1001.01"))
        self.assertEqual(money("-0.005"), Decimal("-0.01"))
        for invalid in ("NaN", "Infinity", "1e100"):
            with self.assertRaises(ValueError):
                money(invalid)


if __name__ == "__main__":
    unittest.main()
