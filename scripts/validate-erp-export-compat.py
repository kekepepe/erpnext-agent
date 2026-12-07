#!/usr/bin/env python3
"""Validate ERP Excel compatibility layouts, reports, and isolated regressions."""

import argparse
import json
import os
import shlex
import sys
from datetime import date, datetime, timezone
from decimal import Decimal
from importlib.metadata import version
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from time import monotonic
from xml.etree import ElementTree
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "hardware_erp"))
from hardware_erp.export_xlsx import render_xlsx


PERIOD = "2026-01-01 至 2026-01-31"
SALES_FILTERS = {
    "period": PERIOD, "order_status": "全部", "generation_status": "待确认",
    "party": "=1+1", "handler": "＋合成经手人", "item": "合成商品",
    "source_order": "+12", "business_type": "普通销售", "created_by": "-7",
    "warehouse": "合成仓", "order_id": "000001", "party_tag": "@来源",
    "mark": "\t=2+2", "replenishment_batch": None, "completion_status": "全部",
    "time_type": "订单日期", "delivery_method": "自提", "collection_status": "待确认",
}
PURCHASE_FILTERS = {
    "period": PERIOD, "statistics_mode": "商品汇总", "order_status": "合成已提交",
    "completion_status": "全部", "item_count": 2, "order_count": 2,
    "order_amount": Decimal("241.55"),
}
STOCK_FILTERS = {
    "period": PERIOD, "document_type": "全部", "document_status": "已提交",
    "business_type": "全部", "reversal_filter": "待确认",
}
SALES_ROWS = [
    {
        "customer": "=1+1", "warehouse": "@合成仓", "order_id": "000001",
        "ordered_at": date(2026, 1, 5), "order_status": "合成已提交",
        "generation_status": "合成未生单", "completion_status": "合成未完成",
        "advance_amount": 0, "ordered_qty": Decimal("3.5"),
        "ordered_amount": Decimal("101.25"), "completed_qty": 0,
        "difference_qty": Decimal("3.5"),
    },
    {
        "customer": "+合成单位", "warehouse": None, "order_id": "000002",
        "ordered_at": datetime(2026, 1, 6, 14, 25, 39), "order_status": "合成已提交",
        "receivable_amount": 0, "collection_status": "合成已收款",
        "advance_amount": Decimal("20.50"), "ordered_qty": 2,
        "ordered_amount": Decimal("61.35"), "completed_qty": 2,
        "completed_amount": Decimal("61.35"), "difference_qty": 0, "difference_amount": 0,
    },
]
PURCHASE_ROWS = [
    {
        "row_number": 1, "item_name": "合成螺栓", "uom": "件", "specification": "0012",
        "model": "=1+5", "brand": "https://example.invalid/fixture", "ordered_qty": 20,
        "ordered_amount": Decimal("220.50"), "received_qty": 8,
        "received_amount": Decimal("88.20"), "difference_qty": 12,
        "difference_amount": Decimal("132.30"),
    },
    {
        "row_number": 2, "item_name": "合成垫片", "uom": "件", "specification": "-10",
        "model": "+004", "ordered_qty": 5, "ordered_amount": Decimal("21.05"),
        "received_qty": 0, "received_amount": 0,
        "difference_qty": 5, "difference_amount": Decimal("21.05"),
    },
]
STOCK_ROWS = [
    {
        "row_number": 1, "document_id": "000009", "created_at": datetime(2026, 1, 7, 12, 34, 56),
        "document_status": "已提交", "document_type": "库存盘点调整",
        "business_type": "价值调整", "warehouse": "合成仓", "quantity": 0,
    },
    {
        "row_number": 2, "document_id": "000010", "created_at": datetime(2026, 1, 8, 0, 0, 0),
        "document_status": "已提交", "document_type": "采购入库",
        "business_type": "合成入库", "warehouse": "合成仓", "party": "-合成单位",
        "quantity": Decimal("4.25"),
    },
]
SALES_TOTAL = {
    "advance_amount": Decimal("20.50"), "ordered_qty": Decimal("5.5"),
    "ordered_amount": Decimal("162.60"), "completed_qty": 2,
}
PURCHASE_TOTAL = {
    "ordered_qty": 25, "ordered_amount": Decimal("241.55"),
    "received_qty": 8, "received_amount": Decimal("88.20"),
    "difference_qty": 17, "difference_amount": Decimal("153.35"),
}


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def check_sheet(sheet, archive, case, empty):
    expected_end = case["empty_end"] if empty else case["end"]
    require(sheet.calculate_dimension() == expected_end, "physical worksheet dimensions")
    expect = {"A1": case["title"], **case["snapshot_cells"]}
    for row, headers in case["headers"].items():
        expect.update({f"{get_column_letter(col)}{row}": value
                       for col, value in enumerate(headers, 1) if value is not None})
    if not empty:
        for row, values in enumerate(case["body_cells"], max(case["headers"]) + 1):
            expect.update({f"{get_column_letter(col)}{row}": value
                           for col, value in enumerate(values, 1) if value is not None})
    expect.update(case["empty_totals"] if empty else case["total_cells"])
    cells = {cell.coordinate: cell.value for row in sheet.iter_rows() for cell in row
             if cell.value is not None}
    require(cells == expect, "title, snapshot, headers, body or total positions/values differ: "
            + str(sorted(key for key in cells.keys() | expect.keys() if cells.get(key) != expect.get(key))))
    merges = {str(item) for item in sheet.merged_cells.ranges}
    require(merges == set(case["merges"].split()), "merged regions differ")
    require(sheet.freeze_panes is None and sheet.auto_filter.ref is None, "unexpected view controls")

    title = sheet["A1"]
    require(title.font.sz == 16 and title.font.bold and title.alignment.horizontal == "center", "title style")
    for address in case["labels"].split():
        require(sheet[address].font.sz == 12 and sheet[address].font.bold, f"{address}: snapshot label style")
    for row, headers in case["headers"].items():
        for col, label in enumerate(headers, 1):
            if label is not None:
                cell = sheet.cell(row, col)
                require(cell.alignment.horizontal == "center" and cell.font.bold
                        and cell.fill.fgColor.rgb == "FFE7E6E6" and cell.border.left.style == "thin",
                        f"{cell.coordinate}: header style")
    widths = {col: int(span.width) for span in sheet.column_dimensions.values()
              for col in range(span.min, span.max + 1)}
    require(widths == dict(enumerate(case["widths"], 1)), "column widths")
    if not empty:
        first = sheet.cell(max(case["headers"]) + 1, 1)
        require(first.font.sz == 11 and first.border.left.style == "thin", "body style")
    for address, expected in expect.items():
        cell = sheet[address]
        if isinstance(expected, str):
            require(cell.data_type == "s" and cell.hyperlink is None, f"{address}: not plain text")
        elif isinstance(expected, datetime):
            require(cell.data_type == "d" and cell.number_format == case["dates"][address], f"{address}: date style")
        else:
            require(cell.data_type == "n", f"{address}: not numeric")
    if not empty:
        for address in case["money"].split():
            require(sheet[address].number_format == "#,##0.00", f"{address}: amount precision")
        for address in case["blanks"].split():
            require(sheet[address].value is None, f"{address}: expected blank")
        for address, total in case["total_cells"].items():
            if isinstance(total, str):
                continue
            column = sheet[address].column
            first = max(case["headers"]) + 1
            values = (sheet.cell(row, column).value for row in range(first, first + len(case["body_cells"])))
            require(sum(Decimal(str(value)) for value in values) == Decimal(str(total)),
                    f"{address}: synthetic total cannot be recomputed from numeric cells")

    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    root = ElementTree.fromstring(archive.read("xl/worksheets/sheet1.xml"))
    require(not root.findall(f".//{ns}f"), "worksheet contains formulas")
    require(not root.findall(f".//{ns}hyperlink"), "worksheet contains hyperlinks")
    require(not any(name.startswith("xl/externalLinks/") for name in archive.namelist()), "external links")
    for raw_cell in root.iter(f"{ns}c"):
        if raw_cell.attrib["r"] in case["dates"] and not empty:
            require(raw_cell.attrib.get("t", "n") == "n" and raw_cell.find(f"{ns}v") is not None,
                    f"{raw_cell.attrib['r']}: underlying date must be an Excel serial")


