#!/usr/bin/env python3
"""Exercise Batch 3 query service against the contract and the isolated native site."""

import argparse
from copy import deepcopy
from datetime import datetime
from decimal import Decimal
from http.client import HTTPConnection
import importlib.util
import json
import os
from pathlib import Path
import sys
from threading import Thread
from urllib.error import HTTPError
from zoneinfo import ZoneInfo

from phase0_api import ERPNextAPI, validate_disposable_url

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/hardware_erp"))
from hardware_erp.expansion_reports import InvalidQuery, MemorySnapshots, Reports, SyntheticReports


ROUTE = "/api/business/v1/reports/query"
METRIC = "warehouse.movements"


def data(path):
    return json.loads((ROOT / "phase0" / path).read_text(encoding="utf-8"))


def equal(actual, expected, case):
    if actual != expected:
        raise AssertionError(f"{case}: expected {expected!r}, got {actual!r}")


def synthetic():
    registry = data("expansion/metrics.registry.json")
    fixture = data("expansion/metrics.fixtures.json")
    cases = []
    for case in fixture["cases"]:
        name, request = case["id"], case["query"]
        source = SyntheticReports(fixture, request.get("health", "ok"))
        service = Reports(registry, source, MemorySnapshots(), "synthetic")
        actor = fixture["actors"][case["actor"]]
        operation = request.get("operation", "summary")
        body = {"metric": case["metric"], "filters": request.get("filters", {})}
        original = fixture["actors"][request.get("snapshot_actor", case["actor"])]
        grant = lambda metric: original
        capture = service.query("fixture-user", body, grant)
        if capture["snapshot"]:
            snapshot_id = capture["snapshot"]["snapshot_id"]
            result = service.query("fixture-user", {"metric": case["metric"], "operation": operation,
                                                    "snapshot_id": snapshot_id}, lambda metric: actor)
            if operation == "summary":
                details = service.query("fixture-user", {"metric": case["metric"], "operation": "drill",
                                                        "snapshot_id": snapshot_id}, lambda metric: actor)
            else:
                details = result
        else:
            details = result = capture
        value = result["value"]
        if isinstance(value, list):
            value = {"|".join(group["dimensions"].values()): group["value"] for group in value}
        rows = {row["id"]: row for row in details["rows"]}
        equal({"status": result["status"], "value": value, "row_ids": list(rows)}, case["expected"], name)
        if "expected_reason" in request:
            equal(result["reason"], request["expected_reason"], name)
        for row_id, fields in request.get("expected_fields", {}).items():
            equal({key: rows[row_id][key] for key in fields}, fields, name)
        for row_id, fields in request.get("absent_fields", {}).items():
            equal(set(fields) & rows[row_id].keys(), set(), name)
        cases.append({"id": name, "status": result["status"], "value": value, "authorized_rows": list(rows)})

    actor = fixture["actors"]["warehouse"]
    authorize = lambda metric: actor
    cache = MemorySnapshots()
    source = SyntheticReports(fixture)
    service = Reports(registry, source, cache, "synthetic")
    summary = service.query("warehouse-user", {"metric": METRIC, "limit": 1}, authorize)
    query = {"metric": METRIC, "snapshot_id": summary["snapshot"]["snapshot_id"]}
    page = service.query("warehouse-user", {**query, "limit": 1, "cursor": summary["next_cursor"]}, authorize)
    export = service.query("warehouse-user", {**query, "operation": "export"}, authorize)
    equal(summary["rows"] + page["rows"], export["rows"], "paged-summary-equals-export")
    equal([row["qty"] for row in export["rows"]], ["-4", "1"], "signed-ledger-decimals")
    equal(page["next_cursor"], None, "final-page")
    try:
        service.query("warehouse-user", {**query, "operation": "drill", "limit": 1,
                                         "cursor": summary["next_cursor"]}, authorize)
    except InvalidQuery:
        pass
    else:
        raise AssertionError("A summary cursor was accepted on a drill request")
    equal(service.query("different-user", query, authorize)["status"], "no_permission", "subject-cache")
    other_site = Reports(registry, source, cache, "another-site")
    equal(other_site.query("warehouse-user", query, authorize)["status"], "no_permission", "site-cache")
    newer = deepcopy(registry)
    next(metric for metric in newer["metrics"] if metric["id"] == METRIC)["logic_version"] += 1
    equal(Reports(newer, source, cache, "synthetic").query("warehouse-user", query, authorize)["status"],
          "no_permission", "logic-version-cache")
    source.health = "source_unavailable"
    equal(service.query("warehouse-user", query, authorize)["status"], "delayed", "outage-with-snapshot")
    equal(service.query("warehouse-user", {"metric": METRIC}, authorize)["status"],
          "source_unavailable", "outage-without-snapshot")
    equal(service.query("warehouse-user", query, lambda metric: None)["status"],
          "no_permission", "outage-and-revoked")

    expected_http = exercise_synthetic_http()
    return {"fixture_count": len(cases), "cases": cases, "extra_cases": [
        "paged-summary-equals-export", "signed-ledger-decimals", "final-page", "cursor-operation",
        "subject-cache", "site-cache", "logic-version-cache", "outage-with-snapshot",
        "outage-without-snapshot", "outage-and-revoked", *expected_http,
    ], "differences": []}


