"""ERPNext read adapter for the isolated expansion report endpoint."""

from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

import frappe
from frappe.desk.query_report import get_report_doc
from frappe.model import get_permitted_fields
from frappe.utils import get_system_timezone
from pymysql import OperationalError
from redis.exceptions import RedisError

from hardware_erp.expansion_reports import Reports, SourceUnavailable, decimal, instant, status_only


LEDGER = "Stock Ledger Entry"
NATIVE_FIELDS = {
    "name", "company", "warehouse", "item_code", "posting_date", "posting_datetime",
    "creation", "stock_uom", "actual_qty", "is_cancelled", "voucher_type", "voucher_no",
}
OPTIONAL = {"voucher_type", "voucher_no"}
MAX_ROWS = 5000


class RedisSnapshots:
    def put(self, key, snapshot):
        frappe.cache.set_value(f"expansion-report:{key}", snapshot, expires_in_sec=900)

    def get(self, key):
        return frappe.cache.get_value(f"expansion-report:{key}", expires=True)


class NativeLedger:
    """Read the current, permission-filtered rows underlying the native report."""

    def __init__(self, user, company, warehouse_allowlist):
        self.user = user
        self.company = company
        self.warehouse_allowlist = warehouse_allowlist

    def authorize(self, metric):
        if metric["id"] != "warehouse.movements":
            return None
        if not frappe.get_doc("User", self.user).enabled:
            return None
        if not set(frappe.get_roles(self.user)) & {"Stock User", "Stock Manager", "Administrator"}:
            return None
        try:
            get_report_doc("Stock Ledger")
        except (frappe.PermissionError, frappe.ValidationError, frappe.DoesNotExistError):
            return None
        if not frappe.has_permission(LEDGER, "read", user=self.user):
            return None
        fields = set(get_permitted_fields(LEDGER, user=self.user, permission_type="read"))
        if not NATIVE_FIELDS - OPTIONAL <= fields:
            return None
        from frappe.permissions import get_user_permissions

        user_permissions = get_user_permissions(self.user) or {}
        # Explicit site scope is intersected with native grants. Be conservative
        # when a grant is specific to another DocType or a warehouse tree node.
        for doctype, values in (("Company", {self.company}), ("Warehouse", self.warehouse_allowlist)):
            grants = user_permissions.get(doctype, [])
            if grants:
                values = values & {grant["doc"] for grant in grants
                                   if not grant.get("applicable_for") or grant["applicable_for"] == LEDGER}
            if not values:
                return None
            if doctype == "Warehouse":
                warehouses = sorted(values)
        actions = ["summary", "drill"]
        if frappe.has_permission(LEDGER, "export", user=self.user):
            actions.append("export")
        return {
            "role": "warehouse", "scope": {"company": [self.company], "warehouse": warehouses},
            "actions": actions, "denied_fields": sorted(OPTIONAL - fields),
        }

    def read(self, metric, query, access):
        tz = ZoneInfo(get_system_timezone())
        cutoff = datetime.now(tz)
        business_day = cutoff.astimezone(ZoneInfo("Asia/Shanghai")).date()
        start = query.get("from_date", (business_day - timedelta(days=6)).isoformat())
        end = query.get("to_date", business_day.isoformat())
        if tz.key != "Asia/Shanghai" or end > business_day.isoformat():
            raise SourceUnavailable
        # Pending/reversed entries and movements after the captured cutoff are excluded.
        # get_list applies native row and linked-document permissions under the current session.
        fields = sorted(NATIVE_FIELDS - set(access["denied_fields"]))
        filters = query.get("filters", {})
        where = {
            "company": self.company,
            "warehouse": filters.get("warehouse", ["in", access["scope"]["warehouse"]]),
            "is_cancelled": 0, "posting_date": ["between", [start, end]],
            "posting_datetime": ["<=", cutoff.replace(tzinfo=None)],
            "creation": ["<=", cutoff.replace(tzinfo=None)],
        }
        if "item" in filters:
            where["item_code"] = filters["item"]
        try:
            rows = frappe.get_list(LEDGER, fields=fields, filters=where,
                                   order_by="name asc", limit_page_length=MAX_ROWS + 1)
        except (frappe.PermissionError, frappe.ValidationError) as error:
            raise SourceUnavailable from error
        if len(rows) > MAX_ROWS:
            raise SourceUnavailable
        facts = [self.normalize(row, tz) for row in rows]
        return {
            "from_date": start, "to_date": end, "cutoff_at": cutoff.isoformat(),
            "captured_at": datetime.now(tz).isoformat(), "source_updated_at": cutoff.isoformat(),
            "source": "erpnext:Stock Ledger Entry", "facts": facts,
        }

    @staticmethod
    def normalize(row, tz):
        if not row.stock_uom or row.actual_qty is None or not row.posting_date or not (
            row.posting_datetime and row.creation
        ):
            raise SourceUnavailable
        try:
            qty = format(Decimal(str(row.actual_qty)), "f")
            decimal(qty)
        except (InvalidOperation, ValueError) as error:
            raise SourceUnavailable from error
        fact = {
            "id": row.name, "company": row.company, "warehouse": row.warehouse,
            "business_date": row.posting_date.isoformat(),
            "known_at": max(row.posting_datetime, row.creation).replace(tzinfo=tz).isoformat(),
            "item": row.item_code, "uom": row.stock_uom, "qty": qty,
        }
        if row.get("voucher_type") and row.get("voucher_no"):
            # The ledger grants access to this reference. Opening the voucher itself
            # is still governed by native document read permissions.
            fact.update(voucher_type=row.voucher_type, voucher_no=row.voucher_no)
        return fact

    def check_snapshot(self, metric, snapshot, access, row_ids):
        if not row_ids:
            return True
        dataset = self.read(metric, snapshot, access)
        cutoff = instant(snapshot["cutoff_at"])
        return row_ids <= {row["id"] for row in dataset["facts"] if instant(row["known_at"]) <= cutoff}


def native_report_service(operator):
    data_dir = os.environ.get("ERP_EXPANSION_REPORTS_DATA")
    company = os.environ.get("ERP_EXPANSION_REPORTS_COMPANY")
    warehouses = set(json.loads(os.environ.get("ERP_EXPANSION_REPORTS_WAREHOUSES", "[]")))
    if not data_dir or not company or not warehouses:
        return None
    registry = json.loads((Path(data_dir) / "metrics.registry.json").read_text(encoding="utf-8"))
    source = NativeLedger(operator, company, warehouses)
    return Reports(registry, source, RedisSnapshots(), frappe.local.site), source


def report_query(operator, request):
    service = native_report_service(operator)
    if service is None:
        return None
    reports, source = service
    try:
        return reports.query(operator, request, source.authorize)
    except (OperationalError, RedisError):
        return status_only("source_unavailable", "SOURCE_UNCONFIRMED")