CASES = {
    "sales_order_management": {
        "sheet": "sheet1", "title": "销售订单管理", "end": "A1:P10", "empty_end": "A1:P8",
        "merges": "A1:P1 B2:E2 G2:H2 J2:K2 M2:P2 B3:C3 E3:F3 H3:I3 K3:L3 N3:P3 "
                  "B4:C4 E4:F4 H4:I4 K4:L4 N4:P4 B5:D5 F5:H5 J5:L5 N5:P5",
        "labels": "A2 F2 I2 L2 A3 D3 G3 J3 M3 A4 D4 G4 J4 M4 A5 E5 I5 M5",
        "snapshot_cells": dict([
            ("A2", "时间范围"), ("B2", PERIOD), ("F2", "订单状态"), ("G2", "全部"),
            ("I2", "生单状态"), ("J2", "待确认"), ("L2", "往来单位"), ("M2", "=1+1"),
            ("A3", "经手人"), ("B3", "＋合成经手人"), ("D3", "商品"), ("E3", "合成商品"),
            ("G3", "来源单号"), ("H3", "+12"), ("J3", "业务类型"), ("K3", "普通销售"),
            ("M3", "制单人"), ("N3", "-7"), ("A4", "仓库"), ("B4", "合成仓"),
            ("D4", "单号"), ("E4", "000001"), ("G4", "往来单位标签"), ("H4", "@来源"),
            ("J4", "标记"), ("K4", "\t=2+2"), ("M4", "补货批次"),
            ("A5", "完成状态"), ("B5", "全部"), ("E5", "时间类型"), ("F5", "订单日期"),
            ("I5", "交货方式"), ("J5", "自提"), ("M5", "收款状态"), ("N5", "待确认"),
        ]),
        "headers": {7: "购买单位 仓库 订单编号 订单时间 订单状态 生单状态 完成状态 待收款金额 收款状态 "
                       "预收款金额 订货数量 订货金额 完成数量 完成金额 差异数量 差异金额".split()},
        "widths": [12, 12, 12, 20, 12, 12, 12, 15, 12, 15, 15, 15, 15, 15, 15, 15],
        "body_cells": [
            ["=1+1", "@合成仓", "000001", datetime(2026, 1, 5), "合成已提交",
             "合成未生单", "合成未完成", None, None, 0, 3.5, 101.25, 0, None, 3.5, None],
            ["+合成单位", None, "000002", datetime(2026, 1, 6, 14, 25, 39), "合成已提交",
             None, None, 0, "合成已收款", 20.5, 2, 61.35, 2, 61.35, 0, 0],
        ],
        "total_cells": {"A10": "合计", "J10": 20.5, "K10": 5.5, "L10": 162.6, "M10": 2},
        "empty_totals": {"A8": "合计"},
        "dates": {"D8": "yyyy-mm-dd", "D9": "yyyy-mm-dd hh:mm:ss"},
        "money": "H8 J8 L8 N8 P8 H9 J9 L9 N9 P9 H10 J10 L10 N10",
        "blanks": "H8 N8 P8 H10 N10 O10 P10",
        "rows": SALES_ROWS, "snapshot": SALES_FILTERS, "totals": SALES_TOTAL,
    },
    "purchase_item_summary": {
        "sheet": "Sheet0", "title": "采购订单统计－商品汇总", "end": "A1:N10", "empty_end": "A1:N8",
        "merges": "A1:N1 B2:D2 F2:G2 I2:J2 L2:M2 B3:D3 F3:G3 I3:J3 "
                  "A5:A6 B5:B6 C5:C6 D5:D6 E5:E6 F5:F6 G5:G6 H5:I5 J5:K5 L5:M5",
        "labels": "A2 E2 H2 K2 A3 E3 H3",
        "snapshot_cells": dict([
            ("A2", "时间范围"), ("B2", PERIOD), ("E2", "统计方式"), ("F2", "商品汇总"),
            ("H2", "订单状态"), ("I2", "合成已提交"), ("K2", "完成状态"), ("L2", "全部"),
            ("A3", "订单商品数"), ("B3", 2), ("E3", "订单笔数"), ("F3", 2),
            ("H3", "订单总金额"), ("I3", 241.55),
        ]),
        "headers": {
            5: ["行号", "图片", "商品名称", "单位", "规格", "型号", "品牌", "订货", None, "入库", None, "差异"],
            6: [None] * 7 + ["数量", "金额", "数量", "金额", "数量", "金额"],
        },
        "widths": [12, 26, 12, 12, 12, 12, 12, 15, 15, 15, 15, 15, 15],
        "body_cells": [
            [1, None, "合成螺栓", "件", "0012", "=1+5", "https://example.invalid/fixture",
             20, 220.5, 8, 88.2, 12, 132.3],
            [2, None, "合成垫片", "件", "-10", "+004", None, 5, 21.05, 0, 0, 5, 21.05],
        ],
        "total_cells": {"A10": "合计", "H10": 25, "I10": 241.55, "J10": 8, "K10": 88.2, "L10": 17, "M10": 153.35},
        "empty_totals": {"A8": "合计"},
        "dates": {}, "money": "I3 I7 K7 M7 I8 K8 M8 I10 K10 M10",
        "blanks": "B7 B8 A9 N2 N5 N6 N7 N10",
        "rows": PURCHASE_ROWS, "snapshot": PURCHASE_FILTERS, "totals": PURCHASE_TOTAL,
    },
    "stock_movement_documents": {
        "sheet": "Sheet0", "title": "库存变动单据查询", "end": "A1:J8", "empty_end": "A1:J6",
        "merges": "A1:J1 B2:D2 F2:G2 B3:D3 F3:G3 A5:A6 B5:I5",
        "labels": "A2 E2 H2 A3 E3",
        "snapshot_cells": dict([
            ("A2", "时间范围"), ("B2", PERIOD), ("E2", "单据类型"), ("F2", "全部"),
            ("H2", "单据状态"), ("I2", "已提交"), ("A3", "业务类型"), ("B3", "全部"),
            ("E3", "红冲过滤"), ("F3", "待确认"),
        ]),
        "headers": {5: ["行号", "主表信息"], 6: [None, *"单据编号 录单时间 单据状态 单据类型 业务类型 仓库 往来单位 数量".split()]},
        "widths": [12, 12, 20, 12, 12, 12, 12, 12, 15],
        "body_cells": [
            [1, "000009", datetime(2026, 1, 7, 12, 34, 56), "已提交", "库存盘点调整", "价值调整", "合成仓", None, 0],
            [2, "000010", datetime(2026, 1, 8), "已提交", "采购入库", "合成入库", "合成仓", "-合成单位", 4.25],
        ],
        "total_cells": {}, "empty_totals": {},
        "dates": {"C7": "yyyy-mm-dd hh:mm:ss", "C8": "yyyy-mm-dd hh:mm:ss"}, "money": "",
        "blanks": "H7 J2 J5 J6 J7 J8",
        "rows": STOCK_ROWS, "snapshot": STOCK_FILTERS, "totals": {},
    },
}


