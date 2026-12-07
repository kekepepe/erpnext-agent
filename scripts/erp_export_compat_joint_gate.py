"""Batch 6 joint end-to-end verification, regression suite, and isolation gate."""

from datetime import datetime, timedelta
from decimal import Decimal
from io import BytesIO
import hashlib
import json
import os
from pathlib import Path
from runpy import run_path
import secrets
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request
from zoneinfo import ZoneInfo

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "hardware_erp"))

from hardware_erp.export_layouts_v1 import LAYOUTS_V1
from erp_export_compat_purchase_gate import (
    HAMMER,
    ORDER as PO_DOCTYPE,
    ROUTE as PURCHASE_ROUTE,
    SCREW,
    SUPPLIER,
    delete,
    fixtures as purchase_fixtures,
)
from erp_export_compat_sales_gate import (
    COMPANY,
    CUSTOMER,
    MAIN,
    OTHER,
    ROUTE as SALES_ROUTE,
    ERPNextAPI,
    fixtures as sales_fixtures,
    login,
    request,
    require,
)
from erp_export_compat_stock_gate import (
    ROUTE as STOCK_ROUTE,
    VAL_ITEM,
    fixtures as stock_fixtures,
    report as stock_report,
)
from erp_export_compat_workbench_gate import verify_native_workbook, verify_v1_workbook


PREVIEW_PROJECTS = ("erp_expansion_b1_cf0dc74807c0", "phase0")

OPTIONS_ROUTE = "/api/business/v1/reports/export-compat-options"
NATIVE_EXPORT_PATH = "/api/method/frappe.core.doctype.data_import.data_import.download_template"

NATIVE_SNAPSHOT_TYPES = (
    "Sales Order", "Purchase Order", "Purchase Receipt", "Delivery Note", "Stock Entry",
    "Stock Reconciliation", "Sales Invoice", "Purchase Invoice", "Bin", "Stock Ledger Entry",
    "GL Entry", "Payment Entry", "Payment Ledger Entry", "Advance Payment Ledger Entry", "Journal Entry",
)


def snapshot_business_records(api):
    """Snapshot native records through REST across the entire disposable site."""
    snapshot = {}
    for doctype in NATIVE_SNAPSHOT_TYPES:
        rows = api.list_docs(doctype, ["*"], [], limit=1000)
        require(len(rows) < 1000, f"snapshot exceeded synthetic bound for {doctype}")
        snapshot[doctype] = sorted(rows, key=lambda row: row["name"])
    return snapshot


EXPECTED_SALES_HEADERS = [
    "购买单位", "仓库", "订单编号", "订单时间", "订单状态", "生单状态", "完成状态",
    "待收款金额", "收款状态", "预收款金额", "订货数量", "订货金额", "完成数量",
    "完成金额", "差异数量", "差异金额",
]
EXPECTED_PURCHASE_TOP_HEADERS = [
    "行号", "图片", "商品名称", "单位", "规格", "型号", "品牌",
    "订货", None, "入库", None, "差异", None,
]
EXPECTED_PURCHASE_SUB_HEADERS = [
    None, None, None, None, None, None, None,
    "数量", "金额", "数量", "金额", "数量", "金额",
]
EXPECTED_STOCK_TOP_HEADERS = ["行号", "主表信息"]
EXPECTED_STOCK_SUB_HEADERS = [
    None, "单据编号", "录单时间", "单据状态", "单据类型", "业务类型", "仓库", "往来单位", "数量",
]


