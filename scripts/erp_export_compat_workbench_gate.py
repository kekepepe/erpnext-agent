"""Batch 5 workbench browser E2E, template-contract readback, and zero-write gate."""

from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
from xml.etree import ElementTree
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "hardware_erp"))

from hardware_erp.export_layouts_v1 import LAYOUTS_V1
from erp_export_compat_purchase_gate import fixtures as purchase_fixtures
from erp_export_compat_sales_gate import COMPANY, fixtures as sales_fixtures, require
from erp_export_compat_stock_gate import fixtures as stock_fixtures, report as stock_report, stock_snapshot


EXPECTED_MERGES = {
    "sales_order_management": {
        "A1:P1", "B2:E2", "G2:H2", "J2:K2", "M2:P2",
        "B3:C3", "E3:F3", "H3:I3", "K3:L3", "N3:P3",
        "B4:C4", "E4:F4", "H4:I4", "K4:L4", "N4:P4",
        "B5:D5", "F5:H5", "J5:L5", "N5:P5",
    },
    "purchase_item_summary": {
        "A1:N1", "B2:D2", "F2:G2", "I2:J2", "L2:M2", "B3:D3", "F3:G3", "I3:J3",
        "A5:A6", "B5:B6", "C5:C6", "D5:D6", "E5:E6", "F5:F6", "G5:G6",
        "H5:I5", "J5:K5", "L5:M5",
    },
    "stock_movement_documents": {
        "A1:J1", "B2:D2", "F2:G2", "B3:D3", "F3:G3", "A5:A6", "B5:I5",
    },
}


def ensure_browser_user(api, key, roles):
    name = f"xcompat-b5-{key}@example.invalid"
    password = f"Xc!9-{secrets.token_urlsafe(24)}"
    role_rows = [{"role": role} for role in roles]
    if not api.get_doc("User", name):
        api.insert("User", {
            "email": name,
            "first_name": f"Export B5 {key}",
            "enabled": 1,
            "send_welcome_email": 0,
            "new_password": password,
            "user_type": "System User",
            "language": "zh",
            "roles": role_rows,
        })
    else:
        api.update("User", name, {
            "enabled": 1,
            "new_password": password,
            "language": "zh",
            "roles": role_rows,
        })
    return name, password


