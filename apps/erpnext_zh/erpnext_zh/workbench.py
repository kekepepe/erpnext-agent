"""Read-only workbench. Native permissions remain authoritative on every route."""
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import frappe

CATALOG = json.loads(Path(__file__).with_name("workbench_catalog.json").read_text())

PRICE_TIERS = json.loads(Path(__file__).with_name("price_tiers.json").read_text())

def allowed_catalog():
    groups = []
    can_manage_imports = frappe.has_permission("Data Import", "create")
    for group in CATALOG:
        if group["id"] == "settings" and "System Manager" not in frappe.get_roles():
            continue
        items = []
        for source in group["items"]:
            item = dict(source)
            if "report" in item:
                report = frappe.get_doc("Report", item["report"])
                if report.disabled or not report.is_permitted():
                    continue
                if not frappe.has_permission(report.ref_doctype, "report"):
                    continue
                item["can_export"] = bool(frappe.has_permission(report.ref_doctype, "export"))
                item["can_print"] = bool(frappe.has_permission(report.ref_doctype, "print"))
            else:
                dt = item["doctype"]
                if not frappe.has_permission(dt, "read"):
                    continue
                meta = frappe.get_meta(dt)
                item["single"] = bool(meta.issingle)
                item["can_create"] = bool(frappe.has_permission(dt, "create"))
                if group["id"] != "settings":
                    item["can_import"] = bool(
                        getattr(meta, "allow_import", False) and can_manage_imports
                        and item["can_create"] and frappe.has_permission(dt, "import")
                    )
                    item["can_export"] = bool(frappe.has_permission(dt, "export"))
                    item["can_print"] = bool(frappe.has_permission(dt, "print"))
            items.append(item)
        if items:
            groups.append(dict(id=group["id"], label=group["label"], items=items))
    return groups

def expansion_context():
    """Return server-authorized expansion dashboard metadata when explicitly enabled."""
    if os.environ.get("ERP_EXPANSION_WORKBENCH_HOME") != "1":
        return {"enabled": False}
    from zoneinfo import ZoneInfo

    company = os.environ.get("ERP_EXPANSION_REPORTS_COMPANY")
    warehouses = set(json.loads(os.environ.get("ERP_EXPANSION_REPORTS_WAREHOUSES", "[]")))
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    defaults = {
        "from_date": (today - timedelta(days=6)).isoformat(),
        "to_date": today.isoformat(),
        "company": "",
    }
    allowed_domains = []
    scope = {"company": [], "warehouse": []}
    can_export = False
    if company and warehouses:
        try:
            from hardware_erp.expansion_reports_native import NativeLedger

            access = NativeLedger(frappe.session.user, company, warehouses).authorize(
                {"id": "warehouse.movements"}
            )
        except Exception:
            access = None
        if access:
            allowed_domains.append("warehouse")
            scope = dict(access.get("scope", {}))
            can_export = "export" in access.get("actions", [])
            if scope.get("company"):
                defaults["company"] = scope["company"][0]
    user_roles = set(frappe.get_roles() or [])
    if (user_roles & {"Sales User", "Sales Manager", "Administrator"}) and frappe.has_permission("Sales Order", "read"):
        if "sales" not in allowed_domains:
            allowed_domains.append("sales")
    if (user_roles & {"Purchase User", "Purchase Manager", "Administrator"}) and frappe.has_permission("Purchase Order", "read"):
        if "purchase" not in allowed_domains:
            allowed_domains.append("purchase")
    if (user_roles & {"Accounts User", "Accounts Manager", "R1财务经办", "R1财务复核", "Administrator"}) and (
        frappe.has_permission("Sales Invoice", "read") or frappe.has_permission("Purchase Invoice", "read")
    ):
        if "finance" not in allowed_domains:
            allowed_domains.append("finance")
    realtime_enabled = os.environ.get("ERP_EXPANSION_REALTIME") == "1"
    return {
        "enabled": True,
        "data_mode": "native",
        "native_metrics": ["warehouse.movements"],
        "report_endpoint": "/api/business/v1/reports/query",
        "realtime_enabled": realtime_enabled,
        "realtime_endpoint": "/api/business/v1/realtime/subscriptions",
        "realtime_actions_endpoint": "/api/business/v1/realtime/actions",
        "realtime_sources": ["stock_ledger"] if realtime_enabled else [],
        "realtime_metrics": ["warehouse.movements"] if realtime_enabled else [],
        "realtime_poll_seconds": 30,
        "realtime_stale_seconds": 60,
        "user": frappe.session.user,
        "actor_label": frappe.session.user,
        "allowed_domains": allowed_domains,
        "scope": scope,
        "defaults": defaults,
        "can_export": can_export,
    }


def commerce_context():
    """Return server-authorized commerce navigation metadata when explicitly enabled."""
    if os.environ.get("ERP_EXPANSION_COMMERCE") != "1":
        return {"enabled": False}
    try:
        from hardware_erp.commerce.model import CommerceError
        from hardware_erp.commerce.native import fixture, resolve_access

        access = resolve_access(frappe.session.user, fixture())
    except CommerceError:
        return {"enabled": False}
    except Exception:
        return {"enabled": False}
    if access.role not in {"staff", "warehouse"}:
        return {"enabled": False}
    return {
        "enabled": True,
        "role": access.role,
        "can_review": bool(access.can_review),
        "company_id": access.company,
        "warehouse_ids": list(access.warehouses),
        "api_prefix": "/api/business/v1/commerce",
    }


@frappe.whitelist()
def get_context():
    if frappe.session.user == "Guest":
        frappe.throw("请先登录", frappe.PermissionError)
    if frappe.db.get_value("User", frappe.session.user, "user_type") != "System User":
        frappe.throw("仅系统用户可以访问工作台", frappe.PermissionError)
    groups = allowed_catalog()
    recent = []
    seen = set()
    for group in groups:
        if group["id"] not in ("purchase", "sales", "stock", "payment"):
            continue
        for item in group["items"]:
            if "doctype" not in item:
                continue
            dt = item["doctype"]
            if dt in seen:
                continue
            seen.add(dt)
            # get_list applies user permissions and permission query conditions.
            for doc in frappe.get_list(dt, fields=["name", "modified", "docstatus"],
                                       order_by="modified desc", page_length=3):
                recent.append(dict(doc, doctype=dt, label=frappe._(dt)))
    recent.sort(key=lambda doc: str(doc["modified"]), reverse=True)
    context = dict(user=frappe.session.user, groups=groups, recent=recent[:12], price_tiers=PRICE_TIERS,
                   can_view_actions=bool(frappe.has_permission("Workflow Action", "read")))
    expansion = expansion_context()
    if expansion.get("enabled"):
        context["expansion"] = expansion
    commerce = commerce_context()
    if commerce.get("enabled"):
        context["commerce"] = commerce
    return context