def exercise_synthetic_http():
    spec = importlib.util.spec_from_file_location("pilot", ROOT / "scripts/phase0-pilot-api.py")
    pilot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pilot)
    with pilot.PilotServer(("127.0.0.1", 0), "sales") as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)

        def post(body, authenticated):
            headers = {"Content-Type": "application/json"}
            if authenticated:
                headers["Authorization"] = f"Bearer {server.report_token}"
            connection.request("POST", ROUTE, json.dumps(body), headers)
            response = connection.getresponse()
            return response.status, json.load(response)

        try:
            body = {"metric": "sales.by_customer"}
            equal(post(body, False)[0], 401, "synthetic-http-anonymous")
            status, payload = post(body, True)
            equal(status, 200, "synthetic-http-authenticated")
            equal([group["value"] for group in payload["data"]["value"]], ["12.60", "2.55"],
                  "synthetic-http-decimals")
            equal(post({"metric": "finance.ar_age"}, True)[0], 403, "synthetic-http-role")
        finally:
            connection.close()
            server.shutdown()
            worker.join()
    return ["synthetic-http-anonymous", "synthetic-http-authenticated",
            "synthetic-http-decimals", "synthetic-http-role"]


def http_report(api, body, status=200):
    try:
        payload = api.request("POST", ROUTE, body)
        equal(200, status, "native-http-status")
        return payload["data"]
    except RuntimeError as error:
        if not isinstance(error.__cause__, HTTPError):
            raise
        equal(error.__cause__.code, status, "native-http-status")
        return json.loads(str(error).split(f"HTTP {status}: ", 1)[1]).get("data")


