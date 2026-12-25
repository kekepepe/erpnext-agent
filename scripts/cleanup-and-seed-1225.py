#!/usr/bin/env python3
"""CR-011 本地业务站清理旧测试数据、净化审批流/角色/用户并新建 12.25 全链路测试用例。

安全与合规约束：
- 默认只读预演（--dry-run）；仅在显式传入 --apply 时执行变更，且写入前自动执行站点备份；
- 绝不在源码中硬编码任何真实公司名、真实员工姓名、个人邮箱或密码（全部经 --staff-file / --remove-users 注入）；
- 绝不删除 ERPNext/Frappe 内置系统角色，绝不删除正式导入的商品主档与期初盘点草稿。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

LEGACY_COMPANIES = (
    "Phase Zero Hardware Trading Demo",
    "R1合成发布验证公司",
)

LEGACY_R1_ROLES = (
    "R1业务负责人",
    "R1财务复核",
    "R1财务经办",
    "R1库存复核",
    "R1库存经办",
    "R1销售经理",
    "R1销售经办",
    "R1采购经理",
    "R1采购经办",
)

LEGACY_WORKFLOW_PREFIXES = ("P0 ", "R1 ")
LEGACY_PARTY_PREFIXES = ("P0", "R1", "CR008", "CR009", "CR010")
LEGACY_ITEM_PREFIXES = ("P0-", "R1-", "CR008-", "CR009-", "CR010-")
LEGACY_PRICE_LISTS = ("R1合成采购价目表", "R1合成销售价目表")
LEGACY_WORKFLOW_STATES = (
    "待负责人复核",
    "待业务经理复核",
    "待财务复核",
    "待财务撤销复核",
)
DEMO_ENGLISH_WAREHOUSES = (
    "Stores",
    "Finished Goods",
    "Work In Progress",
    "Goods In Transit",
)

ENTERPRISE_WORKFLOW_NAMES = {
    "Purchase Order": ("企业采购订单审批", "财务与采购负责人"),
    "Purchase Invoice": ("企业采购发票审批", "财务与采购负责人"),
    "Payment Entry": ("企业收付款审批", "财务与采购负责人"),
    "Sales Order": ("企业销售订单审批", "企业主管"),
    "Sales Invoice": ("企业销售发票审批", "企业主管"),
    "Purchase Receipt": ("企业采购入库审批", "仓库负责人"),
    "Delivery Note": ("企业销售出库审批", "仓库负责人"),
    "Stock Entry": ("企业库存流水审批", "仓库负责人"),
    "Stock Reconciliation": ("企业盘点调整审批", "仓库负责人"),
}

SEED_POSTING_DATE = "2026-12-25"
SEED_DELIVERY_DATE = "2026-12-30"
SEED_PREFIX = "1225"

SEED_1225_CUSTOMERS = (
    {
        "customer_name": "1225测试客户-远洋船务",
        "customer_type": "Company",
        "default_price_list": "预设售价一档",
    },
    {
        "customer_name": "1225测试客户-海港机电",
        "customer_type": "Company",
        "default_price_list": "预设售价二档",
    },
    {
        "customer_name": "1225测试客户-电商零售",
        "customer_type": "Individual",
        "default_price_list": "零售价",
    },
)

SEED_1225_SUPPLIERS = (
    {"supplier_name": "1225测试供应商-华东五金工具", "supplier_type": "Company"},
    {"supplier_name": "1225测试供应商-船用机电耗材", "supplier_type": "Company"},
)

SEED_1225_ITEMS = (
    {
        "item_code": "1225-IMPA-610101",
        "impa_code": "610101",
        "item_name": "船用重型棘轮扳手",
        "short_name": "棘轮扳手",
        "english_name": "Marine Heavy Ratchet Wrench",
        "specification": "19mm 铬钒钢",
        "model": "MRW-19",
        "brand": "1225海盾",
        "uom": "把",
        "tax_inclusive_rate": 113.00,
        "stock_by_warehouse": {"主仓库": 60.0, "电商仓库": 20.0},
        "prices": {
            "零售价": 135.00,
            "预设售价一档": 113.00,
            "预设售价二档": 118.00,
            "预设售价三档": 122.00,
            "预设售价四档": 126.00,
            "预设售价五档": 130.00,
        },
    },
    {
        "item_code": "1225-IMPA-610205",
        "impa_code": "610205",
        "item_name": "不锈钢船用套筒组套",
        "short_name": "套筒组套",
        "english_name": "Stainless Marine Socket Set",
        "specification": "32件公制",
        "model": "MSS-32",
        "brand": "1225精工",
        "uom": "套",
        "tax_inclusive_rate": 339.00,
        "stock_by_warehouse": {"主仓库": 40.0, "电商仓库": 15.0},
        "prices": {
            "零售价": 399.00,
            "预设售价一档": 339.00,
            "预设售价二档": 352.00,
            "预设售价三档": 365.00,
            "预设售价四档": 378.00,
            "预设售价五档": 389.00,
        },
    },
    {
        "item_code": "1225-IMPA-610312",
        "impa_code": "610312",
        "item_name": "防爆铜质活口扳手",
        "short_name": "防爆扳手",
        "english_name": "Non-Sparking Adjustable Wrench",
        "specification": "300mm 铍青铜",
        "model": "NSAW-300",
        "brand": "1225海盾",
        "uom": "只",
        "tax_inclusive_rate": 226.00,
        "stock_by_warehouse": {"主仓库": 35.0, "电商仓库": 10.0},
        "prices": {
            "零售价": 268.00,
            "预设售价一档": 226.00,
            "预设售价二档": 236.00,
            "预设售价三档": 246.00,
            "预设售价四档": 256.00,
            "预设售价五档": 262.00,
        },
    },
    {
        "item_code": "1225-IMPA-610418",
        "impa_code": "610418",
        "item_name": "耐高温船用焊工手套",
        "short_name": "焊工手套",
        "english_name": "Heat-Resistant Welding Gloves",
        "specification": "14寸加厚牛皮",
        "model": "HWG-14",
        "brand": "1225远洋",
        "uom": "副",
        "tax_inclusive_rate": 45.20,
        "stock_by_warehouse": {"主仓库": 100.0, "电商仓库": 50.0},
        "prices": {
            "零售价": 58.00,
            "预设售价一档": 45.20,
            "预设售价二档": 48.00,
            "预设售价三档": 50.00,
            "预设售价四档": 52.00,
            "预设售价五档": 55.00,
        },
    },
    {
        "item_code": "1225-IMPA-610522",
        "impa_code": "610522",
        "item_name": "高速钢麻花钻头",
        "short_name": "麻花钻头",
        "english_name": "HSS Twist Drill Bit",
        "specification": "12mm 含钴",
        "model": "HSS-12",
        "brand": "1225精工",
        "uom": "支",
        "tax_inclusive_rate": 28.25,
        "stock_by_warehouse": {"主仓库": 120.0, "电商仓库": 40.0},
        "prices": {
            "零售价": 36.00,
            "预设售价一档": 28.25,
            "预设售价二档": 30.00,
            "预设售价三档": 31.50,
            "预设售价四档": 33.00,
            "预设售价五档": 34.50,
        },
    },
    {
        "item_code": "1225-IMPA-610606",
        "impa_code": "610606",
        "item_name": "船用甲板除锈油石",
        "short_name": "除锈油石",
        "english_name": "Marine Deck Honing Stone",
        "specification": "200×50×25mm",
        "model": "MHS-200",
        "brand": "1225远洋",
        "uom": "块",
        "tax_inclusive_rate": 56.50,
        "stock_by_warehouse": {"主仓库": 80.0, "电商仓库": 30.0},
        "prices": {
            "零售价": 68.00,
            "预设售价一档": 56.50,
            "预设售价二档": 59.00,
            "预设售价三档": 61.50,
            "预设售价四档": 64.00,
            "预设售价五档": 66.00,
        },
    },
)


def build_clean_enterprise_workflow_spec(doctype: str, company: str, enterprise_transitions_fn) -> dict:
    """Return a clean pure-enterprise Chinese Workflow specification (no R1/P0 rows)."""
    if doctype not in ENTERPRISE_WORKFLOW_NAMES:
        raise ValueError(f"Unsupported enterprise workflow doctype: {doctype}")
    wf_name, primary_approver = ENTERPRISE_WORKFLOW_NAMES[doctype]
    return {
        "workflow_name": wf_name,
        "document_type": doctype,
        "is_active": 1,
        "send_email_alert": 0,
        "workflow_state_field": "workflow_state",
        "states": [
            {"state": "Pending", "doc_status": "0", "allow_edit": "All"},
            {"state": "Approved", "doc_status": "1", "allow_edit": primary_approver},
            {"state": "Rejected", "doc_status": "2", "allow_edit": primary_approver},
        ],
        "transitions": enterprise_transitions_fn(doctype, company),
    }


def is_legacy_test_party(name: str) -> bool:
    text = str(name or "").strip()
    return any(text.startswith(prefix) for prefix in LEGACY_PARTY_PREFIXES)


def is_legacy_test_item(item_code: str) -> bool:
    text = str(item_code or "").strip()
    return any(text.startswith(prefix) for prefix in LEGACY_ITEM_PREFIXES)


def is_seed_1225_item(item_code: str) -> bool:
    return str(item_code or "").strip().startswith("1225-IMPA-")


def is_seed_1225_party(name: str) -> bool:
    return str(name or "").strip().startswith("1225测试")


def is_legacy_test_user(email: str, extra_remove: set[str] | None = None) -> bool:
    value = str(email or "").strip().lower()
    if value in ("administrator", "guest"):
        return False
    if extra_remove and value in extra_remove:
        return True
    return value.endswith("@example.invalid") and (value.startswith("p0.") or value.startswith("r1."))


def _run_in_frappe(manifest: dict, apply: bool, remove_users: list[str], skip_backup: bool) -> dict:
    os.chdir("/home/frappe/frappe-bench/sites")
    import frappe
    from frappe.model.workflow import apply_workflow
    from hardware_erp import enterprise_roles as er
    from hardware_erp import inventory_control as ic

    frappe.init(site="frontend")
    frappe.connect()
    frappe.set_user("Administrator")

    try:
        normalized = er.validate_staff_manifest(manifest)
        company = normalized["company"]
        if frappe.db.exists("Company", company) != company:
            raise ValueError("Target business company does not exist on site.")

        extra_remove = {u.strip().lower() for u in remove_users if u.strip()}
        keep_emails = {u["email"].lower() for u in normalized["users"]}
        if extra_remove & keep_emails:
            raise ValueError("remove_users overlaps with manifest staff users.")

        plan = {
            "applied": bool(apply),
            "legacy_companies": [c for c in LEGACY_COMPANIES if frappe.db.exists("Company", c)],
            "legacy_customers": [
                c for c in frappe.get_all("Customer", pluck="name")
                if is_legacy_test_party(c) or is_seed_1225_party(c)
            ],
            "legacy_suppliers": [
                s for s in frappe.get_all("Supplier", pluck="name")
                if is_legacy_test_party(s) or is_seed_1225_party(s)
            ],
            "legacy_items": [
                i for i in frappe.get_all("Item", pluck="name")
                if is_legacy_test_item(i) or is_seed_1225_item(i)
            ],
            "legacy_price_lists": [pl for pl in LEGACY_PRICE_LISTS if frappe.db.exists("Price List", pl)],
            "legacy_r1_roles": [r for r in LEGACY_R1_ROLES if frappe.db.exists("Role", r)],
            "legacy_users_count": sum(
                1 for u in frappe.get_all("User", pluck="name") if is_legacy_test_user(u, extra_remove)
            ),
            "legacy_workflows": [
                w for w in frappe.get_all("Workflow", pluck="name")
                if any(w.startswith(p) for p in LEGACY_WORKFLOW_PREFIXES)
            ],
            "preserved_real_items": sum(
                1 for i in frappe.get_all("Item", pluck="name")
                if not is_legacy_test_item(i) and not is_seed_1225_item(i)
            ),
        }

        if not apply:
            return {"dry_run": True, "plan": plan}

        if not skip_backup:
            subprocess.run(
                ["bench", "--site", "frontend", "backup", "--with-files"],
                cwd="/home/frappe/frappe-bench",
                check=True,
                stdout=subprocess.DEVNULL,
            )

        # 1. Clean legacy companies using ERPNext v16 native Transaction Deletion Record
        for legacy_co in list(plan["legacy_companies"]):
            for sre_name in frappe.get_all("Stock Reservation Entry", filters={"company": legacy_co}, pluck="name"):
                sre = frappe.get_doc("Stock Reservation Entry", sre_name)
                if sre.docstatus == 1:
                    sre.flags.ignore_permissions = True
                    sre.cancel()
                frappe.delete_doc("Stock Reservation Entry", sre_name, force=1, ignore_permissions=True)
            frappe.db.commit()

            tdr = frappe.get_doc({
                "doctype": "Transaction Deletion Record",
                "company": legacy_co,
                "process_in_single_transaction": 1,
            })
            tdr.insert(ignore_permissions=True)
            tdr.generate_to_delete_list()
            tdr.reload()
            tdr.submit()
            frappe.db.commit()

            # Remove lingering references (Item Default, Party Account, User Permission, DefaultValue, Warehouses)
            for dt, field in (
                ("Item Default", "company"),
                ("Party Account", "company"),
                ("User Permission", "for_value"),
            ):
                if dt == "User Permission":
                    for row_name in frappe.get_all(dt, filters={"allow": "Company", "for_value": legacy_co}, pluck="name"):
                        frappe.delete_doc(dt, row_name, force=1, ignore_permissions=True)
                else:
                    frappe.db.delete(dt, {field: legacy_co})
            for wh_name in frappe.get_all("Warehouse", filters={"company": legacy_co}, pluck="name"):
                for up in frappe.get_all("User Permission", filters={"allow": "Warehouse", "for_value": wh_name}, pluck="name"):
                    frappe.delete_doc("User Permission", up, force=1, ignore_permissions=True)
            frappe.db.delete("DefaultValue", {"defvalue": legacy_co})
            # Clear company defaults on remaining records
            for wh in frappe.get_all("Warehouse", filters={"company": legacy_co, "is_group": 0}, pluck="name"):
                frappe.db.delete("Bin", {"warehouse": wh})
                frappe.delete_doc("Warehouse", wh, force=1, ignore_permissions=True)
            for wh in frappe.get_all("Warehouse", filters={"company": legacy_co, "is_group": 1}, pluck="name"):
                frappe.delete_doc("Warehouse", wh, force=1, ignore_permissions=True)
            frappe.delete_doc("Company", legacy_co, force=1, ignore_permissions=True)
            frappe.db.commit()

        # 2. Clean legacy test vouchers & previous 1225 seed vouchers in the target business company
        # Strictly preserve real catalog items and the 32 real opening Stock Reconciliations.
        target_test_items = set(plan["legacy_items"])
        target_test_parties = set(plan["legacy_customers"]) | set(plan["legacy_suppliers"])

        def _voucher_is_test(dt: str, name: str) -> bool:
            doc = frappe.get_doc(dt, name)
            party = doc.get("customer") or doc.get("supplier") or doc.get("party_name")
            if party and (party in target_test_parties or is_legacy_test_party(party) or is_seed_1225_party(party)):
                return True
            if dt == "Stock Reservation Entry":
                ic_code = doc.get("item_code")
                return bool(ic_code and (ic_code in target_test_items or is_legacy_test_item(ic_code) or is_seed_1225_item(ic_code)))
            items = [row.get("item_code") for row in (doc.get("items") or []) if row.get("item_code")]
            if items and all(
                (x in target_test_items or is_legacy_test_item(x) or is_seed_1225_item(x)) for x in items
            ):
                return True
            return False

        cleanup_order = (
            "Stock Reservation Entry",
            "Delivery Note",
            "Purchase Receipt",
            "Sales Invoice",
            "Purchase Invoice",
            "Payment Entry",
            "Sales Order",
            "Purchase Order",
            "Quotation",
            "Stock Entry",
            "Stock Reconciliation",
        )
        # Cancel submitted test vouchers in reverse dependency order, then delete.
        for dt in cleanup_order:
            names = frappe.get_all(dt, filters={"company": company}, order_by="creation desc", pluck="name")
            for name in names:
                if not _voucher_is_test(dt, name):
                    continue
                doc = frappe.get_doc(dt, name)
                if doc.docstatus == 1:
                    doc.flags.ignore_permissions = True
                    doc.flags.ignore_validate = True
                    doc.flags.ignore_links = True
                    # Bypass enterprise workflow cancel guard only during administrative test-fixture teardown
                    if dt in er.APPROVERS:
                        frappe.db.set_value(dt, name, "workflow_state", "Rejected", update_modified=False)
                        doc.reload()
                    doc.cancel()
            frappe.db.commit()

        for dt in cleanup_order:
            names = frappe.get_all(dt, filters={"company": company}, order_by="creation desc", pluck="name")
            for name in names:
                if not _voucher_is_test(dt, name):
                    continue
                if dt in ("Stock Entry", "Delivery Note", "Purchase Receipt", "Sales Invoice", "Purchase Invoice", "Payment Entry", "Stock Reconciliation"):
                    frappe.db.delete("GL Entry", {"voucher_type": dt, "voucher_no": name})
                    frappe.db.delete("Stock Ledger Entry", {"voucher_type": dt, "voucher_no": name})
                    frappe.db.delete("Payment Ledger Entry", {"voucher_type": dt, "voucher_no": name})
                frappe.delete_doc(dt, name, force=1, ignore_permissions=True)
            frappe.db.commit()

        # 3. Delete legacy test Customers, Suppliers, Price Lists, and test Items (strictly preserving real catalog!)
        for cust in list(plan["legacy_customers"]):
            if frappe.db.exists("Customer", cust):
                frappe.delete_doc("Customer", cust, force=1, ignore_permissions=True)
        for supp in list(plan["legacy_suppliers"]):
            if frappe.db.exists("Supplier", supp):
                frappe.delete_doc("Supplier", supp, force=1, ignore_permissions=True)
        for pl in list(plan["legacy_price_lists"]):
            if frappe.db.exists("Price List", pl):
                for ip_name in frappe.get_all("Item Price", filters={"price_list": pl}, pluck="name"):
                    frappe.delete_doc("Item Price", ip_name, force=1, ignore_permissions=True)
                frappe.delete_doc("Price List", pl, force=1, ignore_permissions=True)
        for item_code in list(plan["legacy_items"]):
            if frappe.db.exists("Item", item_code):
                for ip_name in frappe.get_all("Item Price", filters={"item_code": item_code}, pluck="name"):
                    frappe.delete_doc("Item Price", ip_name, force=1, ignore_permissions=True)
                frappe.db.delete("Bin", {"item_code": item_code})
                frappe.db.delete("Stock Ledger Entry", {"item_code": item_code})
                frappe.delete_doc("Item", item_code, force=1, ignore_permissions=True)
        frappe.db.commit()

        # 4. Upgrade 9 active Workflows to clean Chinese enterprise Workflows & remove legacy P0/R1 workflows + R1 roles
        # Ensure the 4 custom enterprise roles exist first
        for role_name in er.ROLE_KEYS.values():
            if not frappe.db.exists("Role", role_name):
                frappe.get_doc({"doctype": "Role", "role_name": role_name, "desk_access": 1, "is_custom": 1}).insert(ignore_permissions=True)
        for state_name in ("Pending", "Approved", "Rejected"):
            if not frappe.db.exists("Workflow State", state_name):
                frappe.get_doc({"doctype": "Workflow State", "workflow_state_name": state_name}).insert(ignore_permissions=True)
        for action_name in ("批准", "撤销"):
            if not frappe.db.exists("Workflow Action Master", action_name):
                frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": action_name}).insert(ignore_permissions=True)

        # Deactivate & delete legacy P0/R1 workflows first so unique active workflow per doctype holds cleanly
        for wf_name in list(plan["legacy_workflows"]):
            if frappe.db.exists("Workflow", wf_name):
                frappe.db.set_value("Workflow", wf_name, "is_active", 0)
                frappe.delete_doc("Workflow", wf_name, force=1, ignore_permissions=True)
        frappe.db.commit()

        for dt in er.APPROVERS:
            spec = build_clean_enterprise_workflow_spec(dt, company, er.enterprise_transitions)
            wf_name = spec["workflow_name"]
            if frappe.db.exists("Workflow", wf_name):
                wf_doc = frappe.get_doc("Workflow", wf_name)
                wf_doc.is_active = 1
                wf_doc.send_email_alert = 0
                wf_doc.workflow_state_field = "workflow_state"
                wf_doc.set("states", spec["states"])
                wf_doc.set("transitions", spec["transitions"])
                wf_doc.save(ignore_permissions=True)
            else:
                wf_doc = frappe.get_doc({"doctype": "Workflow", **spec})
                wf_doc.insert(ignore_permissions=True)
        frappe.db.commit()

        # Delete unused R1 workflow states
        for state_name in LEGACY_WORKFLOW_STATES:
            if frappe.db.exists("Workflow State", state_name):
                try:
                    frappe.delete_doc("Workflow State", state_name, force=1, ignore_permissions=True)
                except Exception:
                    pass

        # Physically delete all 9 R1* test roles (clean Custom DocPerm / Custom Role / Has Role / User Permission refs first)
        for r1_role in list(plan["legacy_r1_roles"]):
            frappe.db.delete("Custom DocPerm", {"role": r1_role})
            frappe.db.delete("Has Role", {"role": r1_role})
            frappe.db.delete("DocPerm", {"role": r1_role})
            for cr_name in frappe.get_all("Custom Role", pluck="name"):
                cr = frappe.get_doc("Custom Role", cr_name)
                kept = [r for r in cr.roles if r.role != r1_role]
                if len(kept) != len(cr.roles):
                    cr.set("roles", [{"role": r.role} for r in kept])
                    cr.save(ignore_permissions=True)
            frappe.db.delete("User Permission", {"allow": "Role", "for_value": r1_role})
            if frappe.db.exists("Role", r1_role):
                frappe.delete_doc("Role", r1_role, force=1, ignore_permissions=True)
        frappe.db.commit()

        # 5. Delete all 14 legacy P0/R1 test users + approved extra removals
        removed_users_count = 0
        for user_email in list(frappe.get_all("User", pluck="name")):
            if not is_legacy_test_user(user_email, extra_remove):
                continue
            frappe.db.delete("User Permission", {"user": user_email})
            frappe.db.delete("Sessions", {"user": user_email})
            frappe.db.delete("DefaultValue", {"parent": user_email})
            frappe.db.delete("Token Cache", {"user": user_email})
            # Re-own non-business logs or comments if needed so delete_doc succeeds cleanly
            for log_dt in ("Activity Log", "Comment", "Version", "Communication", "Access Log"):
                if frappe.db.has_column(log_dt, "user"):
                    frappe.db.delete(log_dt, {"user": user_email})
            frappe.delete_doc("User", user_email, force=1, ignore_permissions=True)
            removed_users_count += 1
        frappe.db.commit()

        # 6. Apply enterprise configuration (4 roles, Custom DocPerm, pages, 9 workflows, 7 staff + admin)
        er_report = er.configure_enterprise_access(company, staff_manifest=normalized, apply=True)
        # Ensure Global Defaults default_company is set to target business company
        frappe.db.set_single_value("Global Defaults", "default_company", company)
        frappe.db.commit()

        # Fix Frappe v16 jQuery $(column_html) crash on non-subject Field columns in 简体中文列表名称-* Client Scripts
        # Subject column (title_field or name) expects plain text; non-subject name Field expects HTML <span>.
        fixed_client_scripts = 0
        for cs in frappe.get_all(
            "Client Script",
            filters=[["name", "like", "简体中文列表名称-%"]],
            fields=["name", "dt", "script"],
        ):
            dt_name = cs.dt
            if not dt_name or not frappe.db.exists("DocType", dt_name):
                continue
            meta = frappe.get_meta(dt_name)
            title_field = meta.title_field
            subject_field = title_field or "name"
            fields = [f for f in ("name", title_field) if f]
            rebuilt = f"const dt = {json.dumps(dt_name)};\n"
            rebuilt += "const settings = frappe.listview_settings[dt] || {};\n"
            rebuilt += "settings.formatters = Object.assign({}, settings.formatters);\n"
            for field in fields:
                if field == subject_field:
                    rebuilt += f'settings.formatters[{json.dumps(field)}] = value => frappe.utils.escape_html(__(String(value || \'\')));\n'
                else:
                    rebuilt += f'settings.formatters[{json.dumps(field)}] = value => \'<span class="ellipsis">\' + frappe.utils.escape_html(__(String(value || \'\'))) + \'</span>\';\n'
            rebuilt += "frappe.listview_settings[dt] = settings;\n"
            if rebuilt != (cs.script or ""):
                frappe.db.set_value("Client Script", cs.name, "script", rebuilt)
                fixed_client_scripts += 1

        # Show username directly in User list view via native Property Setter (remove raw List View Settings override)
        if frappe.db.exists("List View Settings", "User"):
            frappe.delete_doc("List View Settings", "User", force=1, ignore_permissions=True)
        ps_name = "User-username-in_list_view"
        if frappe.db.exists("Property Setter", ps_name):
            frappe.db.set_value("Property Setter", ps_name, "value", "1")
        else:
            frappe.get_doc({
                "doctype": "Property Setter",
                "name": ps_name,
                "doctype_or_field": "DocField",
                "doc_type": "User",
                "field_name": "username",
                "property": "in_list_view",
                "property_type": "Check",
                "value": "1",
            }).insert(ignore_permissions=True)
        # Clear stale User list sort preferences so clean default shows all 8 active users at top
        frappe.db.sql("DELETE FROM `__UserSettings` WHERE doctype IN ('User', 'Role', 'Company', 'Customer', 'Supplier')")
        frappe.db.commit()

        # 7. Ensure warehouses & Stock Settings
        frappe.db.set_single_value("Stock Settings", "enable_stock_reservation", 1)
        frappe.db.set_single_value("Stock Settings", "auto_reserve_stock", 0)
        wh_list = ic.ensure_default_warehouses(company)
        main_wh, ecom_wh = wh_list[0], wh_list[1]
        wh_map = {"主仓库": main_wh, "电商仓库": ecom_wh}

        # Disable unused English demo warehouses with zero stock so dropdowns stay focused on 主仓库 & 电商仓库
        disabled_demo_warehouses = []
        for wh in frappe.get_all(
            "Warehouse",
            filters={"company": company, "is_group": 0, "disabled": 0},
            fields=["name", "warehouse_name"],
        ):
            if wh.warehouse_name in DEMO_ENGLISH_WAREHOUSES:
                total_qty = frappe.db.sql(
                    "SELECT COALESCE(SUM(ABS(actual_qty)), 0) FROM tabBin WHERE warehouse = %s",
                    (wh.name,),
                )[0][0]
                if float(total_qty or 0) == 0.0:
                    frappe.db.set_value("Warehouse", wh.name, "disabled", 1)
                    disabled_demo_warehouses.append(wh.name)
        # Point Stock Settings, global default, and Item Default from disabled demo Stores to active 主仓库
        if frappe.db.get_single_value("Stock Settings", "default_warehouse") != main_wh:
            frappe.db.set_single_value("Stock Settings", "default_warehouse", main_wh)
        frappe.defaults.set_global_default("default_warehouse", main_wh)
        if disabled_demo_warehouses:
            frappe.db.sql(
                "UPDATE `tabItem Default` SET default_warehouse = %s WHERE company = %s AND default_warehouse IN %s",
                (main_wh, company, tuple(disabled_demo_warehouses)),
            )
        frappe.db.commit()

        # 8. Seed fresh 12.25 enterprise test cases under the target business company
        # Resolve staff role emails from manifest (no hardcoded real emails!)
        role_emails: dict[str, list[str]] = {}
        for u in normalized["users"]:
            role_emails.setdefault(u["role_key"], []).append(u["email"])
        clerk_email = role_emails["sales_purchase_clerk"][0]
        warehouse_email = role_emails["warehouse_manager"][0]
        finance_email = role_emails["finance_purchase_lead"][0]
        director_email = role_emails["director"][0]

        # Ensure Brands & UOMs & Price Lists exist
        for item_spec in SEED_1225_ITEMS:
            if not frappe.db.exists("UOM", item_spec["uom"]):
                frappe.get_doc({"doctype": "UOM", "uom_name": item_spec["uom"], "enabled": 1}).insert(ignore_permissions=True)
            if not frappe.db.exists("Brand", item_spec["brand"]):
                frappe.get_doc({"doctype": "Brand", "brand": item_spec["brand"]}).insert(ignore_permissions=True)
        for pl_name in ("零售价", "预设售价一档", "预设售价二档", "预设售价三档", "预设售价四档", "预设售价五档"):
            if not frappe.db.exists("Price List", pl_name):
                frappe.get_doc({
                    "doctype": "Price List",
                    "price_list_name": pl_name,
                    "currency": "CNY",
                    "selling": 1,
                    "buying": 0,
                    "enabled": 1,
                }).insert(ignore_permissions=True)

        # Delete any legacy R1/P0 Customer Groups & Supplier Groups and resolve clean standard groups
        for cg in frappe.get_all("Customer Group", pluck="name"):
            if is_legacy_test_party(cg):
                try:
                    frappe.delete_doc("Customer Group", cg, force=1, ignore_permissions=True)
                except Exception:
                    pass
        for sg in frappe.get_all("Supplier Group", pluck="name"):
            if is_legacy_test_party(sg):
                try:
                    frappe.delete_doc("Supplier Group", sg, force=1, ignore_permissions=True)
                except Exception:
                    pass
        frappe.db.commit()

        commercial_group = (
            "Commercial" if frappe.db.exists("Customer Group", "Commercial")
            else frappe.db.get_value("Customer Group", {"is_group": 0, "name": ["not like", "R1%"]}, "name")
            or "All Customer Groups"
        )
        individual_group = (
            "Individual" if frappe.db.exists("Customer Group", "Individual")
            else commercial_group
        )
        territory = frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories"
        supp_group = (
            "Hardware" if frappe.db.exists("Supplier Group", "Hardware")
            else frappe.db.get_value("Supplier Group", {"is_group": 0, "name": ["not like", "R1%"]}, "name")
            or "All Supplier Groups"
        )

        created_customers = []
        for c_spec in SEED_1225_CUSTOMERS:
            doc = frappe.get_doc({
                "doctype": "Customer",
                "customer_name": c_spec["customer_name"],
                "customer_type": c_spec["customer_type"],
                "customer_group": individual_group if c_spec["customer_type"] == "Individual" else commercial_group,
                "territory": territory,
                "default_currency": "CNY",
                "default_price_list": c_spec["default_price_list"],
            })
            doc.insert(ignore_permissions=True)
            created_customers.append(doc.name)

        created_suppliers = []
        for s_spec in SEED_1225_SUPPLIERS:
            doc = frappe.get_doc({
                "doctype": "Supplier",
                "supplier_name": s_spec["supplier_name"],
                "supplier_type": s_spec["supplier_type"],
                "supplier_group": supp_group,
                "default_currency": "CNY",
            })
            doc.insert(ignore_permissions=True)
            created_suppliers.append(doc.name)
        frappe.db.commit()

        # Create the 6 12.25 items + opening stock in 主仓库 & 电商仓库 as the director via CR-008 save_inventory_row
        frappe.set_user(director_email)
        created_items = []
        for item_spec in SEED_1225_ITEMS:
            first_wh_label, first_qty = next(iter(item_spec["stock_by_warehouse"].items()))
            res = ic.save_inventory_row({
                "is_new": True,
                "company": company,
                "warehouse": wh_map[first_wh_label],
                "item_code": item_spec["item_code"],
                "impa_code": item_spec["impa_code"],
                "item_name": item_spec["item_name"],
                "short_name": item_spec["short_name"],
                "english_name": item_spec["english_name"],
                "specification": item_spec["specification"],
                "model": item_spec["model"],
                "brand": item_spec["brand"],
                "uom": item_spec["uom"],
                "qty": first_qty,
                "tax_inclusive_rate": item_spec["tax_inclusive_rate"],
                "prices": item_spec["prices"],
                "submit_stock_adjustment": True,
            })
            for wh_label, qty in list(item_spec["stock_by_warehouse"].items())[1:]:
                ic.save_inventory_row({
                    "is_new": False,
                    "company": company,
                    "warehouse": wh_map[wh_label],
                    "item_code": item_spec["item_code"],
                    "impa_code": item_spec["impa_code"],
                    "item_name": item_spec["item_name"],
                    "short_name": item_spec["short_name"],
                    "english_name": item_spec["english_name"],
                    "specification": item_spec["specification"],
                    "model": item_spec["model"],
                    "brand": item_spec["brand"],
                    "uom": item_spec["uom"],
                    "qty": qty,
                    "tax_inclusive_rate": item_spec["tax_inclusive_rate"],
                    "submit_stock_adjustment": True,
                })
            created_items.append(res["row"]["item_code"])
        frappe.db.commit()

        # Seed 6 real workflow scenarios using exact enterprise roles
        seeded_docs = {}

        # Scenario 1: Sales Quotation Draft (by clerk)
        frappe.set_user(clerk_email)
        qtn = frappe.get_doc({
            "doctype": "Quotation",
            "quotation_to": "Customer",
            "party_name": "1225测试客户-远洋船务",
            "company": company,
            "transaction_date": SEED_POSTING_DATE,
            "valid_till": SEED_DELIVERY_DATE,
            "currency": "CNY",
            "selling_price_list": "预设售价一档",
            "items": [
                {"item_code": "1225-IMPA-610101", "qty": 10, "uom": "把", "rate": 113.00, "warehouse": main_wh},
                {"item_code": "1225-IMPA-610205", "qty": 5, "uom": "套", "rate": 339.00, "warehouse": main_wh},
            ],
        })
        qtn.insert()
        seeded_docs["quotation_draft"] = qtn.name

        # Scenario 2: Approved Sales Order + Hard Stock Lock (clerk creates -> director approves -> warehouse reserves)
        so_locked = frappe.get_doc({
            "doctype": "Sales Order",
            "customer": "1225测试客户-远洋船务",
            "company": company,
            "transaction_date": SEED_POSTING_DATE,
            "delivery_date": SEED_DELIVERY_DATE,
            "currency": "CNY",
            "selling_price_list": "预设售价一档",
            "items": [
                {"item_code": "1225-IMPA-610101", "qty": 15, "uom": "把", "rate": 113.00, "warehouse": main_wh, "delivery_date": SEED_DELIVERY_DATE},
                {"item_code": "1225-IMPA-610205", "qty": 10, "uom": "套", "rate": 339.00, "warehouse": main_wh, "delivery_date": SEED_DELIVERY_DATE},
            ],
        })
        so_locked.insert()
        frappe.set_user(director_email)
        apply_workflow(frappe.get_doc("Sales Order", so_locked.name), "批准")
        frappe.set_user(warehouse_email)
        lock_res = ic.manage_sales_order_reservation(so_locked.name, action="reserve")
        seeded_docs["so_approved_locked"] = so_locked.name
        seeded_docs["stock_reservations"] = [
            e["name"] for line in lock_res.get("lines", []) for e in line.get("entries", [])
        ]

        # Scenario 3: Approved Sales Order + Draft Delivery Note (demonstrates 已出库未核算)
        frappe.set_user(clerk_email)
        so_unbilled_out = frappe.get_doc({
            "doctype": "Sales Order",
            "customer": "1225测试客户-海港机电",
            "company": company,
            "transaction_date": SEED_POSTING_DATE,
            "delivery_date": SEED_DELIVERY_DATE,
            "currency": "CNY",
            "selling_price_list": "预设售价二档",
            "items": [
                {"item_code": "1225-IMPA-610312", "qty": 8, "uom": "只", "rate": 236.00, "warehouse": main_wh, "delivery_date": SEED_DELIVERY_DATE},
            ],
        })
        so_unbilled_out.insert()
        frappe.set_user(director_email)
        apply_workflow(frappe.get_doc("Sales Order", so_unbilled_out.name), "批准")
        frappe.set_user(warehouse_email)
        from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note
        dn_draft = make_delivery_note(so_unbilled_out.name)
        dn_draft.posting_date = SEED_POSTING_DATE
        dn_draft.set_posting_time = 1
        dn_draft.insert()
        seeded_docs["so_approved_for_delivery"] = so_unbilled_out.name
        seeded_docs["delivery_note_draft"] = dn_draft.name

        # Scenario 4: Approved Purchase Order + Draft Purchase Receipt (demonstrates 已入库未核算 & dedup)
        frappe.set_user(clerk_email)
        po_approved = frappe.get_doc({
            "doctype": "Purchase Order",
            "supplier": "1225测试供应商-华东五金工具",
            "company": company,
            "transaction_date": SEED_POSTING_DATE,
            "schedule_date": SEED_DELIVERY_DATE,
            "currency": "CNY",
            "items": [
                {"item_code": "1225-IMPA-610418", "qty": 30, "uom": "副", "rate": 40.00, "warehouse": main_wh, "schedule_date": SEED_DELIVERY_DATE},
                {"item_code": "1225-IMPA-610522", "qty": 25, "uom": "支", "rate": 25.00, "warehouse": ecom_wh, "schedule_date": SEED_DELIVERY_DATE},
            ],
        })
        po_approved.insert()
        frappe.set_user(finance_email)
        apply_workflow(frappe.get_doc("Purchase Order", po_approved.name), "批准")
        frappe.set_user(warehouse_email)
        from erpnext.buying.doctype.purchase_order.purchase_order import make_purchase_receipt
        pr_draft = make_purchase_receipt(po_approved.name)
        pr_draft.posting_date = SEED_POSTING_DATE
        pr_draft.set_posting_time = 1
        # Receive 20 of 30 on first line only -> demonstrates both draft PR (20) and remaining PO on-order (10 + 25) dedup!
        pr_draft.items = [pr_draft.items[0]]
        pr_draft.items[0].qty = 20
        pr_draft.insert()
        seeded_docs["po_approved_for_receipt"] = po_approved.name
        seeded_docs["purchase_receipt_draft"] = pr_draft.name

        # Scenario 5: Pending Purchase Order Draft (ready for 财务与采购负责人 to approve in Desk)
        frappe.set_user(clerk_email)
        po_pending = frappe.get_doc({
            "doctype": "Purchase Order",
            "supplier": "1225测试供应商-船用机电耗材",
            "company": company,
            "transaction_date": SEED_POSTING_DATE,
            "schedule_date": SEED_DELIVERY_DATE,
            "currency": "CNY",
            "items": [
                {"item_code": "1225-IMPA-610606", "qty": 40, "uom": "块", "rate": 50.00, "warehouse": main_wh, "schedule_date": SEED_DELIVERY_DATE},
            ],
        })
        po_pending.insert()
        seeded_docs["po_pending_approval"] = po_pending.name

        # Scenario 6: Pending Sales Order Draft (ready for 企业主管 to approve in Desk)
        so_pending = frappe.get_doc({
            "doctype": "Sales Order",
            "customer": "1225测试客户-电商零售",
            "company": company,
            "transaction_date": SEED_POSTING_DATE,
            "delivery_date": SEED_DELIVERY_DATE,
            "currency": "CNY",
            "selling_price_list": "零售价",
            "items": [
                {"item_code": "1225-IMPA-610418", "qty": 12, "uom": "副", "rate": 58.00, "warehouse": ecom_wh, "delivery_date": SEED_DELIVERY_DATE},
                {"item_code": "1225-IMPA-610522", "qty": 10, "uom": "支", "rate": 36.00, "warehouse": ecom_wh, "delivery_date": SEED_DELIVERY_DATE},
            ],
        })
        so_pending.insert()
        seeded_docs["so_pending_approval"] = so_pending.name

        frappe.set_user("Administrator")
        frappe.db.commit()
        frappe.clear_cache()

        return {
            "dry_run": False,
            "removed": {
                "companies": len(plan["legacy_companies"]),
                "customers": len(plan["legacy_customers"]),
                "suppliers": len(plan["legacy_suppliers"]),
                "items": len(plan["legacy_items"]),
                "price_lists": len(plan["legacy_price_lists"]),
                "r1_roles": len(plan["legacy_r1_roles"]),
                "users": removed_users_count,
                "legacy_workflows": len(plan["legacy_workflows"]),
            },
            "enterprise_sync": {
                "roles": er_report["roles"],
                "workflows": er_report["workflows"],
                "pages": er_report["pages"],
                "users": er_report["users"],
            },
            "disabled_demo_warehouses": len(disabled_demo_warehouses),
            "fixed_client_scripts": fixed_client_scripts,
            "preserved_real_items": plan["preserved_real_items"],
            "seeded_1225": {
                "customers": created_customers,
                "suppliers": created_suppliers,
                "items": created_items,
                "docs": seeded_docs,
            },
            "final_counts": {
                "companies": frappe.db.count("Company"),
                "custom_roles": frappe.db.count("Role", {"is_custom": 1}),
                "active_system_users_excl_std": frappe.db.count(
                    "User", {"enabled": 1, "user_type": "System User", "name": ["not in", ["Administrator", "Guest"]]}
                ),
                "customers": frappe.db.count("Customer"),
                "suppliers": frappe.db.count("Supplier"),
                "active_workflows": frappe.db.count("Workflow", {"is_active": 1}),
            },
        }
    finally:
        frappe.destroy()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staff-file", type=Path, required=True, help="本机忽略的人员清单 JSON（含管理员与 7 位员工）")
    parser.add_argument("--apply", action="store_true", help="真正执行备份、清理与 12.25 建数（默认只读预演）")
    parser.add_argument("--remove-users", default="", help="额外需要删除的历史用户邮箱，逗号分隔（仅命令行传入，不入库）")
    parser.add_argument("--container", default="phase0-backend-1", help="本地 Phase 0 后端容器名")
    parser.add_argument("--skip-backup", action="store_true", help="跳过脚本内自动备份（仅在已手动完成备份时使用）")
    parser.add_argument("--in-container", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.in_container:
        manifest = json.loads(sys.stdin.read())
        remove_users = [x.strip() for x in args.remove_users.split(",") if x.strip()]
        result = _run_in_frappe(manifest, apply=args.apply, remove_users=remove_users, skip_backup=args.skip_backup)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    manifest_text = args.staff_file.read_text(encoding="utf-8")
    script_source = Path(__file__).read_text(encoding="utf-8")
    cmd = [
        "docker", "exec", "-i", args.container,
        "/home/frappe/frappe-bench/env/bin/python", "-c",
        (
            "import json, sys, tempfile; "
            "payload = json.loads(sys.stdin.read()); "
            "p = tempfile.NamedTemporaryFile('w', suffix='.py', delete=False); "
            "p.write(payload['script']); p.close(); "
            "import subprocess; "
            "proc = subprocess.run([sys.executable, p.name, '--in-container', '--staff-file', '/dev/null', "
            "*payload['args']], input=payload['manifest'], text=True); "
            "import os; os.unlink(p.name); sys.exit(proc.returncode)"
        ),
    ]
    forward_args = []
    if args.apply:
        forward_args.append("--apply")
    if args.skip_backup:
        forward_args.append("--skip-backup")
    if args.remove_users:
        forward_args.extend(["--remove-users", args.remove_users])
    wrapper_payload = json.dumps({"script": script_source, "manifest": manifest_text, "args": forward_args})
    proc = subprocess.run(cmd, input=wrapper_payload, text=True)
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())