def verify_v1_workbook(path, layout_id, *, expected_rows=None, min_rows=0, empty=False):
    """Parse a browser-downloaded XLSX against Batch 1's v1 template contract."""
    layout = LAYOUTS_V1[layout_id]
    path = Path(path)
    require(path.is_file() and path.stat().st_size > 0, f"{path.name}: downloaded file missing or empty")

    with ZipFile(path) as archive:
        require(archive.testzip() is None, f"{path.name}: ZIP container integrity")
        book = load_workbook(path)
        try:
            require(book.sheetnames == [layout.sheet], f"{path.name}: sheet name mismatch ({book.sheetnames})")
            require(
                book.custom_doc_props["ERP Export Layout"].value == f"{layout_id}:v1",
                f"{path.name}: custom layout property mismatch",
            )
            sheet = book[layout.sheet]
            merges = {str(r) for r in sheet.merged_cells.ranges}
            require(merges == EXPECTED_MERGES[layout_id], f"{path.name}: merged regions differ")
            require(sheet.freeze_panes is None and sheet.auto_filter.ref is None, f"{path.name}: unexpected freeze/filter")

            # Title row
            title = sheet["A1"]
            require(title.value == layout.title, f"{path.name}: title mismatch ({title.value})")
            require(title.font.sz == 16 and title.font.bold and title.alignment.horizontal == "center",
                    f"{path.name}: title style mismatch")

            # Snapshot labels
            for field in layout.snapshot:
                cell = sheet[field.label_cell]
                require(cell.value == field.label, f"{path.name}: snapshot label {field.label_cell}")
                require(cell.font.sz == 12 and cell.font.bold, f"{path.name}: snapshot label style {field.label_cell}")

            # Column headers & widths
            grouped = set()
            for start, end, label in layout.groups:
                cell = sheet.cell(layout.header_row, start + 1)
                require(cell.value == label and cell.font.bold and cell.alignment.horizontal == "center"
                        and cell.fill.fgColor.rgb == "FFE7E6E6",
                        f"{path.name}: grouped header {cell.coordinate}")
                grouped.update(range(start, end + 1))

            for idx, col in enumerate(layout.columns):
                header_r = layout.header_row + (1 if idx in grouped else 0)
                cell = sheet.cell(header_r, idx + 1)
                require(cell.value == col.label, f"{path.name}: column {idx+1} header expected {col.label!r}, got {cell.value!r}")
                require(cell.font.bold and cell.alignment.horizontal == "center"
                        and cell.fill.fgColor.rgb == "FFE7E6E6" and cell.border.left.style == "thin",
                        f"{path.name}: header style at {cell.coordinate}")

            widths = {
                col: int(span.width)
                for span in sheet.column_dimensions.values()
                for col in range(span.min, span.max + 1)
            }
            expected_widths = {idx: col.width for idx, col in enumerate(layout.columns, 1)}
            require(widths == expected_widths, f"{path.name}: column widths mismatch ({widths} != {expected_widths})")

            # Row count, total row, physical dimension, trailing blank edge column
            first_data_row = layout.header_row + (2 if grouped else 1)
            end_col_letter = get_column_letter(layout.physical_columns)
            if layout.total_keys:
                # Find total row ("合计" in column A)
                total_rows = [
                    r for r in range(first_data_row, sheet.max_row + 1)
                    if sheet.cell(r, 1).value == "合计"
                ]
                require(len(total_rows) == 1, f"{path.name}: expected exactly one total row, found {total_rows}")
                total_row = total_rows[0]
                require(total_row == sheet.max_row, f"{path.name}: total row must be last row")
                data_rows = total_row - first_data_row - layout.total_gap
            else:
                # Stock movement has no total row
                for r in range(first_data_row, sheet.max_row + 1):
                    require(sheet.cell(r, 1).value != "合计", f"{path.name}: unexpected total row at row {r}")
                data_rows = max(0, sheet.max_row - first_data_row + 1)
                if empty:
                    require(sheet.max_row == first_data_row - 1, f"{path.name}: empty stock sheet max_row={sheet.max_row}")

            if empty:
                require(data_rows == 0, f"{path.name}: expected 0 rows, got {data_rows}")
                if layout_id == "sales_order_management":
                    require(sheet.calculate_dimension() == "A1:P8", f"{path.name}: empty sales dim {sheet.calculate_dimension()}")
                    require(sheet["A8"].value == "合计", f"{path.name}: sales empty total label")
                elif layout_id == "purchase_item_summary":
                    require(sheet.calculate_dimension() == "A1:N8", f"{path.name}: empty purchase dim {sheet.calculate_dimension()}")
                    require(sheet["A8"].value == "合计", f"{path.name}: purchase empty total label")
                    require(sheet["B3"].value == 0 and sheet["F3"].value == 0 and sheet["I3"].value is None,
                            f"{path.name}: purchase empty summary metrics")
                elif layout_id == "stock_movement_documents":
                    require(sheet.calculate_dimension() == "A1:J6", f"{path.name}: empty stock dim {sheet.calculate_dimension()}")
            else:
                if expected_rows is not None:
                    require(data_rows == expected_rows, f"{path.name}: expected {expected_rows} data rows, got {data_rows}")
                else:
                    require(data_rows >= min_rows, f"{path.name}: expected >= {min_rows} data rows, got {data_rows}")
                expected_end_row = (first_data_row + data_rows + layout.total_gap) if layout.total_keys else (first_data_row + data_rows - 1)
                require(
                    sheet.calculate_dimension() == f"A1:{end_col_letter}{expected_end_row}",
                    f"{path.name}: dimension {sheet.calculate_dimension()} != A1:{end_col_letter}{expected_end_row}",
                )

            # Trailing blank column check (N for purchase, J for stock)
            if layout.physical_columns > len(layout.columns):
                blank_col = layout.physical_columns
                for r in range(2, sheet.max_row + 1):
                    require(sheet.cell(r, blank_col).value is None,
                            f"{path.name}: trailing edge column {get_column_letter(blank_col)}{r} must be blank")

            # Verify date cells are Excel dates and no formulas/hyperlinks/external links
            if not empty:
                for r in range(first_data_row, first_data_row + data_rows):
                    for idx, col in enumerate(layout.columns, 1):
                        val = sheet.cell(r, idx).value
                        if val is None:
                            continue
                        if col.kind in ("date", "datetime"):
                            require(isinstance(val, datetime), f"{path.name}: {get_column_letter(idx)}{r} expected datetime")
                        elif col.kind in ("integer", "quantity", "money"):
                            require(isinstance(val, (int, float)) and not isinstance(val, bool),
                                    f"{path.name}: {get_column_letter(idx)}{r} expected numeric")
                        else:
                            require(isinstance(val, str), f"{path.name}: {get_column_letter(idx)}{r} expected string")

            ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
            xml_root = ElementTree.fromstring(archive.read("xl/worksheets/sheet1.xml"))
            require(not xml_root.findall(f".//{ns}f"), f"{path.name}: worksheet contains formulas")
            require(not xml_root.findall(f".//{ns}hyperlink"), f"{path.name}: worksheet contains hyperlinks")
            require(not any(name.startswith("xl/externalLinks/") for name in archive.namelist()),
                    f"{path.name}: worksheet contains external links")
            return {
                "file": path.name,
                "layout": f"{layout_id}:v1",
                "sheet": layout.sheet,
                "dimension": sheet.calculate_dimension(),
                "effective_columns": len(layout.columns),
                "data_rows": data_rows,
                "empty": empty,
            }
        finally:
            book.close()


