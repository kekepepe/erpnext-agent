#!/usr/bin/env python3
"""Verify the Batch 2 contract against fixed synthetic facts. No ERP access."""

import json
import re
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_EVEN
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "phase0/expansion"
METRIC_ID = re.compile(r"[a-z]+\.[a-z][a-z0-9_]*")
DECIMAL = re.compile(r"-?\d+(?:\.\d+)?")
ACTIONS = {"summary", "drill", "export"}
TIME_MODES = {"period", "cutoff", "snapshot", "due_period", "completion_period"}
MEASURE_FIELDS = {
    "count": {"field"}, "sum": {"field"}, "ratio": {"field", "denominator"},
    "average": {"field"}, "rows": set(), "pending": set(),
}
UNITS = {
    "count": {"count"}, "sum": {"stock_uom", "sales_uom", "document_currency", "report_currency"},
    "ratio": {"ratio"}, "average": {"days"}, "rows": {"rows"}, "pending": {"count"},
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def load(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def index(rows, key):
    return unique((row[key], row) for row in rows)


def instant(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(parsed.utcoffset() is not None, f"Timestamp needs an explicit offset: {value}")
    return parsed


def local_date(value):
    parsed = date.fromisoformat(value)
    require(parsed.isoformat() == value, f"Expected YYYY-MM-DD: {value}")
    return parsed


def decimal(value):
    require(isinstance(value, str) and DECIMAL.fullmatch(value),
            f"Expected plain decimal text, got {value!r}")
    return Decimal(value)


def validate_registry(registry, metrics):
    policy = registry["policies"]
    dimensions = set(policy["scope_dimensions"])
    require(registry["schema_version"] == 1, "Unsupported metric schema")
    require(registry["timezone"] == "Asia/Shanghai", "Unexpected business timezone")
    require(set(policy["operations"]) == ACTIONS and policy["default"] == "deny"
            and policy["recheck_on_every_operation"] and policy["identical_snapshot_and_filters"],
            "Scope default or snapshot policy changed")
    native_reports = load(ROOT / "phase0/reporting-validation.json")
    report_names = {entry["report_name"] for entry in native_reports.values()
                    if isinstance(entry, dict) and "report_name" in entry}
    for source, definition in registry["sources"].items():
        require(definition["grain"] and "company" in definition["dimensions"]
                and set(definition["dimensions"]) <= dimensions, f"Invalid scope or grain: {source}")
        if definition["kind"] in {"native_report", "projection_planned"}:
            require(set(definition["native"]) <= report_names, f"Unknown native report: {source}")
        if definition["kind"] == "native_report":
            require(definition["native"], f"Missing native report: {source}")
    for metric_id, metric in metrics.items():
        domain = metric_id.split(".")[0]
        require(METRIC_ID.fullmatch(metric_id) and metric["purpose"],
                f"Invalid metric ID or purpose: {metric_id}")
        require(domain in registry["roles"][metric["owner_role"]] and metric["logic_version"] == 1,
                f"Missing owner or logic version: {metric_id}")
        require(metric["source"] in registry["sources"] and metric["time_mode"] in TIME_MODES
                and metric["drill_export"] == "authorized_snapshot", f"Invalid source or read policy: {metric_id}")
        spec = metric["measure"]
        op = spec["op"]
        require(set(spec) == MEASURE_FIELDS[op] | {"op", "unit"} and spec["unit"] in UNITS[op],
                f"Invalid measure: {metric_id}")
        require(len(set(metric["group_by"])) == len(metric["group_by"])
                and len(set(metric["fields"])) == len(metric["fields"])
                and all(isinstance(values, list) and values for values in metric["where"].values()),
                f"Invalid grouping, projection or selector: {metric_id}")
        if spec["unit"] in {"stock_uom", "sales_uom", "document_currency", "report_currency"}:
            dimension = "uom" if spec["unit"].endswith("uom") else "currency"
            require(dimension in metric["group_by"], f"{metric_id} must group by {dimension}")
        if op in {"sum", "ratio", "average"}:
            require(all(spec[name] in registry["decimal_fields"] for name in MEASURE_FIELDS[op]),
                    f"Unregistered decimal measure field: {metric_id}")
        if op == "pending":
            require(metric["source"] == "q6", f"Missing pending source: {metric_id}")
        if "native_comparison" in metric:
            require(metric["native_comparison"] in report_names, f"Unknown comparison: {metric_id}")


def normalize_order(rows, source, cutoff_date):
    """Derive residuals and completion from the visible snapshot order lines."""
    states = defaultdict(list)
    for row in rows:
        ordered = decimal(row["qty"])
        fulfilled = decimal(row["fulfilled"])
        require(ordered > 0 and fulfilled >= 0, f"Invalid order quantities: {row['id']}")
        remaining = max(ordered - fulfilled, Decimal(0))
        states[row["order_id"]].append((remaining, fulfilled))
        row.update(remaining=str(remaining), open=remaining > 0)
        if source == "purchase_order":
            due = local_date(row["due_date"]) if row.get("due_date") else None
            complete = local_date(row["completion_date"]) if row.get("completion_date") else None
            row["due_bucket"] = "unknown" if due is None else (
                "overdue" if due < cutoff_date else "today" if due == cutoff_date else "future")
            row["eligible"] = str(int(due is not None and due <= cutoff_date))
            row["on_time"] = str(int(bool(due and complete and complete <= due and not remaining)))
            row["lead_days"] = str((complete - local_date(row["business_date"])).days) if complete else None
    for row in rows:
        lines = states[row["order_id"]]
        row["order_fulfillment"] = (
            "complete" if all(remaining == 0 for remaining, _ in lines)
            else "partial" if any(fulfilled > 0 for _, fulfilled in lines) else "pending"
        )


def aggregate(rows, metric):
    spec = metric["measure"]
    op = spec["op"]
    if op == "rows":
        return None
    groups = defaultdict(list)
    for row in rows:
        groups[tuple(str(row[key]) for key in metric["group_by"])].append(row)
    result = {}
    for keys, group in groups.items():
        field = spec["field"]
        if op == "count":
            value = len({row[field] for row in group})
        else:
            values = [decimal(row[field]) for row in group]
            if metric["where"].get("is_return") == [True]:
                values = [abs(value) for value in values]
            value = sum(values, Decimal(0))
            if op in {"ratio", "average"}:
                denominator = (sum(decimal(row[spec["denominator"]]) for row in group)
                               if op == "ratio" else len(values))
                value = (value / denominator).quantize(Decimal("0.000001"), rounding=ROUND_HALF_EVEN).normalize()
        # The fixture notation joins grouping values with |. The API uses structured keys.
        result["|".join(keys)] = format(value, "f") if isinstance(value, Decimal) else str(value)
    return result if metric["group_by"] else result[""]


def evaluate(registry, snapshot, facts, metric, actor, query, snapshot_actor):
    source = metric["source"]
    action = query.get("operation", "summary")
    filters = query.get("filters", {})
    scope_dimensions = registry["sources"][source]["dimensions"]
    scopes = actor["scope"]
    denied_fields = set(actor["denied_fields"])
    spec = metric["measure"]
    measure_fields = {spec[key] for key in MEASURE_FIELDS[spec["op"]]}
    output_fields = set(metric["group_by"]) | measure_fields | set(metric["fields"])
    required = set(metric["group_by"]) | set(metric["where"]) | measure_fields | set(filters)
    dependencies = registry["policies"]["field_dependencies"]
    required.update(dependency for field in required.copy() for dependency in dependencies.get(field, []))
    status_only = lambda status: {"status": status, "value": None, "row_ids": []}
    domain = metric["id"].split(".")[0]
    allowed = domain in registry["roles"].get(actor["role"], []) and action in actor["actions"]
    require(set(filters) <= set(scope_dimensions) | {"item", "sku"}, "Unknown query filter")
    if not allowed or actor != snapshot_actor or denied_fields & required:
        return status_only("no_permission"), {}
    for dim in scope_dimensions:
        grant = scopes.get(dim)
        if grant == "native_all":
            continue
        if not grant or (dim in filters and filters[dim] not in grant):
            return status_only("no_permission"), {}
    if spec["op"] == "pending":
        return status_only("pending_confirmation"), {"reason": registry["policies"]["pending_reasons"]["q6"]}
    health = query.get("health", "ok")
    if health == "source_unavailable":
        return status_only(health), {}

    tz = ZoneInfo(registry["timezone"])
    cutoff = instant(snapshot["cutoff_at"])
    cutoff_date = cutoff.astimezone(tz).date()
    start, end = (local_date(snapshot[key]) for key in ("from_date", "to_date"))
    mode = metric["time_mode"]
    date_key = {"due_period": "due_date", "completion_period": "completion_date"}.get(mode, "business_date")
    rows = []
    for fact in facts.get(source, []):
        if any(scopes[dim] != "native_all" and fact[dim] not in scopes[dim] for dim in scope_dimensions):
            continue
        if instant(fact["known_at"]) > cutoff or local_date(fact["business_date"]) > cutoff_date:
            continue
        if any(fact.get(dim) != value for dim, value in filters.items() if dim in scope_dimensions):
            continue
        if mode == "snapshot" and local_date(fact["business_date"]) != cutoff_date:
            continue
        rows.append(fact.copy())
    if source in {"sales_order", "purchase_order"}:
        normalize_order(rows, source, cutoff_date)
    if source in {"accounts_receivable", "accounts_payable"}:
        for row in rows:
            row["due_at_cutoff"] = local_date(row["due_date"]) <= cutoff_date
    if mode in {"period", "due_period", "completion_period"}:
        rows = [row for row in rows if row.get(date_key) and start <= local_date(row[date_key]) <= end]
    rows = [row for row in rows if all(row.get(key) == value for key, value in filters.items())]
    matched = [row for row in rows if all(row[key] in values for key, values in metric["where"].items())]
    if not matched:
        if metric["id"] == "commerce.available" and rows:
            reason = registry["policies"]["pending_reasons"]["missing_availability"]
            return status_only("pending_confirmation"), {"reason": reason}
        return status_only("empty" if health == "ok" else health), {}
    visible = [field for field in sorted(output_fields)
               if not denied_fields.intersection([field, *dependencies.get(field, [])])]
    projection = {row["id"]: {key: row[key] for key in visible} for row in matched}
    return ({"status": health, "value": aggregate(matched, metric),
             "row_ids": sorted(projection)}, {"fields": projection})


def validate_fixtures(registry, metrics, fixture):
    require(fixture["schema_version"] == 1, "Unsupported fixture schema")
    snapshot = fixture["snapshot"]
    cutoff = instant(snapshot["cutoff_at"])
    cutoff_date = cutoff.astimezone(ZoneInfo(registry["timezone"])).date()
    require(snapshot["id"] and local_date(snapshot["from_date"]) <= local_date(snapshot["to_date"])
            <= cutoff_date and cutoff <= instant(snapshot["captured_at"]), "Invalid snapshot range")
    require(set(fixture["facts"]) <= set(registry["sources"]), "Unknown fixture source")
    for source, facts in fixture["facts"].items():
        index(facts, "id")
        for row in facts:
            instant(row["known_at"])
            local_date(row["business_date"])
            require(all(row.get(dim) for dim in registry["sources"][source]["dimensions"]),
                    f"Missing dimensions: {source}/{row['id']}")
            for field in set(registry["decimal_fields"]) & set(row):
                if row[field] is not None:
                    decimal(row[field])
    for actor in fixture["actors"].values():
        require(set(actor["actions"]) <= ACTIONS, "Unknown fixture operation")
        require(all(scope is None or scope == "native_all" or isinstance(scope, list)
                    for scope in actor["scope"].values()), "Invalid scope grant")

    tests = []
    cases = index(fixture["cases"], "id")
    for case_id, case in cases.items():
        metric = metrics[case["metric"]]
        actor = fixture["actors"][case["actor"]]
        query = case["query"]
        snapshot_actor = fixture["actors"][query.get("snapshot_actor", case["actor"])]
        actual, detail = evaluate(registry, snapshot, fixture["facts"], metric, actor, query, snapshot_actor)
        expected = case["expected"]
        require(actual == expected, f"{case_id}: expected {expected!r}, got {actual!r}")
        if "expected_reason" in query:
            require(detail["reason"] == query["expected_reason"], f"{case_id}: incorrect reason")
        for row_id, fields in query.get("expected_fields", {}).items():
            for key, value in fields.items():
                require(detail["fields"][row_id][key] == value, f"{case_id}: projection differs for {key}")
        for row_id, keys in query.get("absent_fields", {}).items():
            require(not set(keys) & set(detail["fields"][row_id]), f"{case_id}: denied field leaked")
        result = {"id": case_id, "metric": case["metric"], "actor": case["actor"],
                  "operation": query.get("operation", "summary"), **actual}
        for key in ("snapshot_actor", "filters"):
            if key in query:
                result[key] = query[key]
        if "reason" in detail:
            result["reason"] = detail["reason"]
        if "expected_fields" in query:
            result["checked_fields"] = query["expected_fields"]
        if "absent_fields" in query:
            result["confirmed_absent_fields"] = query["absent_fields"]
        tests.append(result)
    require({test["metric"] for test in tests} == set(metrics), "Uncovered registered metric")
    require({test["status"] for test in tests} == set(registry["states"]), "Uncovered result state")
    require({test["operation"] for test in tests} == ACTIONS, "Uncovered read operation")
    require({test["actor"] for test in tests} >= set(registry["roles"]), "Uncovered role")
    return tests


def main():
    registry = load(DATA / "metrics.registry.json")
    metrics = index(registry["metrics"], "id")
    validate_registry(registry, metrics)
    fixtures = load(DATA / "metrics.fixtures.json")
    tests = validate_fixtures(registry, metrics, fixtures)
    print(json.dumps({"contract_version": registry["contract_version"], "metric_count": len(metrics),
                      "fixture_count": len(tests), "permission_denials": sum(
                          case["status"] == "no_permission" for case in tests),
                      "snapshot": fixtures["snapshot"], "cases": tests, "differences": []},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
