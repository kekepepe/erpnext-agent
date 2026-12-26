"""Read-only workbench. Native permissions remain authoritative on every route."""
import json
from pathlib import Path
import frappe

CATALOG = json.loads(Path(__file__).with_name("workbench_catalog.json").read_text())

PRICE_TIERS = json.loads(Path(__file__).with_name("price_tiers.json").read_text())

SETTINGS_ALLOWED_ROLES = frozenset({"System Manager", "企业主管", "财务与采购负责人"})
STATEMENT_ENTERPRISE_ROLES = frozenset({"企业主管", "财务与采购负责人", "业务员"})
ENTERPRISE_ROLE_PRIORITY = ("企业主管", "财务与采购负责人", "仓库负责人", "业务员")


def _is_english():
    lang = getattr(getattr(frappe, "local", None), "lang", None) or "zh"
    return str(lang).lower().startswith("en")


def _resolve_enterprise_role_label(roles):
    role_set = set(roles or ())
    for role_name in ENTERPRISE_ROLE_PRIORITY:
        if role_name in role_set:
            return role_name
    return ""


def _resolve_dashboard_access(roles=None):
    from hardware_erp.executive_dashboard import resolve_dashboard_access

    return resolve_dashboard_access(
        user=frappe.session.user,
        roles=roles if roles is not None else frappe.get_roles(),
        check_permissions=True,
    )


def allowed_catalog():
    from hardware_erp.statement_invoice.profiles import ALLOWED_ROLES

    groups = []
    roles = set(frappe.get_roles())
    statement_roles = STATEMENT_ENTERPRISE_ROLES.union(ALLOWED_ROLES)
    use_en = _is_english()
    can_manage_imports = frappe.has_permission("Data Import", "create")
    for group in CATALOG:
        if group["id"] == "settings" and not SETTINGS_ALLOWED_ROLES.intersection(roles):
            continue
        items = []
        for source in group["items"]:
            item = dict(source)
            if use_en and item.get("label_en"):
                item["label"] = item["label_en"]
            if item.get("route") == "/statement-invoice":
                if not statement_roles.intersection(roles):
                    continue
            elif "page" in item:
                if not (frappe.has_permission("Item", "read") and frappe.has_permission("Warehouse", "read")):
                    continue
                item["can_export"] = bool(frappe.has_permission("Stock Ledger Entry", "export"))
            elif "report" in item:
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
            group_label = group.get("label_en") if (use_en and group.get("label_en")) else group["label"]
            groups.append(dict(id=group["id"], label=group_label, items=items))
    return groups


@frappe.whitelist()
def set_language(lang: str):
    """Allow an authenticated System User to switch their own UI language (zh / en)."""
    if frappe.session.user == "Guest":
        frappe.throw("请先登录", frappe.PermissionError)
    if frappe.db.get_value("User", frappe.session.user, "user_type") != "System User":
        frappe.throw("仅系统用户可以切换界面语言", frappe.PermissionError)
    normalized = "en" if str(lang or "").lower().startswith("en") else "zh"
    frappe.db.set_value("User", frappe.session.user, "language", normalized)
    frappe.clear_cache(user=frappe.session.user)
    return {"language": normalized, "html_lang": "en" if normalized == "en" else "zh-CN"}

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
    roles = frappe.get_roles()
    return dict(
        user=frappe.session.user,
        groups=groups,
        recent=recent[:12],
        price_tiers=PRICE_TIERS,
        can_view_actions=bool(frappe.has_permission("Workflow Action", "read")),
        enterprise_role_label=_resolve_enterprise_role_label(roles),
        dashboard_access=_resolve_dashboard_access(roles),
    )
