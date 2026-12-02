"""Permission-scoped report queries over normalized, read-only facts."""

from __future__ import annotations

from collections import OrderedDict, defaultdict
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
from hashlib import sha256
import json
import re
from threading import Lock
from time import monotonic
from typing import Protocol
from uuid import uuid4
from zoneinfo import ZoneInfo


ACTIONS = {"summary", "drill", "export"}
MEASURE_FIELDS = {
    "count": {"field"}, "sum": {"field"}, "ratio": {"field", "denominator"},
    "average": {"field"}, "rows": set(), "pending": set(),
}
DATE_FIELDS = {"due_period": "due_date", "completion_period": "completion_date"}
SNAPSHOT_ID = re.compile(r"[0-9a-f]{32}")


def instant(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() is None:
        raise ValueError("A timestamp must include an explicit offset")
    return parsed


def local_date(value):
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("Expected YYYY-MM-DD")
    return parsed


def decimal(value):
    if not isinstance(value, str) or not re.fullmatch(r"-?\d{1,48}(?:\.\d{1,32})?", value):
        raise ValueError("Expected bounded plain decimal text")
    return Decimal(value)


def normalize_order(rows, source, cutoff_date):
    """Derive fulfillment from the visible order lines in the snapshot."""
    states = defaultdict(list)
    for row in rows:
        ordered, fulfilled = decimal(row["qty"]), decimal(row["fulfilled"])
        if ordered <= 0 or fulfilled < 0:
            raise ValueError("Invalid order quantities")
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
        keys = tuple(row[key] for key in metric["group_by"])
        groups[keys].append(row)
    result = []
    for keys, group in sorted(groups.items(), key=lambda entry: tuple(map(str, entry[0]))):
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
                value = ((value / denominator).quantize(Decimal("0.000001"),
                         rounding=ROUND_HALF_EVEN).normalize() if denominator else None)
        text = format(value, "f") if isinstance(value, Decimal) else str(value) if value is not None else None
        result.append({"dimensions": dict(zip(metric["group_by"], keys)), "value": text})
    if metric["id"] in {"sales.by_customer", "sales.by_item"}:
        identity, unit = metric["group_by"]
        result.sort(key=lambda group: (
            group["dimensions"][unit], -decimal(group["value"]), group["dimensions"][identity]))
    return result if metric["group_by"] else result[0]["value"]


class InvalidQuery(ValueError):
    pass


class SourceUnavailable(Exception):
    """The source could not confirm data or permission to reuse it."""


class ReportSource(Protocol):
    def read(self, metric, query, access) -> dict:
        """Return captured_at, cutoff_at, date range, source, source_updated_at and facts."""

    def check_snapshot(self, metric, query, access, row_ids) -> bool:
        """Recheck permission to disclose cached source records."""


class MemorySnapshots:
    def __init__(self, capacity=128, ttl=900):
        self.capacity, self.ttl = capacity, ttl
        self.entries = OrderedDict()
        self.lock = Lock()

    def put(self, key, snapshot):
        with self.lock:
            self.entries[key] = (monotonic() + self.ttl, snapshot)
            if len(self.entries) > self.capacity:
                self.entries.popitem(last=False)

    def get(self, key):
        with self.lock:
            if entry := self.entries.get(key):
                expires, snapshot = entry
                if monotonic() < expires:
                    return snapshot
                del self.entries[key]


class SyntheticReports:
    def __init__(self, fixture, health="ok"):
        self.fixture = deepcopy(fixture)
        self.health = health

    def read(self, metric, query, access):
        snapshot = self.fixture["snapshot"]
        if self.health == "source_unavailable":
            raise SourceUnavailable
        if query.get("to_date", snapshot["to_date"]) > snapshot["to_date"]:
            raise SourceUnavailable
        if query.get("from_date", snapshot["from_date"]) < snapshot["from_date"]:
            raise SourceUnavailable
        return {
            **snapshot, "facts": self.fixture["facts"].get(metric["source"], []),
            "source": f"synthetic:{metric['source']}", "source_updated_at": snapshot["cutoff_at"],
        }

    def check_snapshot(self, metric, query, access, row_ids):
        return True


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode()).hexdigest()


def status_only(status, reason=None):
    return {"status": status, "value": None, "rows": [], "snapshot": None,
            "next_cursor": None, "reason": reason}