def verify_native_workbook(path):
    path = Path(path)
    require(path.is_file() and path.stat().st_size > 0, f"{path.name}: native workbook missing")
    with ZipFile(path) as archive:
        require(archive.testzip() is None, f"{path.name}: native ZIP integrity")
    book = load_workbook(path)
    try:
        sheet = book.active
        require(sheet.max_row >= 2 and sheet.max_column >= 2,
                f"{path.name}: native workbook unexpectedly empty ({sheet.max_row}x{sheet.max_column})")
        # Ensure it is NOT one of our v1 compatibility sheets (proving independence)
        has_compat_prop = any(
            prop.name == "ERP Export Layout"
            for prop in getattr(getattr(book, "custom_doc_props", None), "props", [])
        )
        require(not has_compat_prop, f"{path.name}: native workbook must remain independent of compat v1 layout")
        return {
            "file": path.name,
            "sheet": sheet.title,
            "rows": sheet.max_row,
            "columns": sheet.max_column,
            "independent_from_compat_v1": True,
        }
    finally:
        book.close()


def acceptance(api, run):
    def prepare():
        # Reuse existing synthetic fixtures on the dedicated site (idempotent).
        probe = stock_report(api, {"company": COMPANY, "document_id": "XCOMPAT-B5-PROBE-NONE"})
        site_tz = probe["timezone"]

        # Ensure Desk setup_complete is enabled idempotently on the disposable isolated site
        # so real browser sessions land on /desk/hardware-workbench instead of /desk/setup-wizard.
        sys_settings = api.get_doc("System Settings", "System Settings")
        if not sys_settings.get("setup_complete"):
            updates = {"setup_complete": 1}
            if not sys_settings.get("language"):
                updates["language"] = "zh"
            if not sys_settings.get("time_zone"):
                updates["time_zone"] = site_tz
            api.update("System Settings", "System Settings", updates)
        ia = api.get_doc("Installed Applications", "Installed Applications")
        if ia and any(not row.get("is_setup_complete") for row in ia.get("installed_applications") or []):
            rows = [dict(row, is_setup_complete=1) for row in ia.get("installed_applications") or []]
            api.update("Installed Applications", "Installed Applications", {"installed_applications": rows})
        site_today_date = datetime.now(ZoneInfo(site_tz)).date()
        site_today = site_today_date.isoformat()
        early_day = (site_today_date - timedelta(days=2)).isoformat()
        sales = sales_fixtures(api)
        purchase_docs = purchase_fixtures(api)
        stock = stock_fixtures(api, site_today, early_day)
        return {
            "sales_orders": len(sales),
            "purchase_fixtures": len(purchase_docs),
            "stock_vouchers": len(stock),
            "timezone": site_tz,
        }

    run("ensure-dedicated-synthetic-fixtures", prepare)

    reader_email, reader_pwd = ensure_browser_user(api, "reader", ["Sales User"])
    noaccess_email, noaccess_pwd = ensure_browser_user(api, "noaccess", ["Support Team"])
    revocable_email, revocable_pwd = ensure_browser_user(api, "revocable", ["Sales User", "Sales Manager"])

    before = stock_snapshot(api)

    # Tiny localhost-only control hook for live mid-session export permission revocation
    hook_token = secrets.token_urlsafe(24)

    class RevokeHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.headers.get("Authorization") != f"Bearer {hook_token}":
                self.send_response(403)
                self.end_headers()
                return
            api.update("User", revocable_email, {"roles": [{"role": "Sales User"}]})
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"revoked": true}')

        def log_message(self, format, *args):
            return

    server = HTTPServer(("127.0.0.1", 0), RevokeHandler)
    server_port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    browser_result = {}
    try:
        with TemporaryDirectory(prefix=".erp-export-b5-", dir=ROOT) as tmp:
            tmp_path = Path(tmp)
            download_dir = tmp_path / "downloads"
            config_path = tmp_path / "browser-config.json"
            result_path = tmp_path / "browser-result.json"

            config_path.write_text(json.dumps({
                "base_url": api.base_url,
                "company": COMPANY,
                "download_dir": str(download_dir),
                "result_path": str(result_path),
                "admin": {"usr": "Administrator", "pwd": "admin"},
                "reader": {"usr": reader_email, "pwd": reader_pwd},
                "no_access": {"usr": noaccess_email, "pwd": noaccess_pwd},
                "revocable": {"usr": revocable_email, "pwd": revocable_pwd},
                "revoke_hook_url": f"http://127.0.0.1:{server_port}/revoke",
                "revoke_hook_token": hook_token,
            }, ensure_ascii=False), encoding="utf-8")

            def run_browser():
                proc = subprocess.run(
                    ["node", str(ROOT / "scripts" / "erp-export-compat-batch5-browser.js"), "--config", str(config_path)],
                    capture_output=True,
                    text=True,
                    timeout=240,
                    check=False,
                )
                if proc.returncode != 0:
                    raise AssertionError(f"Browser E2E exited {proc.returncode}:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}")
                browser_result.update(json.loads(result_path.read_text(encoding="utf-8")))
                return {
                    "browser": browser_result["browser_version"],
                    "downloads_captured": len(browser_result["downloads"]),
                    "console_errors_normal": len(browser_result["console_errors_normal"]),
                    "page_exceptions": len(browser_result["page_exceptions"]),
                    "scenarios": [
                        "desktop-1280x720-workbench-entries",
                        "data-tools-compat-and-native",
                        "sales-filtered-checked-empty-native",
                        "purchase-filtered-checked-empty",
                        "stock-filtered-checked-empty",
                        "bilingual-zh-en-zh",
                        "mobile-390x844-zero-overflow",
                        "read-only-no-export-403",
                        "no-access-zero-cache-leak",
                        "live-mid-session-export-revocation",
                    ],
                }

            run("real-browser-cdp-e2e", run_browser)

            def verify_sales_workbooks():
                dl = browser_result["downloads"]
                return {
                    "filtered": verify_v1_workbook(dl["sales_filtered"], "sales_order_management", min_rows=2),
                    "selected": verify_v1_workbook(dl["sales_selected"], "sales_order_management", expected_rows=2),
                    "empty": verify_v1_workbook(dl["sales_empty"], "sales_order_management", empty=True),
                    "native": verify_native_workbook(dl["native_sales"]),
                }

            def verify_purchase_workbooks():
                dl = browser_result["downloads"]
                p_info = browser_result["checks"]["purchase"]
                filtered_meta = verify_v1_workbook(dl["purchase_filtered"], "purchase_item_summary", min_rows=2)
                selected_meta = verify_v1_workbook(
                    dl["purchase_selected"],
                    "purchase_item_summary",
                    expected_rows=p_info["expected_selected_rows"],
                )
                require(selected_meta["data_rows"] < filtered_meta["data_rows"],
                        "purchase checked export narrowed the filtered dataset")
                return {
                    "filtered": filtered_meta,
                    "selected": selected_meta,
                    "empty": verify_v1_workbook(dl["purchase_empty"], "purchase_item_summary", empty=True),
                }

            def verify_stock_workbooks():
                dl = browser_result["downloads"]
                return {
                    "filtered": verify_v1_workbook(dl["stock_filtered"], "stock_movement_documents", min_rows=2),
                    "selected": verify_v1_workbook(dl["stock_selected"], "stock_movement_documents", expected_rows=2),
                    "empty": verify_v1_workbook(dl["stock_empty"], "stock_movement_documents", empty=True),
                }

            run("sales-browser-xlsx-contract-readback", verify_sales_workbooks)
            run("purchase-browser-xlsx-contract-readback", verify_purchase_workbooks)
            run("stock-browser-xlsx-contract-readback", verify_stock_workbooks)
    finally:
        server.shutdown()
        server.server_close()
        # Restore revocable user roles so dedicated site remains clean
        try:
            api.update("User", revocable_email, {"roles": [{"role": "Sales User"}, {"role": "Sales Manager"}]})
        except Exception:
            pass

    def verify_zero_writes():
        after = stock_snapshot(api)
        diffs = [dt for dt in sorted(before.keys() | after.keys()) if before.get(dt) != after.get(dt)]
        require(not diffs, f"native business/stock/ledger records changed after workbench browser exports: {diffs}")
        return {"native_doctypes_compared": sorted(after), "differences": 0}

    run("workbench-native-business-state-unchanged", verify_zero_writes)
