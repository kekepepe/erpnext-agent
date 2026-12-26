#!/usr/bin/env python3
"""CR-011 清理后企业站端到端实站验收脚本（脱敏输出，零敏感凭据落盘）。"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from phase0_api import ERPNextAPI, validate_disposable_url

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "apps/hardware_erp") not in sys.path:
    sys.path.insert(0, str(ROOT / "apps/hardware_erp"))

from hardware_erp.enterprise_roles import APPROVERS, enterprise_transitions

EXPECTED_CUSTOM_ROLES = {"企业主管", "财务与采购负责人", "仓库负责人", "业务员"}
EXPECTED_1225_CUSTOMERS = {"1225测试客户-远洋船务", "1225测试客户-海港机电", "1225测试客户-电商零售"}
EXPECTED_1225_SUPPLIERS = {"1225测试供应商-华东五金工具", "1225测试供应商-船用机电耗材"}
EXPECTED_1225_ITEMS = {
    "1225-IMPA-610101",
    "1225-IMPA-610205",
    "1225-IMPA-610312",
    "1225-IMPA-610418",
    "1225-IMPA-610522",
    "1225-IMPA-610606",
}


def validate_returned_master(master: dict) -> None:
    assert master.get("name") == "Returned" and master.get("style") == "Warning", (
        "Workflow State 的 Returned 主档样式必须为 Warning"
    )


def validate_workflow_doc(wf_doc: dict, company: str) -> None:
    wf_name = wf_doc.get("name") or "<unnamed>"
    dt = wf_doc.get("document_type")
    assert dt in APPROVERS, f"{wf_name} 单据类型不在受管审批流范围: {dt}"

    states_by_name = {}
    for row in wf_doc.get("states") or []:
        name = row.get("state")
        assert name not in states_by_name, f"{wf_name} 存在重复状态: {name}"
        states_by_name[name] = row

    for st, expected_ds in (("Pending", "0"), ("Returned", "0"), ("Approved", "1"), ("Rejected", "2")):
        assert st in states_by_name and str(states_by_name[st].get("doc_status")) == expected_ds, (
            f"{wf_name} 状态 {st} 缺失或 doc_status 不符: {states_by_name.get(st)}"
        )

    returned_state = states_by_name["Returned"]
    assert returned_state.get("allow_edit") == "All", (
        f"{wf_name} 的 Returned 状态 allow_edit 必须为 All，实际: {returned_state.get('allow_edit')!r}"
    )

    expected_condition = f"doc.company == {company!r}"
    transitions = wf_doc.get("transitions") or []
    for spec in enterprise_transitions(dt, company):
        assert spec["condition"] == expected_condition
        matched = [
            t for t in transitions
            if t.get("state") == spec["state"]
            and t.get("action") == spec["action"]
            and t.get("next_state") == spec["next_state"]
            and t.get("allowed") == spec["allowed"]
            and t.get("condition") == expected_condition
            and int(t.get("allow_self_approval") or 0) == int(spec["allow_self_approval"])
        ]
        assert matched, f"{wf_name} 缺少符合公司与岗位约束的审批流转: {spec}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staff-file", type=Path, required=True, help="本机忽略的人员清单 JSON")
    parser.add_argument("--base-url", default=os.environ.get("PHASE0_BASE_URL", "http://localhost:8080"))
    args = parser.parse_args()

    base_url = validate_disposable_url(args.base_url)
    manifest = json.loads(args.staff_file.read_text(encoding="utf-8"))
    company = manifest["company"]
    users = manifest["users"]

    admin_rows = [u for u in users if u["role_key"] == "system_admin"]
    assert admin_rows, "清单中缺少 system_admin 账号"
    admin_row = admin_rows[0]

    # 1. Verify local admin login & clean master-data inventory
    admin_api = ERPNextAPI(base_url)
    admin_api.login(admin_row["username"], admin_row["password"])

    companies = admin_api.call("frappe.client.get_list", {"doctype": "Company", "fields": ["name"], "limit_page_length": 20})
    assert [c["name"] for c in companies] == [company], f"应仅剩 1 家业务公司，实际数量: {len(companies)}"

    custom_roles = admin_api.call(
        "frappe.client.get_list",
        {"doctype": "Role", "filters": {"is_custom": 1}, "fields": ["name"], "limit_page_length": 50},
    )
    assert {r["name"] for r in custom_roles} == EXPECTED_CUSTOM_ROLES, f"自定义角色不匹配: {custom_roles}"

    all_r1_roles = admin_api.call(
        "frappe.client.get_list",
        {"doctype": "Role", "filters": [["name", "like", "R1%"]], "fields": ["name"], "limit_page_length": 50},
    )
    assert all_r1_roles == [], f"仍有残留 R1 角色: {all_r1_roles}"

    visible_users = admin_api.call(
        "frappe.client.get_list",
        {
            "doctype": "User",
            "filters": {"enabled": 1, "user_type": "System User"},
            "fields": ["name", "username"],
            "limit_page_length": 50,
        },
    )
    expected_usernames = {u["username"].strip().lower() for u in users}
    actual_usernames = {str(u.get("username") or "").strip().lower() for u in visible_users}
    assert actual_usernames == expected_usernames, f"可见系统用户数量不符: expected={len(expected_usernames)}, actual={len(actual_usernames)}"

    customers = admin_api.call("frappe.client.get_list", {"doctype": "Customer", "fields": ["name"], "limit_page_length": 50})
    assert {c["name"] for c in customers} == EXPECTED_1225_CUSTOMERS, f"客户清单不符: {customers}"

    suppliers = admin_api.call("frappe.client.get_list", {"doctype": "Supplier", "fields": ["name"], "limit_page_length": 50})
    assert {s["name"] for s in suppliers} == EXPECTED_1225_SUPPLIERS, f"供应商清单不符: {suppliers}"

    workflows = admin_api.call(
        "frappe.client.get_list",
        {"doctype": "Workflow", "filters": {"is_active": 1}, "fields": ["name", "document_type"], "limit_page_length": 50},
    )
    assert len(workflows) == len(APPROVERS), f"活跃审批流应为 {len(APPROVERS)} 条，实际: {len(workflows)}"
    assert {w["document_type"] for w in workflows} == set(APPROVERS), f"活跃审批流覆盖单据类型不符: {workflows}"
    assert all(not w["name"].startswith(("P0 ", "R1 ")) for w in workflows), f"仍含旧 P0/R1 审批流: {workflows}"
    validate_returned_master(admin_api.call("frappe.client.get", {"doctype": "Workflow State", "name": "Returned"}))
    for wf_meta in workflows:
        wf_doc = admin_api.call("frappe.client.get", {"doctype": "Workflow", "name": wf_meta["name"]})
        validate_workflow_doc(wf_doc, company)

    # 2. Verify 12.25 inventory ledger, stock lock, unbilled out/in, and available math
    grid = admin_api.call(
        "hardware_erp.inventory_control.get_inventory_grid",
        {"filters": json.dumps({"company": company, "keyword": "1225-IMPA-", "include_zero": 0, "page_size": 50})},
    )
    rows = grid.get("rows", [])
    assert len(rows) == 12, f"6 个商品 × 2 个仓库应返回 12 行库存，实际: {len(rows)}"
    assert {r["item_code"] for r in rows} == EXPECTED_1225_ITEMS
    assert grid["capabilities"]["stock_edit_role_mode"] == "director_direct"
    assert grid["capabilities"]["can_manage_inventory_ledger"] is True

    by_key = {(r["item_code"], r["warehouse_name"]): r for r in rows}
    r_locked = by_key[("1225-IMPA-610101", "主仓库")]
    assert float(r_locked["qty"]) == 60.0
    assert float(r_locked["reserved_stock_qty"]) == 15.0
    assert float(r_locked["free_available_qty"]) == 45.0
    assert float(r_locked["tax_inclusive_rate"]) == 113.0
    assert float(r_locked["amount"]) == 6780.0
    assert r_locked["impa_code"] == "610101"

    r_out = by_key[("1225-IMPA-610312", "主仓库")]
    assert float(r_out["unsettled_out_qty"]) == 8.0
    assert float(r_out["pending_so_qty"]) == 0.0
    assert float(r_out["free_available_qty"]) == 27.0

    r_in_main = by_key[("1225-IMPA-610418", "主仓库")]
    assert float(r_in_main["unsettled_in_qty"]) == 20.0  # draft PR only
    assert float(r_in_main["pending_po_qty"]) == 10.0  # remaining PO in transit

    r_in_ecom = by_key[("1225-IMPA-610522", "电商仓库")]
    assert float(r_in_ecom["unsettled_in_qty"]) == 0.0
    assert float(r_in_ecom["pending_po_qty"]) == 25.0

    # Verify drill-down sum consistency for V22-REQ-04
    details_in = admin_api.call(
        "hardware_erp.inventory_control.get_stock_lock_details",
        {"item_code": "1225-IMPA-610418", "warehouse": r_in_main["warehouse"], "company": company},
    )
    assert sum(float(d["qty"]) for d in details_in.get("unsettled_in_docs", [])) == float(details_in["summary"]["unsettled_in_qty"])
    assert sum(float(d["qty"]) for d in details_in.get("pending_po_docs", [])) == float(details_in["summary"]["pending_po_qty"])

    # Verify pending approval orders exist
    pending_pos = admin_api.call(
        "frappe.client.get_list",
        {"doctype": "Purchase Order", "filters": {"company": company, "docstatus": 0, "workflow_state": "Pending"}, "fields": ["name"]},
    )
    pending_sos = admin_api.call(
        "frappe.client.get_list",
        {"doctype": "Sales Order", "filters": {"company": company, "docstatus": 0, "workflow_state": "Pending"}, "fields": ["name"]},
    )
    assert len(pending_pos) >= 1, "缺少待审批采购订单草稿"
    assert len(pending_sos) >= 1, "缺少待审批销售订单草稿"

    # 3. Verify EVERY account in manifest (admin + all 7 staff) logs in via username + password & enforces CR-010 modes
    expected_mode = {
        "system_admin": "director_direct",
        "director": "director_direct",
        "warehouse_manager": "warehouse_manager",
        "finance_purchase_lead": "readonly",
        "sales_purchase_clerk": "readonly",
    }
    verified_roles = {}
    for row in users:
        api = ERPNextAPI(base_url)
        api.login(row["username"], row["password"])
        ctx = api.call("erpnext_zh.workbench.get_context", {})
        inv = api.call(
            "hardware_erp.inventory_control.get_inventory_grid",
            {"filters": json.dumps({"company": company, "keyword": "1225-IMPA-610101"})},
        )
        mode = inv["capabilities"]["stock_edit_role_mode"]
        rk = row["role_key"]
        assert mode == expected_mode[rk], f"role_key={rk} expected mode {expected_mode[rk]}, got {mode}"
        assert inv["capabilities"]["can_manage_inventory_ledger"] is (mode != "readonly")
        if mode == "readonly":
            try:
                api.call("hardware_erp.inventory_control.create_warehouse", {"warehouse_name": "越权探测仓", "company": company})
                raise AssertionError(f"role_key={rk} 不应允许建仓")
            except RuntimeError as exc:
                assert "403" in str(exc) or "PermissionError" in str(exc) or "无权" in str(exc)
        # Verify role catalog filter on settings group for admins/leads
        settings_group = next((g for g in ctx["groups"] if g["id"] == "settings"), None)
        if rk in ("system_admin", "director", "finance_purchase_lead"):
            assert settings_group is not None
            role_item = next(i for i in settings_group["items"] if i["id"] == "role")
            assert role_item.get("filters") == {"is_custom": 1}
        else:
            assert settings_group is None
        verified_roles[rk] = verified_roles.get(rk, 0) + 1

    print(json.dumps({
        "ok": True,
        "companies": 1,
        "custom_roles": len(EXPECTED_CUSTOM_ROLES),
        "r1_roles_remaining": 0,
        "verified_login_accounts": len(users),
        "verified_by_role_key": verified_roles,
        "customers_1225": len(EXPECTED_1225_CUSTOMERS),
        "suppliers_1225": len(EXPECTED_1225_SUPPLIERS),
        "items_1225": len(EXPECTED_1225_ITEMS),
        "active_workflows": len(workflows),
        "locked_qty_610101": r_locked["reserved_stock_qty"],
        "unsettled_out_610312": r_out["unsettled_out_qty"],
        "unsettled_in_610418": r_in_main["unsettled_in_qty"],
        "pending_pos": len(pending_pos),
        "pending_sos": len(pending_sos),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