class Reports:
    def __init__(self, registry, source, cache, site):
        self.registry = registry
        self.metrics = {metric["id"]: metric for metric in registry["metrics"]}
        self.source, self.cache, self.site = source, cache, site
        self.version = digest(registry)

    def parse(self, request):
        if not isinstance(request, dict) or set(request) - {
            "metric", "operation", "filters", "from_date", "to_date", "snapshot_id", "limit", "cursor",
        }:
            raise InvalidQuery("Unknown report parameters")
        metric_id = request.get("metric")
        if not isinstance(metric_id, str) or metric_id not in self.metrics:
            raise InvalidQuery("Unknown metric")
        metric = self.metrics[metric_id]
        operation = request.get("operation", "summary")
        if not isinstance(operation, str) or operation not in ACTIONS:
            raise InvalidQuery("Unknown report operation")
        query = {key: request[key] for key in ("filters", "from_date", "to_date") if key in request}
        if "from_date" in query or "to_date" in query:
            try:
                if local_date(query["from_date"]) > local_date(query["to_date"]):
                    raise ValueError
            except (KeyError, TypeError, ValueError) as error:
                raise InvalidQuery("Provide a valid inclusive from_date and to_date") from error
        if "filters" in query:
            filters = query["filters"]
            source = metric["source"]
            dimensions = set(self.registry["sources"][source]["dimensions"])
            if source in {"sales_order", "purchase_order", "delivery", "receipt", "stock_snapshot", "stock_ledger"}:
                dimensions.add("item")
            if source == "commerce_availability":
                dimensions.add("sku")
            if (not isinstance(filters, dict) or set(filters) - dimensions
                    or any(not isinstance(value, str) or not value.strip() or len(value) > 140
                           for value in filters.values())):
                raise InvalidQuery("Invalid report filters")
            query["filters"] = dict(filters)
        snapshot_id = request.get("snapshot_id")
        if snapshot_id is not None and (not isinstance(snapshot_id, str) or not SNAPSHOT_ID.fullmatch(snapshot_id)):
            raise InvalidQuery("Invalid snapshot ID")
        if snapshot_id and query:
            raise InvalidQuery("Filters and dates belong to the original snapshot")
        if not snapshot_id and (operation != "summary" or "cursor" in request):
            raise InvalidQuery("A snapshot ID is required")
        limit = request.get("limit", 50)
        if type(limit) is not int or not 1 <= limit <= 200:
            raise InvalidQuery("The limit must be between 1 and 200")
        if "cursor" in request and not isinstance(request["cursor"], str):
            raise InvalidQuery("Invalid cursor")
        if operation == "export" and {"cursor", "limit"} & request.keys():
            raise InvalidQuery("Export is unpaginated")
        return metric, operation, query, snapshot_id, limit

    def allowed(self, metric, operation, query, access):
        if not access or operation not in access["actions"]:
            return False
        domain = metric["id"].split(".")[0]
        if domain not in self.registry["roles"].get(access["role"], []):
            return False
        filters = query.get("filters", {})
        scopes = access["scope"]
        dimensions = self.registry["sources"][metric["source"]]["dimensions"]
        for dim in dimensions:
            grant = scopes.get(dim)
            if grant == "native_all":
                continue
            if not grant or (dim in filters and filters[dim] not in grant):
                return False
        spec = metric["measure"]
        required = set(metric["group_by"]) | set(metric["where"]) | set(filters) | set(dimensions)
        required.update(spec[key] for key in MEASURE_FIELDS[spec["op"]])
        if spec["op"] != "pending":
            required.update(("business_date", "known_at", DATE_FIELDS.get(metric["time_mode"], "business_date")))
        if metric["id"] == "commerce.available":
            required.add("availability")
        return not (set(access["denied_fields"]) & self.dependencies(required))

    def dependencies(self, fields):
        dependencies = self.registry["policies"]["field_dependencies"]
        required = set(fields)
        while (expanded := required | {value for field in required for value in dependencies.get(field, [])}) != required:
            required = expanded
        return required

    def capture(self, metric, query, access):
        source = metric["source"]
        spec = metric["measure"]
        if spec["op"] == "pending":
            return status_only("pending_confirmation", self.registry["policies"]["pending_reasons"]["q6"])
        dataset = self.source.read(metric, query, access)
        cutoff = instant(dataset["cutoff_at"])
        cutoff_date = cutoff.astimezone(ZoneInfo(self.registry["timezone"])).date()
        start = local_date(query.get("from_date", dataset["from_date"]))
        end = local_date(query.get("to_date", dataset["to_date"]))
        if not start <= end <= cutoff_date or cutoff > instant(dataset["captured_at"]):
            raise SourceUnavailable
        filters = query.get("filters", {})
        scopes = access["scope"]
        dimensions = self.registry["sources"][source]["dimensions"]
        mode = metric["time_mode"]
        rows = [
            fact.copy() for fact in dataset["facts"]
            if all(fact.get(dim) and (scopes[dim] == "native_all" or fact[dim] in scopes[dim])
                   for dim in dimensions)
            and all(fact.get(field) == value for field, value in filters.items())
            and instant(fact["known_at"]) <= cutoff
            and local_date(fact["business_date"]) <= cutoff_date
            and (mode != "snapshot" or local_date(fact["business_date"]) == cutoff_date)
        ]
        with localcontext() as context:
            context.prec = 96
            if source in {"sales_order", "purchase_order"}:
                normalize_order(rows, source, cutoff_date)
            if source in {"accounts_receivable", "accounts_payable"}:
                for row in rows:
                    row["due_at_cutoff"] = local_date(row["due_date"]) <= cutoff_date
            if mode in {"period", *DATE_FIELDS}:
                date_key = DATE_FIELDS.get(mode, "business_date")
                rows = [row for row in rows if row.get(date_key) and start <= local_date(row[date_key]) <= end]
            matched = [row for row in rows if all(row[key] in values for key, values in metric["where"].items())]
            if not matched and rows and metric["id"] == "commerce.available":
                reason = self.registry["policies"]["pending_reasons"]["missing_availability"]
                return status_only("pending_confirmation", reason)
            value = aggregate(matched, metric) if matched else None
        denied = set(access["denied_fields"])
        fields = set(metric["group_by"]) | {spec[key] for key in MEASURE_FIELDS[spec["op"]]} | set(metric["fields"])
        visible = sorted(field for field in fields if not denied & self.dependencies({field}))
        projected = [{"id": row["id"], **{field: row[field] for field in visible if field in row}}
                     for row in sorted(matched, key=lambda row: row["id"])]
        if len({row["id"] for row in projected}) != len(projected):
            raise SourceUnavailable
        return {
            "status": "ok" if matched else "empty", "value": value, "rows": projected,
            "reason": None, "next_cursor": None,
            "snapshot": {
                "snapshot_id": uuid4().hex, "metric": metric["id"],
                "contract_version": self.registry["contract_version"], "logic_version": metric["logic_version"],
                "source": dataset["source"], "unit": spec["unit"],
                "timezone": self.registry["timezone"], "filters": filters,
                "from_date": start.isoformat(), "to_date": end.isoformat(),
                "cutoff_date": cutoff_date.isoformat(), "cutoff_at": dataset["cutoff_at"],
                "generated_at": dataset["captured_at"], "source_updated_at": dataset["source_updated_at"],
            },
        }

    def query(self, subject, request, authorize):
        metric, operation, query, snapshot_id, limit = self.parse(request)
        access = authorize(metric)
        if not self.allowed(metric, operation, query, access):
            return status_only("no_permission")
        cache_scope = digest([self.site, subject, access, self.version, metric["id"], metric["logic_version"]])
        try:
            if snapshot_id:
                entry = self.cache.get(f"{cache_scope}:{snapshot_id}")
                if not entry:
                    # Unknown IDs and revoked grants give the same result.
                    return status_only("no_permission", "SNAPSHOT_REFRESH_REQUIRED")
                query = entry["query"]
                if not self.allowed(metric, operation, query, access):
                    return status_only("no_permission")
                frozen = entry["result"]
                if not self.source.check_snapshot(metric, frozen["snapshot"], access,
                                                  {row["id"] for row in frozen["rows"]}):
                    return status_only("no_permission", "SNAPSHOT_REFRESH_REQUIRED")
            else:
                frozen = self.capture(metric, query, access)
                if not frozen["snapshot"]:
                    return frozen
                snapshot_id = frozen["snapshot"]["snapshot_id"]
                self.cache.put(f"{cache_scope}:{snapshot_id}", {"query": query, "result": frozen})
        except SourceUnavailable:
            return status_only("source_unavailable", "SOURCE_UNCONFIRMED")

        result = deepcopy(frozen)
        if getattr(self.source, "health", "ok") != "ok":
            result.update(status="delayed", reason="SOURCE_REFRESH_UNCONFIRMED")
        if operation == "summary" and metric["measure"]["op"] != "rows":
            result["rows"] = []
        if operation != "export":
            rows = result["rows"]
            offset = 0
            if "cursor" in request:
                offsets = range(limit, len(rows), limit)
                offset = next((step for step in offsets if request["cursor"] ==
                               digest([cache_scope, snapshot_id, operation, limit, step])), 0)
                if not offset:
                    raise InvalidQuery("Invalid cursor for this snapshot, operation or page size")
            result["rows"] = rows[offset:offset + limit]
            if offset + limit < len(rows):
                result["next_cursor"] = digest([cache_scope, snapshot_id, operation, limit, offset + limit])
        return result