def check_workbook(path, layout_id, case, empty):
    snapshot = dict(case["snapshot"])
    expected = case
    if empty and layout_id == "purchase_item_summary":
        snapshot.update(item_count=0, order_count=0, order_amount=None)
        expected = {**case, "snapshot_cells": {**case["snapshot_cells"], "B3": 0, "F3": 0}}
        expected["snapshot_cells"].pop("I3")
    path.write_bytes(render_xlsx(layout_id, iter([] if empty else case["rows"]),
                                 snapshot=snapshot, totals=None if empty else case["totals"]))
    with ZipFile(path) as archive:
        require(archive.testzip() is None, "XLSX container integrity")
        book = load_workbook(path)
        try:
            require(book.sheetnames == [case["sheet"]], "worksheet name and count")
            require(book.custom_doc_props["ERP Export Layout"].value == f"{layout_id}:v1", "layout version")
            check_sheet(book[case["sheet"]], archive, expected, empty)
        finally:
            book.close()
    return {"file": path.name, "sheet": case["sheet"], "dimension": case["empty_end" if empty else "end"],
            "effective_columns": len(case["widths"]), "empty": empty}


def check_rejections():
    invalid = (
        ({"rows": [{"order_id": 1}]}, TypeError),
        ({"rows": [{"receivable_amount": "=1+1"}]}, TypeError),
        ({"rows": [{"ordered_qty": True}]}, TypeError),
        ({"rows": [{"ordered_qty": Decimal("NaN")}]}, ValueError),
        ({"rows": [{"ordered_qty": 10 ** 400}]}, ValueError),
        ({"rows": [{"ordered_at": "2026-01-01"}]}, TypeError),
        ({"rows": [{"ordered_at": datetime(2026, 1, 1, tzinfo=timezone.utc)}]}, ValueError),
        ({"rows": [{"ordered_at": date(1899, 12, 31)}]}, ValueError),
        ({"rows": [{"order_id": "A" * 32768}]}, ValueError),
        ({"rows": [{"unrecognized": 1}]}, ValueError),
        ({"snapshot": {"unrecognized": "值"}}, ValueError),
        ({"totals": {"difference_amount": 1}}, ValueError),
        ({"version": 2}, ValueError),
    )
    for kwargs, error in invalid:
        try:
            render_xlsx("sales_order_management", **({"rows": [], **kwargs}))
        except error:
            continue
        raise AssertionError(f"accepted input expected to raise {error.__name__}: {list(kwargs)}")
    return {"rejected_inputs": len(invalid)}