def native():
    base_url = validate_disposable_url(os.environ["PHASE0_BASE_URL"])
    if base_url.rsplit(":", 1)[-1] == "8080":
        raise ValueError("Batch 3 requires the Batch 1 isolated loopback port")
    admin = ERPNextAPI(base_url)
    admin.login("Administrator", "admin")
    config = data("reporting-validation.json")
    stock_fixture = data("stock-validation.json")
    item = stock_fixture["transfer"]["item_code"]
    quantity = Decimal(str(stock_fixture["transfer"]["qty"]))
    voucher = next(entry["voucher_no"] for entry in config["stock_ledger"]["expected_vouchers"]
                   if entry["voucher_type"] == "Stock Entry")
    company = config["company"]
    main_warehouse = "P0 Main Warehouse - PZH"
    secondary_warehouse = "P0 Secondary Warehouse - PZH"
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    dates = {"from_date": config["from_date"], "to_date": today}
    user = data("access-validation.json")["users"]["stock"]["email"]
    stock = ERPNextAPI(base_url)
    stock.login(user, "p0-local-only")
    payload = {"metric": METRIC, **dates, "filters": {"company": company, "item": item}, "limit": 1}
    cases = []

    http_report(ERPNextAPI(base_url), payload, 401)
    cases.append("native-anonymous")
    sales = ERPNextAPI(base_url)
    sales.login(data("access-validation.json")["users"]["sales"]["email"], "p0-local-only")
    equal(http_report(sales, payload, 403)["status"], "no_permission", "native-role")
    cases.append("native-role")

    summary = http_report(stock, payload)
    if not summary["snapshot"]:
        raise AssertionError(f"Expected native snapshot, got {summary['status']}")
    query = {"metric": METRIC, "snapshot_id": summary["snapshot"]["snapshot_id"]}
    export = http_report(stock, {**query, "operation": "export"})
    drill = http_report(stock, {**query, "operation": "drill", "limit": 1})
    rows = drill["rows"]
    while drill["next_cursor"]:
        drill = http_report(stock, {**query, "operation": "drill", "limit": 1, "cursor": drill["next_cursor"]})
        rows += drill["rows"]
    equal(rows, export["rows"], "native-page-drill-export")
    equal(summary["rows"], rows[:1], "native-summary")
    equal(http_report(admin, query, 403)["status"], "no_permission", "native-cache-user")
    cases.extend(["native-page-drill-export", "native-summary", "native-cache-user"])

    def normalized(rows, item_key, qty_key, uom_key):
        return sorted([
            {"voucher": row["voucher_no"], "warehouse": row["warehouse"], "item": row[item_key],
             "uom": row[uom_key], "qty": format(Decimal(str(row[qty_key])).normalize(), "f")}
            for row in rows if row.get("voucher_no") == voucher
        ], key=lambda row: row["warehouse"])

    official = stock.run_report("Stock Ledger", {"company": company, **dates, "item_code": [item]})
    actual = normalized(rows, "item", "qty", "uom")
    native_report = normalized(official["result"], "item_code", "actual_qty", "stock_uom")
    fixed = [
        {"voucher": voucher, "warehouse": warehouse, "item": item, "uom": "Piece", "qty": str(qty)}
        for warehouse, qty in ((main_warehouse, -quantity), (secondary_warehouse, quantity))
    ]
    equal(actual, fixed, "native-fixed-signed-transfer")
    equal(actual, native_report, "native-standard-report-parity")
    cases.extend(["native-fixed-signed-transfer", "native-standard-report-parity"])

    before = admin.list_docs("User Permission", ["name", "for_value"], [
        ["user", "=", user], ["allow", "=", "Warehouse"],
    ])
    equal(before, [], "fixture warehouse permission precondition")
    grant = admin.insert("User Permission", {
        "user": user, "allow": "Warehouse", "for_value": main_warehouse, "apply_to_all_doctypes": 1,
    })["name"]
    try:
        for operation in ("summary", "drill", "export"):
            revoked = http_report(stock, {**query, "operation": operation}, 403)
            equal((revoked["status"], revoked["rows"], revoked["value"]),
                  ("no_permission", [], None), f"native-revoked-{operation}")
            cases.append(f"native-revoked-{operation}")
        cross = http_report(stock, {**payload, "filters": {**payload["filters"],
                                                           "warehouse": secondary_warehouse}}, 403)
        equal(cross["status"], "no_permission", "native-cross-warehouse")
        scoped = http_report(stock, {**payload, "limit": 200})
        equal({row["warehouse"] for row in scoped["rows"]}, {main_warehouse}, "native-filter-before-page")
        cases.extend(["native-cross-warehouse", "native-filter-before-page"])
    finally:
        admin.request("DELETE", admin.resource_path("User Permission", grant))
    equal(admin.list_docs("User Permission", ["name", "for_value"], [
        ["user", "=", user], ["allow", "=", "Warehouse"],
    ]), before, "native-restored-permissions")
    cases.append("native-restored-permissions")
    return {"cases": cases, "snapshot": summary["snapshot"], "row_count": len(rows),
            "fixed": fixed, "adapter": actual, "native_report": native_report, "differences": []}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("synthetic", "native"))
    mode = parser.parse_args().mode
    try:
        results = {"synthetic": synthetic, "native": native}[mode]()
    except (AssertionError, ValueError) as error:
        print(f"{mode} comparison: {error}", file=sys.stderr)
        sys.exit(1)
    except (OSError, RuntimeError, KeyError, TypeError) as error:
        print(f"{mode} validation failed with {type(error).__name__}", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(results, ensure_ascii=False))
