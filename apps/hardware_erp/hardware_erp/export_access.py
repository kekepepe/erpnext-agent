"""Native session permissions for compatibility reports."""
from decimal import Decimal, InvalidOperation
import os

import frappe
from frappe.model import get_permitted_fields
from frappe.permissions import can_export, get_allowed_docs_for_doctype, get_user_permissions
from frappe.utils import get_system_timezone, today


def parse_csv_ids(raw, cap, error_fn):
    """Parse a comma-separated list of non-empty identifiers with bounded size."""
    if not isinstance(raw, str) or not raw.strip():
        raise error_fn("勾选项不能为空。")
    parts = [part.strip() for part in raw.split(",")]
    items = []
    seen = set()
    for part in parts:
        if not part or len(part) > 140:
            raise error_fn("勾选项包含无效编号。")
        if part not in seen:
            seen.add(part)
            items.append(part)
    if not items or len(items) > cap:
        raise error_fn(f"勾选项数量须在 1 至 {cap} 之间。")
    return items


def format_selected_label(items, noun="项"):
    if len(items) == 1:
        return items[0]
    preview = "、".join(items[:3])
    suffix = "等" if len(items) > 3 else ""
    return f"已勾选 {len(items)} {noun}（{preview}{suffix}）"


def _can_export_doctype(doctype):
    return bool(frappe.has_permission(doctype, "read") and (can_export(doctype) or can_export(doctype, is_owner=True)))


def export_compat_options():
    """Return live session-scoped permissions and filter options for the three compatibility exports."""
    stock_doctypes = (
        "Purchase Receipt",
        "Delivery Note",
        "Stock Entry",
        "Stock Reconciliation",
        "Sales Invoice",
        "Purchase Invoice",
    )
    readable_stock = [dt for dt in stock_doctypes if frappe.has_permission(dt, "read")]
    exportable_stock = [dt for dt in readable_stock if can_export(dt) or can_export(dt, is_owner=True)]

    sales_read = bool(frappe.has_permission("Sales Order", "read"))
    sales_export = bool(sales_read and (can_export("Sales Order") or can_export("Sales Order", is_owner=True)))
    purchase_read = bool(frappe.has_permission("Purchase Order", "read"))
    purchase_export = bool(purchase_read and (can_export("Purchase Order") or can_export("Purchase Order", is_owner=True)))

    companies = (
        frappe.get_list("Company", fields=["name"], order_by="name asc", limit_page_length=50)
        if frappe.has_permission("Company", "read") else []
    )
    company_names = [row["name"] for row in companies]
    default_company = frappe.defaults.get_user_default("Company") or ""
    if default_company not in company_names:
        default_company = company_names[0] if company_names else ""

    warehouses = (
        frappe.get_list(
            "Warehouse",
            filters={"is_group": 0},
            fields=["name", "company"],
            order_by="name asc",
            limit_page_length=200,
        )
        if frappe.has_permission("Warehouse", "read") else []
    )
    customers = (
        frappe.get_list("Customer", fields=["name", "customer_name"], order_by="name asc", limit_page_length=200)
        if frappe.has_permission("Customer", "read") else []
    )
    suppliers = (
        frappe.get_list("Supplier", fields=["name", "supplier_name"], order_by="name asc", limit_page_length=200)
        if frappe.has_permission("Supplier", "read") else []
    )
    items = (
        frappe.get_list("Item", fields=["name", "item_name"], order_by="name asc", limit_page_length=200)
        if frappe.has_permission("Item", "read") else []
    )
    currencies = (
        frappe.get_list("Currency", filters={"enabled": 1}, fields=["name"], order_by="name asc", limit_page_length=50)
        if frappe.has_permission("Currency", "read") else []
    )

    return {
        "user": frappe.session.user,
        "timezone": get_system_timezone(),
        "today": today(),
        "synthetic_preview_enabled": os.environ.get("ERP_EXPORT_SYNTHETIC_SITE") == frappe.local.site,
        "reports": {
            "sales_order_management": {
                "id": "sales_order_management",
                "can_read": sales_read,
                "can_export": sales_export,
                "api_path": "/api/business/v1/reports/sales-order-management",
                "xlsx_path": "/api/business/v1/reports/sales-order-management/xlsx",
                "native_doctype": "Sales Order",
                "native_report": "Sales Analytics",
                "can_native_export": sales_export,
            },
            "purchase_item_summary": {
                "id": "purchase_item_summary",
                "can_read": purchase_read,
                "can_export": purchase_export,
                "api_path": "/api/business/v1/reports/purchase-item-summary",
                "xlsx_path": "/api/business/v1/reports/purchase-item-summary/xlsx",
                "native_doctype": "Purchase Order",
                "native_report": "Purchase Analytics",
                "can_native_export": purchase_export,
            },
            "stock_movement_documents": {
                "id": "stock_movement_documents",
                "can_read": bool(readable_stock),
                "can_export": bool(exportable_stock),
                "api_path": "/api/business/v1/reports/stock-movement-documents",
                "xlsx_path": "/api/business/v1/reports/stock-movement-documents/xlsx",
                "native_doctype": "Stock Entry",
                "native_report": "Stock Ledger",
                "can_native_export": _can_export_doctype("Stock Entry"),
                "authorized_doctypes": readable_stock,
                "exportable_doctypes": exportable_stock,
            },
        },
        "options": {
            "companies": company_names,
            "default_company": default_company,
            "warehouses": [{"name": row["name"], "company": row.get("company") or ""} for row in warehouses],
            "customers": [{"name": row["name"], "label": row.get("customer_name") or row["name"]} for row in customers],
            "suppliers": [{"name": row["name"], "label": row.get("supplier_name") or row["name"]} for row in suppliers],
            "items": [{"name": row["name"], "label": row.get("item_name") or row["name"]} for row in items],
            "currencies": [row["name"] for row in currencies],
        },
    }