def write_evidence(path, evidence):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        json.dump(evidence, file, ensure_ascii=False, indent=2)
        file.write("\n")
    os.replace(file.name, path)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--batch", required=True, type=int, choices=[1, 2, 3, 4, 5, 6])
    cli.add_argument("--evidence", type=Path)
    cli.add_argument("--workbook-dir", type=Path, help="Keep independently synthesized fixture workbooks for review.")
    args = cli.parse_args()
    begin = monotonic()
    exit_code = 1
    checks = []
    evidence = {
        "batch": args.batch, "layout_version": 1, "started_at": datetime.now(timezone.utc).isoformat(),
        "environment": {"python": sys.version.split()[0],
                        **{name: version(name) for name in ("XlsxWriter", "openpyxl")}},
        "checks": checks,
        "coverage_limits": [
            "Standalone synthetic rows and filter snapshots only. No ERP service, database, business writes or source workbook access.",
            "Image slot stays blank. Financial, tax, quantity aggregation and status definitions belong to later batches.",
            "Snapshot cell addresses and leaves in the grouped headers are v1 conventions based on the documented structure.",
            "Compatibility workbooks were reopened with openpyxl. Microsoft Excel and live ERP downloads are outside this gate.",
        ],
    }

    def run(name, check, *parameters):
        result = {"name": name, "exit_code": 1}
        checks.append(result)
        result.update(check(*parameters), exit_code=0)
        print(f"PASS {name}")
        return result

    try:
        if args.batch == 1:
            with TemporaryDirectory(prefix=".erp-export-compat-", dir=ROOT) as temporary:
                output = args.workbook_dir or Path(temporary)
                output.mkdir(parents=True, exist_ok=True)
                for layout_id, case in CASES.items():
                    for suffix, empty in (("populated", False), ("empty", True)):
                        run(f"{layout_id}-{suffix}", check_workbook,
                            output / f"{layout_id}-{suffix}.xlsx", layout_id, case, empty)
                run("invalid-input-rejections", check_rejections)
        else:
            from erp_export_compat_sales_gate import run_native_gate
            if args.batch == 2:
                run_native_gate(run, evidence)
            elif args.batch == 3:
                from erp_export_compat_purchase_gate import acceptance
                run_native_gate(run, evidence, acceptance)
            elif args.batch == 4:
                from erp_export_compat_stock_gate import acceptance
                run_native_gate(run, evidence, acceptance)
            elif args.batch == 5:
                from erp_export_compat_workbench_gate import acceptance
                run_native_gate(run, evidence, acceptance)
            else:
                from erp_export_compat_joint_gate import acceptance
                run_native_gate(run, evidence, lambda api, r: acceptance(api, r, evidence))
        exit_code = 0
    except (AssertionError, OSError, RuntimeError, TypeError, ValueError) as error:
        evidence["failure"] = f"{type(error).__name__}: {str(error).splitlines()[0].split(': {', 1)[0]}"
        print(f"FAIL {checks[-1]['name'] if checks else 'setup'}: {error}", file=sys.stderr)
    finally:
        argv = [sys.executable, *sys.argv]
        if "compose_project" in evidence["environment"]:
            argv.insert(0, f"ERP_EXPORT_COMPOSE_PROJECT={evidence['environment']['compose_project']}")
        evidence["gate"] = {
            "command": shlex.join(argv), "exit_code": exit_code,
            "duration_seconds": round(monotonic() - begin, 3),
        }
        evidence["finished_at"] = datetime.now(timezone.utc).isoformat()
        if args.evidence:
            write_evidence(args.evidence, evidence)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