def ensure_joint_user(api, key, roles):
    name = f"xcompat-b6-{key}@example.invalid"
    password = f"Xc!9-{secrets.token_urlsafe(24)}"
    role_rows = [{"role": role} for role in roles]
    if not api.get_doc("User", name):
        api.insert("User", {
            "email": name,
            "first_name": f"Export B6 {key}",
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
    return login(api.base_url, name, password), name


def fetch_options(api, status=200):
    try:
        with api.opener.open(Request(api.base_url + OPTIONS_ROUTE), timeout=30) as response:
            require(response.status == status, f"options expected HTTP {status}, got {response.status}")
            require(response.getheader("Cache-Control") == "no-store", "options missing no-store")
            return json.load(response)["data"]
    except HTTPError as error:
        if error.code != status:
            raise RuntimeError(f"options HTTP {error.code}: {error.read().decode()}") from error
        return json.load(error)["error"]


def request_native_export(api, doctype, doc_name, fields, *, expect_status=200,
                          filters=None, item_fields=()):
    export_fields = {doctype: fields}
    if item_fields:
        export_fields["items"] = list(item_fields)
    query = urlencode({
        "doctype": doctype,
        "export_fields": json.dumps(export_fields),
        "export_records": "by_filter",
        "export_filters": json.dumps({"name": doc_name, **(filters or {})}),
        "file_type": "Excel",
    })
    url = api.base_url + NATIVE_EXPORT_PATH + "?" + query
    try:
        with api.opener.open(url, timeout=30) as response:
            raw = response.read()
            require(response.status == expect_status, f"native {doctype} expected {expect_status}, got {response.status}")
            return raw
    except HTTPError as error:
        if isinstance(expect_status, tuple):
            require(error.code in expect_status, f"native {doctype} expected {expect_status}, got {error.code}")
        else:
            require(error.code == expect_status, f"native {doctype} expected {expect_status}, got {error.code}")
        return None


def verify_download(api, path, layout_id, route, query, **expected):
    data = request(api, query, route=route)
    path.write_bytes(request(api, query, route=route, download=True))
    metadata = verify_v1_workbook(path, layout_id, **expected)
    require(metadata["data_rows"] == len(data["rows"]), f"{path.name}: XLSX and JSON row counts differ")
    layout = LAYOUTS_V1[layout_id]

    def assert_cell(cell, value, kind):
        if value is None or value == "":
            matched = cell.value is None
        elif kind == "date":
            matched = cell.value.date().isoformat() == value[:10]
        elif kind == "datetime":
            # Excel readback rounds to milliseconds.
            matched = abs(cell.value - datetime.fromisoformat(value)) <= timedelta(milliseconds=1)
        elif kind in ("integer", "quantity", "money"):
            matched = Decimal(str(cell.value)) == Decimal(str(float(value)))
        else:
            matched = cell.value == value
        require(matched, f"{path.name}: workbook and authorized JSON differ at {cell.coordinate}")

    book = load_workbook(path)
    try:
        sheet = book.active
        for field in layout.snapshot:
            assert_cell(sheet[field.value_range.split(":")[0]], data["snapshot"].get(field.key), field.kind)
        first_data_row = layout.header_row + (2 if layout.groups else 1)
        for row_number, row in enumerate(data["rows"], first_data_row):
            for index, column in enumerate(layout.columns, 1):
                value = None if column.key == "image" else row.get(column.key)
                assert_cell(sheet.cell(row_number, index), value, column.kind)
        if layout.total_keys:
            for index, column in enumerate(layout.columns[1:], 2):
                assert_cell(sheet.cell(sheet.max_row, index), data["totals"].get(column.key), column.kind)
    finally:
        book.close()
    return {**metadata, "rows_snapshot_and_totals_match_authorized_json": True}


def native_rows(api, doctype, doc_id, **kwargs):
    book = load_workbook(BytesIO(request_native_export(api, doctype, doc_id, ["name"], **kwargs)))
    try:
        return list(book.active.iter_rows(min_row=2, values_only=True))
    finally:
        book.close()


def capture_host_isolation_snapshot(dedicated_project):
    """Read-only fingerprint of non-target Docker containers and sibling git worktrees."""
    names = subprocess.run(
        ["docker", "ps", "-a", "--format", "{{.Names}}"],
        check=True, text=True, capture_output=True, timeout=30,
    ).stdout.splitlines()
    other_names = sorted(name for name in names if not name.startswith(f"{dedicated_project}-"))
    inspection_format = (
        "{{.Name}}\t{{.Id}}\t{{.Image}}\t{{.State.Status}}\t{{.State.StartedAt}}"
        "\t{{.RestartCount}}\t{{json .HostConfig.PortBindings}}"
    )
    inventory = subprocess.run(
        ["docker", "inspect", "--format", inspection_format, *other_names],
        check=True, text=True, capture_output=True, timeout=30,
    ).stdout.splitlines() if other_names else []
    identity = {}
    lifecycle = {}
    for line in inventory:
        name, container_id, image, state, started_at, restarts, ports = line.lstrip("/").split("\t")
        identity[name] = (container_id, image, ports)
        lifecycle[name] = (state, started_at, restarts)
    preview = {
        name: runtime for name, runtime in lifecycle.items()
        if name.startswith(tuple(f"{project}-" for project in PREVIEW_PROJECTS))
    }
    require(all(
        any(name.startswith(f"{project}-frontend-") and state[0] == "running"
            for name, state in preview.items())
        for project in PREVIEW_PROJECTS
    ), "expected active expansion and Phase 0 previews")

    wt_proc = subprocess.run(
        ["git", "worktree", "list", "--porcelain"],
        cwd=ROOT,
        check=True,
        text=True,
        capture_output=True,
        timeout=15,
    )
    sibling_worktrees = {}
    current_wt = None
    for line in wt_proc.stdout.splitlines():
        if line.startswith("worktree "):
            current_wt = line.split(" ", 1)[1].strip()
        elif line == "" and current_wt:
            current_wt = None
        if current_wt and Path(current_wt).resolve() != ROOT.resolve() and current_wt not in sibling_worktrees:
            wt_path = Path(current_wt)
            if wt_path.is_dir():
                head = subprocess.run(
                    ["git", "-C", str(wt_path), "rev-parse", "HEAD"],
                    check=True,
                    text=True,
                    capture_output=True,
                    timeout=15,
                ).stdout.strip()
                st = subprocess.run(
                    ["git", "--no-optional-locks", "-C", str(wt_path), "status", "--porcelain", "--untracked-files=all"],
                    check=True,
                    text=True,
                    capture_output=True,
                    timeout=15,
                ).stdout
                sibling_worktrees[wt_path.name] = {
                    "head": head,
                    "status_sha256": hashlib.sha256(st.encode("utf-8")).hexdigest(),
                    "dirty_count": len([row for row in st.splitlines() if row.strip()]),
                }

    return {
        "other_container_count": len(inventory),
        "other_containers_sha256": hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest(),
        "other_container_lifecycle": lifecycle,
        "preview_lifecycle": preview,
        "preview_running": sum(state[0] == "running" for state in preview.values()),
        "sibling_worktrees": sibling_worktrees,
    }


def run_cmd(argv, *, timeout=300):
    return subprocess.run(
        argv,
        cwd=ROOT,
        check=False,
        text=True,
        capture_output=True,
        timeout=timeout,
    )

def validate_isolated_w6(api, denied_api, posting_date):
    for role in ("R1库存经办", "R1库存复核"):
        if not api.get_doc("Role", role):
            api.insert("Role", {"role_name": role, "desk_access": 1})
    stock_api, stock_name = ensure_joint_user(api, "w6stock", ["Stock User", "Accounts User", "R1库存经办"])
    reviewer_api, _ = ensure_joint_user(api, "w6reviewer", ["Stock User", "R1库存复核"])
    permission_filters = [["user", "=", stock_name], ["allow", "=", "Warehouse"]]
    require(not api.list_docs("User Permission", ["name"], permission_filters),
            "W6 stock actor must start without temporary warehouse permissions")
    scope = {"user": stock_name, "allow": "Warehouse", "apply_to_all_doctypes": 1}
    access = {
        "company": COMPANY, "warehouses": [MAIN, OTHER],
        "users": {"stock": {"email": stock_name}},
    }
    baseline = {"supplier": SUPPLIER, "customer": CUSTOMER, "item": {"item_code": HAMMER}}
    validate_adapter = run_path(str(ROOT / "scripts/phase0-validate-w6-adapter.py"))["validate_adapter"]
    try:
        for warehouse in (MAIN, OTHER):
            api.insert("User Permission", {**scope, "for_value": warehouse})
        result = validate_adapter(
            api, stock_api, reviewer_api, denied_api, access, baseline,
            posting_date=posting_date, workflow_state=None,
        )
        require(result == {"warehouse_scope_checked": True, "drafts_checked": 2},
                "W6 regression missed the warehouse scope or draft scenarios")
    finally:
        for permission in api.list_docs("User Permission", ["name"], permission_filters):
            delete(api, "User Permission", permission["name"])
    return {
        "validator": "scripts/phase0-validate-w6-adapter.py::validate_adapter",
        "site_profile": "P0 synthetic company without R1 workflows",
        "warehouse_scope_checked": True,
        "drafts_checked": 2,
        "checks": [
            "guest-401", "missing-csrf", "denied-role-403-and-reviewer-read-only",
            "native-uom-validation", "create-read-update-idempotency-and-stale-revision",
            "zero-stock-ledger-and-gl", "cross-user-404", "warehouse-scope-403",
            "w6-entry-csrf", "admin-view-preset-edit-and-field-lock-enforcement",
        ],
    }

def acceptance(api, run, evidence):
    project = os.environ["ERP_EXPORT_COMPOSE_PROJECT"]

    evidence["coverage_limits"] = [
        "Dedicated loopback Compose site (erp_export_compat_43a1de79d9e6) and synthetic fixtures only; main workspace, sibling expansion worktree, and existing running preview containers were verified untouched.",
        "Formal business/finance sign-off remains pending for Sales generation status, receivable amount, collection status, completed amount, difference amount; Purchase formal received/difference amounts; and Stock legacy red-ink reversal & accounting success status. All unconfirmed columns remain blank with explicit UI and workbook disclosures.",
        "Unavailable/unconfirmed Sales snapshot filters (9 fields) remain disclosed as unavailable/pending rather than pretending to filter.",
        "The existing live W6 assertions use P0 synthetic actors and fixtures on the isolated site. The R1 approval workflow is absent from this site and its state is outside this live regression.",
        "Non-target container IDs, images and port bindings are compared host-wide. Start times, restart counts and states are compared for the active expansion and Phase 0 previews. Older disposable projects can restart independently and their lifecycle drift is recorded.",
        "Native Excel follows Frappe parent-document list permissions. The evidence records native child-row visibility separately from the compatibility reports' warehouse-scoped data.",
        "All compatibility and native XLSX downloads were verified via openpyxl and XML inspection; desktop Microsoft Excel GUI rendering is outside this automated gate.",
        "Current changes remain uncommitted and unpushed in the dedicated export-compat worktree per instructions.",
    ]

    # 0. Capture host isolation baseline before any work
    host_before = {}

    def capture_baseline():
        snap = capture_host_isolation_snapshot(project)
        host_before.update(snap)
        # Confirm base compose and localization files remain clean in export-compat
        diff_proc = run_cmd([
            "git", "diff", "--exit-code", "--",
            "phase0/localization", "phase0/compose.yaml",
            "phase0/compose.zh.yaml", "phase0/compose.workbench.yaml",
            "phase0/runtime/frappe.conf.template",
        ])
        require(diff_proc.returncode == 0, "base compose/localization files unexpectedly modified")
        return {
            "other_container_count": snap["other_container_count"],
            "active_preview_containers_tracked": snap["preview_running"],
            "sibling_worktrees_tracked": sorted(snap["sibling_worktrees"].keys()),
            "base_compose_and_localization_clean": True,
        }

    run("host-isolation-baseline", capture_baseline)

    # 1. Ensure synthetic fixtures & Batch 6 test users
    fixtures_state = {}

    def prepare_fixtures():
        probe = stock_report(api, {"company": COMPANY, "document_id": "XCOMPAT-B6-PROBE-NONE"})
        site_tz = probe["timezone"]
        site_today_date = datetime.now(ZoneInfo(site_tz)).date()
        site_today = site_today_date.isoformat()
        early_day = (site_today_date - timedelta(days=2)).isoformat()

        sales = sales_fixtures(api)
        po_tuple = purchase_fixtures(api)
        purchase = {
            "a": po_tuple[0],
            "b": po_tuple[1],
            "foreign": po_tuple[2],
            "cancelled": po_tuple[3],
            "cross": po_tuple[4],
        }
        stock = stock_fixtures(api, site_today, early_day)
        fixtures_state.update({
            "sales": sales,
            "purchase": purchase,
            "stock": stock,
            "timezone": site_tz,
            "site_today": site_today,
        })
        return {
            "sales_orders": len(sales),
            "purchase_fixtures": len(po_tuple),
            "stock_vouchers": len(stock),
            "timezone": site_tz,
        }

    run("ensure-dedicated-synthetic-fixtures", prepare_fixtures)

    authorized_api, authorized_name = ensure_joint_user(
        api,
        "authorized",
        ["Sales User", "Sales Manager", "Purchase User", "Purchase Manager", "Stock User", "Stock Manager", "Accounts User"],
    )
    readonly_api, _ = ensure_joint_user(api, "readonly", ["Sales User", "Purchase User", "Stock User"])
    denied_api, _ = ensure_joint_user(api, "denied", ["Support Team"])
    revocable_api, revocable_name = ensure_joint_user(
        api,
        "revocable",
        ["Sales User", "Sales Manager", "Purchase User", "Stock User", "Stock Manager"],
    )
    guest_api = ERPNextAPI(api.base_url)

    # Capture the site-wide native snapshot before export and role checks.
    before_export_snapshot = snapshot_business_records(api)

    # 2. Joint Authorization Matrix across all 3 compat exports + native exports
    def joint_authorization_matrix():
        sales_split = fixtures_state["sales"]["split"]["name"]
        sales_cross = fixtures_state["sales"]["cross"]["name"]
        po_a = fixtures_state["purchase"]["a"]["name"]
        po_cross = fixtures_state["purchase"]["cross"]["name"]
        se_issue = fixtures_state["stock"]["se_issue"]["name"]
        se_receipt = fixtures_state["stock"]["se_receipt"]["name"]
        se_transfer = fixtures_state["stock"]["se_transfer"]["name"]

        sales_q = {"company": COMPANY, "order_id": sales_split}
        purchase_q = {"company": COMPANY, "order_id": po_a}
        stock_q = {"company": COMPANY, "document_type": "stock_entry", "document_id": se_issue}

        # 2a. Guest -> 401 on options & all 3 compat JSON/XLSX, denied on native Excel
        fetch_options(guest_api, status=401)
        for route, q in ((SALES_ROUTE, sales_q), (PURCHASE_ROUTE, purchase_q), (STOCK_ROUTE, stock_q)):
            request(guest_api, q, route=route, status=401)
            request(guest_api, q, route=route, download=True, status=401)
        for dt, doc_id, fields in (
            ("Sales Order", sales_split, ["name", "customer"]),
            (PO_DOCTYPE, po_a, ["name", "supplier"]),
            ("Stock Entry", se_issue, ["name", "stock_entry_type"]),
        ):
            request_native_export(guest_api, dt, doc_id, fields, expect_status=(401, 403))

        # 2b. Denied role (Support Team) -> can_read=False/can_export=False, 403 on all 3 JSON/XLSX & native
        denied_opts = fetch_options(denied_api, status=200)
        for rep_id in ("sales_order_management", "purchase_item_summary", "stock_movement_documents"):
            rep = denied_opts["reports"][rep_id]
            require(not rep["can_read"] and not rep["can_export"], f"denied user must not access {rep_id}")
        for route, q in ((SALES_ROUTE, sales_q), (PURCHASE_ROUTE, purchase_q), (STOCK_ROUTE, stock_q)):
            request(denied_api, q, route=route, status=403)
            request(denied_api, q, route=route, download=True, status=403)
        for dt, doc_id, fields in (
            ("Sales Order", sales_split, ["name", "customer"]),
            (PO_DOCTYPE, po_a, ["name", "supplier"]),
            ("Stock Entry", se_issue, ["name", "stock_entry_type"]),
        ):
            request_native_export(denied_api, dt, doc_id, fields, expect_status=403)

        # 2c. Read-only without export (Sales User + Purchase User + Stock User)
        ro_opts = fetch_options(readonly_api, status=200)
        for rep_id in ("sales_order_management", "purchase_item_summary", "stock_movement_documents"):
            rep = ro_opts["reports"][rep_id]
            require(rep["can_read"] and not rep["can_export"], f"readonly user should have read-only on {rep_id}")
        for route, q in ((SALES_ROUTE, sales_q), (PURCHASE_ROUTE, purchase_q), (STOCK_ROUTE, stock_q)):
            data = request(readonly_api, q, route=route, status=200)
            require(len(data["rows"]) >= 1, f"readonly user should read {route}")
            request(readonly_api, q, route=route, download=True, status=403)
        for dt, doc_id, fields in (
            ("Sales Order", sales_split, ["name", "customer"]),
            (PO_DOCTYPE, po_a, ["name", "supplier"]),
            ("Stock Entry", se_issue, ["name", "stock_entry_type"]),
        ):
            request_native_export(readonly_api, dt, doc_id, fields, expect_status=403)

        # 2d. Authorized normal operator + cross-warehouse/company escalation + live mid-session revocation
        require(not api.list_docs("Custom DocPerm", ["name"], [["parent", "=", PO_DOCTYPE]]),
                "PO Custom DocPerm starts clean")
        native_exports_verified = []
        native_scope = {}
        try:
            # Grant PO export to Purchase Manager & Purchase User transiently for normal non-admin export verification
            api.call("frappe.core.page.permission_manager.permission_manager.update", {
                "doctype": PO_DOCTYPE, "role": "Purchase Manager", "permlevel": 0, "ptype": "export", "value": 1,
            })
            api.call("frappe.core.page.permission_manager.permission_manager.update", {
                "doctype": PO_DOCTYPE, "role": "Purchase User", "permlevel": 0, "ptype": "export", "value": 1,
            })

            auth_opts = fetch_options(authorized_api, status=200)
            for rep_id in ("sales_order_management", "purchase_item_summary", "stock_movement_documents"):
                rep = auth_opts["reports"][rep_id]
                require(rep["can_read"] and rep["can_export"], f"authorized user should export {rep_id}")

            for route, q in ((SALES_ROUTE, sales_q), (PURCHASE_ROUTE, purchase_q), (STOCK_ROUTE, stock_q)):
                raw = request(authorized_api, q, route=route, download=True, status=200)
                require(raw.startswith(b"PK"), f"authorized compat download valid zip for {route}")

            # Verify native Excel exports for authorized normal operator across all 3 domains
            with TemporaryDirectory(prefix=".erp-export-b6-native-", dir=ROOT) as tmp:
                tmp_path = Path(tmp)
                for key, dt, doc_id, fields in (
                    ("sales_order", "Sales Order", sales_split, ["name", "customer"]),
                    ("purchase_order", PO_DOCTYPE, po_a, ["name", "supplier"]),
                    ("stock_entry", "Stock Entry", se_issue, ["name", "stock_entry_type"]),
                ):
                    raw_native = request_native_export(authorized_api, dt, doc_id, fields, expect_status=200)
                    out_file = tmp_path / f"native-{key}.xlsx"
                    out_file.write_bytes(raw_native)
                    meta = verify_native_workbook(out_file)
                    book = load_workbook(out_file)
                    try:
                        require(any(doc_id in cells for cells in book.active.values),
                                f"native {dt} Excel missing {doc_id}")
                    finally:
                        book.close()
                    native_exports_verified.append({"doctype": dt, **meta})

            # Cross-company boundary -> 403 across all 3 compat JSON & XLSX
            for route in (SALES_ROUTE, PURCHASE_ROUTE, STOCK_ROUTE):
                bad_q = {"company": "XCOMPAT inaccessible company"}
                request(authorized_api, bad_q, route=route, status=403)
                request(authorized_api, bad_q, route=route, download=True, status=403)

            for dt, doc_id in (("Sales Order", sales_split), (PO_DOCTYPE, po_a), ("Stock Entry", se_issue)):
                rows = native_rows(authorized_api, dt, doc_id, filters={"company": bad_q["company"]})
                require(not any(any(row) for row in rows), f"native {dt} returned rows outside company filter")

            # Restrict the existing session to MAIN via native User Permission.
            wh_grant = api.insert("User Permission", {
                "user": authorized_name,
                "allow": "Warehouse",
                "for_value": MAIN,
                "apply_to_all_doctypes": 1,
            })
            try:
                for route, extra in (
                    (SALES_ROUTE, {"order_id": sales_cross}),
                    (PURCHASE_ROUTE, {"order_id": po_cross}),
                    (STOCK_ROUTE, {"document_type": "stock_entry"}),
                ):
                    request(authorized_api, {"company": COMPANY, "warehouse": OTHER, **extra}, route=route, status=403)
                    request(authorized_api, {"company": COMPANY, "warehouse": OTHER, **extra}, route=route, download=True, status=403)

                # Unfiltered cross-warehouse rows must never leak OTHER warehouse quantities/amounts/docs
                scoped_so = request(authorized_api, {"company": COMPANY, "order_id": sales_cross}, route=SALES_ROUTE)["rows"]
                require(not scoped_so or (Decimal(scoped_so[0]["ordered_qty"]) == 2 and scoped_so[0]["ordered_amount"] is None),
                        "sales cross-warehouse leakage")
                scoped_po = request(authorized_api, {"company": COMPANY, "order_id": po_cross}, route=PURCHASE_ROUTE)["rows"]
                require(not scoped_po or (len(scoped_po) == 1 and Decimal(scoped_po[0]["ordered_qty"]) == 4
                        and Decimal(scoped_po[0]["ordered_amount"]) == 8),
                        f"purchase cross-warehouse leakage: {scoped_po}")
                scoped_st = request(authorized_api, {"company": COMPANY, "document_type": "stock_entry"}, route=STOCK_ROUTE)["rows"]
                st_ids = {row["document_id"] for row in scoped_st}
                require(se_issue in st_ids and se_receipt not in st_ids and se_transfer not in st_ids,
                        "stock cross-warehouse leakage in JSON")
                st_xlsx = load_workbook(BytesIO(request(
                    authorized_api, {"company": COMPANY, "document_type": "stock_entry"}, route=STOCK_ROUTE, download=True,
                )))
                try:
                    xlsx_ids = {st_xlsx.active.cell(r, 2).value for r in range(7, st_xlsx.active.max_row + 1)}
                    require(se_issue in xlsx_ids and se_receipt not in xlsx_ids and se_transfer not in xlsx_ids,
                            "stock cross-warehouse leakage in XLSX")
                finally:
                    st_xlsx.close()
                for dt, doc_id, warehouses in (
                    ("Sales Order", sales_cross, ("warehouse",)),
                    (PO_DOCTYPE, po_cross, ("warehouse",)),
                    ("Stock Entry", se_receipt, ("s_warehouse", "t_warehouse")),
                ):
                    visible = authorized_api.list_docs(dt, ["name"], [["name", "=", doc_id]])
                    rows = native_rows(authorized_api, dt, doc_id, item_fields=warehouses)
                    has_doc = any(row[0] == doc_id for row in rows)
                    require(has_doc == bool(visible), f"native {dt} differs from native parent list scope")
                    native_scope[dt] = {
                        "matches_native_parent_list": True,
                        "parent_visible": has_doc,
                        "contains_other_warehouse_child": any(OTHER in row[1:] for row in rows),
                    }
            finally:
                delete(api, "User Permission", wh_grant["name"])

            # Live mid-session revocation on revocable_api (starts able to export all 3, then revoked mid-session)
            rev_opts_before = fetch_options(revocable_api, status=200)
            for rep_id in ("sales_order_management", "purchase_item_summary", "stock_movement_documents"):
                require(rev_opts_before["reports"][rep_id]["can_export"], f"revocable user before revoke: {rep_id}")
            for route, q in ((SALES_ROUTE, sales_q), (PURCHASE_ROUTE, purchase_q), (STOCK_ROUTE, stock_q)):
                require(request(revocable_api, q, route=route, download=True, status=200).startswith(b"PK"),
                        f"revocable download before revoke: {route}")

            for dt, doc_id in (("Sales Order", sales_split), (PO_DOCTYPE, po_a), ("Stock Entry", se_issue)):
                rows = native_rows(revocable_api, dt, doc_id)
                require(any(row[0] == doc_id for row in rows), f"native {dt} missing before live revocation")

            # Revoke export roles & PO Custom DocPerm live while session stays active
            api.update("User", revocable_name, {
                "roles": [{"role": "Sales User"}, {"role": "Purchase User"}, {"role": "Stock User"}],
            })
        finally:
            api.call("frappe.core.page.permission_manager.permission_manager.reset", {"doctype": PO_DOCTYPE})

        try:
            rev_opts_after = fetch_options(revocable_api, status=200)
            for rep_id in ("sales_order_management", "purchase_item_summary", "stock_movement_documents"):
                rep = rev_opts_after["reports"][rep_id]
                require(rep["can_read"] and not rep["can_export"], f"revocable user still had export after revoke: {rep_id}")
            for route, q in ((SALES_ROUTE, sales_q), (PURCHASE_ROUTE, purchase_q), (STOCK_ROUTE, stock_q)):
                request(revocable_api, q, route=route, download=True, status=403)
            for dt, doc_id, fields in (
                ("Sales Order", sales_split, ["name", "customer"]),
                (PO_DOCTYPE, po_a, ["name", "supplier"]),
                ("Stock Entry", se_issue, ["name", "stock_entry_type"]),
            ):
                request_native_export(revocable_api, dt, doc_id, fields, expect_status=403)
        finally:
            api.update("User", revocable_name, {
                "roles": [
                    {"role": "Sales User"}, {"role": "Sales Manager"},
                    {"role": "Purchase User"}, {"role": "Stock User"}, {"role": "Stock Manager"},
                ],
            })

        return {
            "profiles_verified": [
                "guest-401-all-compat-and-native-denied",
                "denied-role-403-all-compat-and-native",
                "readonly-no-export-200-json-403-xlsx-and-native",
                "authorized-normal-operator-200-all-compat-and-native",
                "outside-company-403-all-compat-and-no-native-filter-matches",
                "cross-warehouse-live-isolation-json-and-xlsx",
                "live-mid-session-export-revocation-all-3-and-native",
            ],
            "native_exports_verified": native_exports_verified,
            "native_warehouse_scope": native_scope,
        }

    run("joint-authorization-matrix", joint_authorization_matrix)

    # 3. Exhaustive column-by-column structure, merged headers, filter snapshot, totals/empty, scope verification
    def three_workbooks_structure_reverification():
        sales_split = fixtures_state["sales"]["split"]["name"]
        sales_full = fixtures_state["sales"]["full"]["name"]
        po_a = fixtures_state["purchase"]["a"]["name"]
        po_b = fixtures_state["purchase"]["b"]["name"]
        se_transfer = fixtures_state["stock"]["se_transfer"]["name"]
        sr_value = fixtures_state["stock"]["sr_value"]["name"]

        summary = {}
        with TemporaryDirectory(prefix=".erp-export-b6-xlsx-", dir=ROOT) as tmp:
            tmp_path = Path(tmp)

            # --- 3a. Sales Order Management (16 cols A-P) ---
            so_filtered_path = tmp_path / "sales-filtered.xlsx"
            so_filtered_meta = verify_download(api, so_filtered_path, "sales_order_management", SALES_ROUTE, {
                "company": COMPANY, "party": CUSTOMER,
            }, min_rows=4)

            book = load_workbook(so_filtered_path)
            try:
                ws = book["sheet1"]
                actual_headers = [ws.cell(7, c).value for c in range(1, 17)]
                require(actual_headers == EXPECTED_SALES_HEADERS, f"sales headers mismatch: {actual_headers}")
                require(ws["G2"].value == "全部" and ws["M2"].value == CUSTOMER, "sales snapshot values mismatch")
                require(ws["A6"].comment and "待确认" in ws["A6"].comment.text, "sales pending disclosure comment missing")
                total_row = ws.max_row
                require(ws.cell(total_row, 1).value == "合计", "sales total row label")
                for r in range(8, total_row):
                    for pending_col in ("F", "H", "I", "N", "P"):
                        require(ws[f"{pending_col}{r}"].value is None, f"sales formal pending {pending_col}{r} must be blank")
                for pending_tot in ("H", "N", "O", "P"):
                    require(ws[f"{pending_tot}{total_row}"].value is None, f"sales pending total {pending_tot} must be blank")
                # Check subset with uniform unit & currency for exact numeric totals recomputation
            finally:
                book.close()

            so_selected_path = tmp_path / "sales-selected.xlsx"
            so_selected_meta = verify_download(api, so_selected_path, "sales_order_management", SALES_ROUTE, {
                "company": COMPANY, "order_ids": f"{sales_split},{sales_full}",
            }, expected_rows=2)
            book = load_workbook(so_selected_path)
            try:
                ws = book["sheet1"]
                for col_letter in ("J", "K", "L", "M"):
                    col_idx = ws[f"{col_letter}1"].column
                    body_sum = sum(Decimal(str(ws.cell(r, col_idx).value)) for r in (8, 9))
                    tot_val = Decimal(str(ws.cell(10, col_idx).value))
                    require(body_sum == tot_val, f"sales total {col_letter} mismatch: {body_sum} != {tot_val}")
            finally:
                book.close()

            so_empty_path = tmp_path / "sales-empty.xlsx"
            so_empty_meta = verify_download(api, so_empty_path, "sales_order_management", SALES_ROUTE, {
                "company": COMPANY, "order_id": "XCOMPAT-B6-NONEXISTENT-999",
            }, empty=True)

            summary["sales_order_management"] = {
                "columns": 16,
                "headers_exact": True,
                "filtered": so_filtered_meta,
                "selected": so_selected_meta,
                "empty": so_empty_meta,
            }

            # --- 3b. Purchase Item Summary (13 effective cols A-M + blank N) ---
            po_filtered_path = tmp_path / "purchase-filtered.xlsx"
            po_filtered_meta = verify_download(api, po_filtered_path, "purchase_item_summary", PURCHASE_ROUTE, {
                "company": COMPANY, "supplier": SUPPLIER, "currency": "CNY", "order_status": "submitted",
            }, min_rows=2)
            book = load_workbook(po_filtered_path)
            try:
                ws = book["Sheet0"]
                top_h = [ws.cell(5, c).value for c in range(1, 14)]
                sub_h = [ws.cell(6, c).value for c in range(1, 14)]
                require(top_h == EXPECTED_PURCHASE_TOP_HEADERS, f"purchase top headers mismatch: {top_h}")
                require(sub_h == EXPECTED_PURCHASE_SUB_HEADERS, f"purchase sub headers mismatch: {sub_h}")
                require(ws["F2"].value == "商品／库存单位／交易币种" and ws["I2"].value == "已提交",
                        f"purchase snapshot values mismatch: F2={ws['F2'].value!r}, I2={ws['I2'].value!r}")
                data_rows = po_filtered_meta["data_rows"]
                require(ws["B3"].value == data_rows and ws["F3"].value >= 2,
                        f"purchase item/order summary count mismatch: B3={ws['B3'].value!r}, F3={ws['F3'].value!r}")
                total_row = ws.max_row
                gap_row = total_row - 1
                require(all(ws.cell(gap_row, c).value is None for c in range(1, 15)), "purchase gap row must be blank")
                for r in range(7, 7 + data_rows):
                    require(ws[f"K{r}"].value is None and ws[f"M{r}"].value is None,
                            f"purchase formal pending K{r}/M{r} must be blank")
                require(ws[f"K{total_row}"].value is None and ws[f"M{total_row}"].value is None,
                        "purchase formal pending total K/M must be blank")
                for col_letter in ("H", "I", "J", "L"):
                    col_idx = ws[f"{col_letter}1"].column
                    body_sum = sum(Decimal(str(ws.cell(r, col_idx).value)) for r in range(7, 7 + data_rows))
                    tot_val = Decimal(str(ws.cell(total_row, col_idx).value))
                    require(body_sum == tot_val, f"purchase total {col_letter} mismatch: {body_sum} != {tot_val}")
                require(Decimal(str(ws["I3"].value)) == Decimal(str(ws[f"I{total_row}"].value)),
                        "purchase snapshot total amount I3 must equal total row I")
            finally:
                book.close()

            po_selected_path = tmp_path / "purchase-selected.xlsx"
            po_selected_meta = verify_download(api, po_selected_path, "purchase_item_summary", PURCHASE_ROUTE, {
                "company": COMPANY, "supplier": SUPPLIER, "currency": "CNY", "items": SCREW,
            }, expected_rows=1)

            po_empty_path = tmp_path / "purchase-empty.xlsx"
            po_empty_meta = verify_download(api, po_empty_path, "purchase_item_summary", PURCHASE_ROUTE, {
                "company": COMPANY, "order_id": "XCOMPAT-B6-NONEXISTENT-999",
            }, empty=True)

            summary["purchase_item_summary"] = {
                "effective_columns": 13,
                "trailing_blank_column": "N",
                "headers_exact": True,
                "filtered": po_filtered_meta,
                "selected": po_selected_meta,
                "empty": po_empty_meta,
            }

            # --- 3c. Stock Movement Documents (9 effective cols A-I + blank J, no total row) ---
            st_filtered_path = tmp_path / "stock-filtered.xlsx"
            st_filtered_meta = verify_download(api, st_filtered_path, "stock_movement_documents", STOCK_ROUTE, {
                "company": COMPANY,
            }, min_rows=10)
            book = load_workbook(st_filtered_path)
            try:
                ws = book["Sheet0"]
                require([ws.cell(5, 1).value, ws.cell(5, 2).value] == EXPECTED_STOCK_TOP_HEADERS,
                        "stock top headers mismatch")
                sub_h = [ws.cell(6, c).value for c in range(1, 10)]
                require(sub_h == EXPECTED_STOCK_SUB_HEADERS, f"stock sub headers mismatch: {sub_h}")
                require(ws["A4"].comment and fixtures_state["timezone"] in ws["A4"].comment.text,
                        "stock timezone comment missing")
                rows_by_id = {
                    ws.cell(r, 2).value: [ws.cell(r, c).value for c in range(1, 10)]
                    for r in range(7, ws.max_row + 1)
                }
                require(sr_value in rows_by_id and rows_by_id[sr_value][8] == 0,
                        "stock zero-qty value adjustment must be numeric 0")
                require(se_transfer in rows_by_id and "→" in str(rows_by_id[se_transfer][6])
                        and rows_by_id[se_transfer][8] > 0,
                        "stock inter-warehouse transfer direction and positive one-way qty")
            finally:
                book.close()

            st_selected_path = tmp_path / "stock-selected.xlsx"
            st_selected_meta = verify_download(api, st_selected_path, "stock_movement_documents", STOCK_ROUTE, {
                "company": COMPANY, "document_ids": f"{se_transfer},{sr_value}",
            }, expected_rows=2)

            st_empty_path = tmp_path / "stock-empty.xlsx"
            st_empty_meta = verify_download(api, st_empty_path, "stock_movement_documents", STOCK_ROUTE, {
                "company": COMPANY, "document_id": "XCOMPAT-B6-NONEXISTENT-999",
            }, empty=True)

            summary["stock_movement_documents"] = {
                "effective_columns": 9,
                "trailing_blank_column": "J",
                "no_total_row": True,
                "headers_exact": True,
                "filtered": st_filtered_meta,
                "selected": st_selected_meta,
                "empty": st_empty_meta,
            }

        return summary

    run("three-workbooks-structure-and-scope-reverification", three_workbooks_structure_reverification)

    # 4. Zero business writes verification immediately after joint authorization & 3-workbook exports
    def verify_export_zero_writes():
        after = snapshot_business_records(api)
        diffs = [dt for dt in sorted(before_export_snapshot.keys() | after.keys())
                 if before_export_snapshot.get(dt) != after.get(dt)]
        require(not diffs, f"native business/stock/ledger records changed during exports: {diffs}")
        return {"native_doctypes_compared": sorted(after), "differences": 0}

    run("export-zero-business-writes", verify_export_zero_writes)

    # 5. Full Batch 1-5 unified gate regressions (without overwriting batch-1..5 evidence files)
    def run_batch_1_to_5_regressions():
        results = []
        evidence["checks"][-1]["batches"] = results
        for b in (1, 2, 3, 4, 5):
            argv = ["env", f"ERP_EXPORT_COMPOSE_PROJECT={project}", sys.executable,
                    "scripts/validate-erp-export-compat.py", "--batch", str(b)]
            proc = run_cmd(argv, timeout=300)
            pass_lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("PASS ")]
            results.append({
                "batch": b,
                "command": shlex.join(argv),
                "exit_code": proc.returncode,
                "passed_checks": len(pass_lines),
            })
            require(proc.returncode == 0,
                    f"Batch {b} regression exited {proc.returncode}:\n{proc.stdout}\n{proc.stderr}")
        return {"batches": results}

    run("batch-1-to-5-unified-gate-regressions", run_batch_1_to_5_regressions)

    # 6. Offline unit, workbench, view presets, form display, W6 unit & pilot HTTP, syntax & diff regressions
    def run_offline_and_w6_unit_regressions():
        commands = [
            ("workbench-unit-regression", [sys.executable, "-m", "unittest", "discover", "-s", "scripts", "-p", "test_workbench.py"]),
            ("view-presets-unit-regression", [sys.executable, "-m", "unittest", "discover", "-s", "scripts", "-p", "test_view_presets.py"]),
            ("w6-business-api-unit-regression", [sys.executable, "-m", "unittest", "discover", "-s", "scripts", "-p", "test_business_api.py"]),
            ("w6-pilot-http-regression", [sys.executable, "-m", "unittest", "discover", "-s", "scripts", "-p", "test_pilot_api.py"]),
            ("approval-rules-unit-regression", [sys.executable, "-m", "unittest", "discover", "-s", "scripts", "-p", "test_hardware_approval_rules.py"]),
            ("form-display-js-regression", ["node", "--test", "scripts/test_phase0_form_display.js"]),
            ("expansion-ui-js-regression", ["node", "--test", "scripts/test_expansion_dashboard.js", "scripts/test_expansion_commerce_ui.js", "scripts/test_expansion_b2b_portal.js"]),
            ("js-syntax-check", [
                "node", "--check",
                "apps/erpnext_zh/erpnext_zh/public/js/workbench.js",
                "apps/erpnext_zh/erpnext_zh/public/js/workbench_data_tools.js",
                "apps/erpnext_zh/erpnext_zh/public/js/workbench_export_compat.js",
                "scripts/erp-export-compat-batch5-browser.js",
            ]),
            ("python-compile", [
                sys.executable, "-m", "compileall", "-q",
                "apps/hardware_erp/hardware_erp",
                "apps/erpnext_zh/erpnext_zh",
                "scripts/validate-erp-export-compat.py",
                "scripts/erp_export_compat_sales_gate.py",
                "scripts/erp_export_compat_purchase_gate.py",
                "scripts/erp_export_compat_stock_gate.py",
                "scripts/erp_export_compat_workbench_gate.py",
                "scripts/erp_export_compat_joint_gate.py",
                "scripts/phase0-validate-w6-adapter.py",
            ]),
            ("compose-shell-syntax", ["bash", "-n", "scripts/erp-export-compat-compose.sh"]),
            ("git-diff-whitespace", ["git", "diff", "--check"]),
        ]
        recorded = []
        evidence["checks"][-1]["commands"] = recorded
        for name, argv in commands:
            proc = run_cmd(argv, timeout=120)
            recorded.append({
                "name": name,
                "command": shlex.join(argv),
                "exit_code": proc.returncode,
            })
            require(proc.returncode == 0, f"{name} exited {proc.returncode}:\n{proc.stdout}\n{proc.stderr}")
        return {"commands": recorded}

    run("offline-workbench-presets-form-and-w6-unit-regressions", run_offline_and_w6_unit_regressions)

    run("w6-live-isolated-regression", validate_isolated_w6, api, denied_api, fixtures_state["site_today"])

    def final_zero_writes_and_host_isolation():
        after_native = snapshot_business_records(api)
        diffs = [dt for dt in sorted(before_export_snapshot.keys() | after_native.keys())
                 if before_export_snapshot.get(dt) != after_native.get(dt)]
        require(not diffs, f"native business/stock/ledger records differed at end of Batch 6: {diffs}")

        host_after = capture_host_isolation_snapshot(project)
        require(
            host_after["other_container_count"] == host_before["other_container_count"]
            and host_after["other_containers_sha256"] == host_before["other_containers_sha256"],
            "non-target Docker container inventory, images or port configuration changed",
        )
        require(host_after["preview_lifecycle"] == host_before["preview_lifecycle"],
                "active expansion or Phase 0 preview container lifecycle changed")
        unrelated_lifecycle_changes = [
            name for name, prior in host_before["other_container_lifecycle"].items()
            if name not in host_before["preview_lifecycle"]
            and host_after["other_container_lifecycle"][name] != prior
        ]
        require(
            host_after["sibling_worktrees"] == host_before["sibling_worktrees"],
            f"main or sibling worktree changed: {host_before['sibling_worktrees']} -> {host_after['sibling_worktrees']}",
        )
        return {
            "native_doctypes_compared": sorted(after_native),
            "native_record_counts": {doctype: len(rows) for doctype, rows in after_native.items()},
            "native_business_differences": 0,
            "other_container_inventory_images_and_ports_unchanged": True,
            "other_container_count": host_after["other_container_count"],
            "unrelated_container_lifecycle_changes_observed": len(unrelated_lifecycle_changes),
            "active_preview_projects": list(PREVIEW_PROJECTS),
            "active_preview_lifecycle_unchanged": True,
            "active_preview_containers_running_unchanged": host_after["preview_running"],
            "sibling_worktrees_unchanged": sorted(host_after["sibling_worktrees"]),
        }

    run("final-zero-writes-and-host-isolation-unchanged", final_zero_writes_and_host_isolation)