def _fields(doctype, parent=None):
    meta = frappe.get_meta(doctype)
    if frappe.session.user == "Administrator":
        return {df.fieldname for df in meta.fields} | {"name", "owner", "creation", "docstatus"}
    allowed = set(get_permitted_fields(doctype, parenttype=parent, permission_type="read"))
    # get_permitted_fields returns value-bearing columns. Check the table's own
    # permission level separately before using its children.
    levels = set(meta.get_permlevel_access("read", parenttype=parent))
    if 0 not in levels and frappe.has_permission(parent or doctype, "read"):
        levels.add(0)
    allowed.update(df.fieldname for df in meta.get_table_fields() if df.permlevel in levels)
    return allowed - {df.fieldname for df in meta.get_masked_fields()}


def _number(value):
    try:
        number = Decimal(str(value))
        return number if number.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def _sum(values):
    return sum(values, Decimal(0)) if values and None not in values else None


class AuthorizedExport:
    def __init__(self, query, download):
        self.query = query
        self.download = download
        self.company = query["company"]
        self.native_permissions = get_user_permissions(frappe.session.user)
        self.fields = {}

    def readable_fields(self, doctype, parent=None):
        key = (doctype, parent)
        if key not in self.fields:
            self.fields[key] = _fields(doctype, parent)
        return self.fields[key]

    def scope(self, link, doctype):
        grants = self.native_permissions.get(link) or []
        values = get_allowed_docs_for_doctype(grants, doctype)
        # Native permissions on a child are evaluated in its own context for
        # document checks. Intersect when both parent and child are restricted.
        return set(values) if values else None

    def in_scope(self, link, value, *doctypes):
        return all(
            allowed is None or value in allowed
            for allowed in (self.scope(link, doctype) for doctype in doctypes)
        )

    def documents(self, doctype, filters, cap, child=None):
        candidates = frappe.get_list(
            doctype, filters=filters, fields=["name"], order_by="name asc",
            group_by=f"`tab{doctype}`.`name`" if child else None, limit_page_length=cap + 1,
        )
        if len(candidates) > cap:
            raise self.limit_error()
        for row in candidates:
            try:
                doc = frappe.get_doc(doctype, row.name)
            except frappe.DoesNotExistError:
                continue
            if (doc.has_permission("read") and doc.company == self.company
                    and self.in_scope("Company", doc.company, doctype)):
                yield doc
