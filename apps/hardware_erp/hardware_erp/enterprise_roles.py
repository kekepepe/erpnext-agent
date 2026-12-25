"""CR-009 company-scoped approvals and local enterprise account provisioning."""

import re

try:
    import frappe
    from frappe import whitelist
except ModuleNotFoundError:  # Offline policy tests and manifest validation.
    frappe = None

    def whitelist(**options):
        return lambda fn: fn


CLERK = "业务员"
WAREHOUSE = "仓库负责人"
FINANCE = "财务与采购负责人"
DIRECTOR = "企业主管"
ROLE_KEYS = {
    "sales_purchase_clerk": CLERK,
    "warehouse_manager": WAREHOUSE,
    "finance_purchase_lead": FINANCE,
    "director": DIRECTOR,
}
ADMIN_ROLE_KEY = "system_admin"
STAFF_ROLE_KEYS = {**ROLE_KEYS, ADMIN_ROLE_KEY: "System Manager"}
LEADS = (FINANCE, DIRECTOR)
SYNTHETIC = ("Phase Zero Hardware Trading Demo", "R1合成发布验证公司")
PAGES = ("hardware-workbench", "hardware-inventory", "hardware-data-tools")
ORDERS = ("Purchase Order", "Sales Order")
TRADE = (*ORDERS, "Quotation")
STOCK = ("Purchase Receipt", "Delivery Note", "Stock Entry", "Stock Reconciliation")
RESERVATION = "Stock Reservation Entry"
APPROVERS = {
    "Purchase Order": (FINANCE,), "Purchase Invoice": (FINANCE,), "Payment Entry": (FINANCE,),
    "Sales Order": (DIRECTOR,), "Sales Invoice": (DIRECTOR,),
    **{dt: (WAREHOUSE, DIRECTOR) for dt in STOCK},
}
MAKERS = {dt: (CLERK, *LEADS) if dt in ORDERS else (WAREHOUSE, DIRECTOR) if dt in STOCK else LEADS
          for dt in APPROVERS}
MASTERS = (
    "Company", "Warehouse", "Item", "Item Group", "UOM", "Brand", "Customer", "Supplier", "Address",
    "Contact", "Price List", "Item Price", "Stock Ledger Entry", "Bin", "Customer Group", "Supplier Group",
    "Currency", "Payment Term", "Payment Terms Template", "Purchase Taxes and Charges Template",
    "Sales Taxes and Charges Template", "Tax Category", "Mode of Payment", "Fiscal Year",
    "Stock Entry Type", "Workflow State", "Workflow Action Master", "Territory", "Cost Center", "Account",
)
ACCOUNTING = ("Journal Entry", "GL Entry", "Payment Ledger Entry", "Bank Account", "Payment Request")
DOCTYPES = (*APPROVERS, "Quotation", RESERVATION, *MASTERS, *ACCOUNTING)
RIGHTS = "read write create submit cancel amend delete print export report share email select import".split()
VIEW = {"read", "print", "report"}
FULL = VIEW | {"write", "create", "submit", "cancel", "amend", "export"}


def permission_spec(doctype, role):
    """Explicit zeros also revoke stale grants on managed permission rows."""
    grants = set()
    if doctype not in DOCTYPES:
        raise ValueError("未管理的单据类型")
    if role in LEADS:
        grants = FULL | ({"delete"} if doctype == "Item Price" else set())
    elif role == CLERK:
        if doctype in TRADE:
            grants = VIEW | {"write", "create", "amend"}
        elif doctype in ("Purchase Receipt", "Delivery Note"):
            grants = VIEW
        elif doctype in MASTERS or doctype in (*STOCK, RESERVATION):
            grants = {"read"}
    elif role == WAREHOUSE:
        if doctype in (*STOCK, RESERVATION):
            grants = FULL
        elif doctype in TRADE:
            grants = VIEW
        elif doctype in ("Item", "Brand", "Warehouse"):
            grants = {"read", "write", "create"}
        elif doctype == "Stock Ledger Entry":
            grants = {"read", "export"}
        elif doctype in MASTERS:
            grants = {"read"}
    else:
        raise ValueError("未知企业岗位")
    return {right: int(right in grants) for right in RIGHTS}


def _company(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 140 or not value.isprintable():
        raise ValueError("请指定有效的业务公司")
    value = value.strip()
    if value.casefold() in {c.casefold() for c in SYNTHETIC}:
        raise ValueError("禁止配置合成验证公司")
    return value


def validate_staff_manifest(manifest):
    """Normalize an in-memory manifest. Never include staff values in errors."""
    if not isinstance(manifest, dict) or not isinstance(manifest.get("users"), list):
        raise ValueError("人员配置必须包含 users 数组")
    company = _company(manifest.get("company"))
    domain = manifest.get("email_domain", "")
    if not isinstance(domain, str):
        raise ValueError("邮箱域名格式错误")
    domain = domain.strip().lower()
    users, names, emails = [], set(), set()
    for row in manifest["users"]:
        if not isinstance(row, dict) or not all(isinstance(row.get(k), str) and row[k].strip()
                                                for k in ("full_name", "username", "password", "role_key")):
            raise ValueError("人员必填字段缺失")
        name = row["username"].strip().lower()
        email = row.get("email") or f"{name}@{domain}"
        if (row["role_key"] not in STAFF_ROLE_KEYS or name in ("administrator", "guest")
                or not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,139}", name)
                or not isinstance(email, str) or len(email) > 140
                or not re.fullmatch(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+", email)):
            raise ValueError("人员岗位、用户名或邮箱格式错误")
        email = email.lower()
        if name in names or email in emails:
            raise ValueError("人员用户名或邮箱重复")
        names.add(name)
        emails.add(email)
        users.append(dict(username=name, email=email, full_name=row["full_name"].strip(),
                          password=row["password"], role_key=row["role_key"]))
    return dict(company=company, email_domain=domain, users=users)


def enterprise_transitions(doctype, company):
    condition = f"doc.company == {_company(company)!r}"
    return [dict(state=start, action=action, next_state=end, allowed=role,
                 condition=condition, allow_self_approval=1)
            for role in APPROVERS[doctype]
            for start, action, end in (("Pending", "批准", "Approved"), ("Approved", "撤销", "Rejected"))]


def _matches(doc, fields):
    return all(doc.get(key) == value for key, value in fields.items())


def validate_enterprise_approval(doc, method=None):
    from .approval import context, deny
    from .rules import fingerprint

    ctx = context(doc)
    if ctx is None:  # Only a server-issued inventory adjustment token can bypass this workflow.
        return
    old, workflow, previous, current = ctx
    admin = frappe.session.user == "Administrator"
    roles = set(frappe.get_roles())
    if not admin and not roles.intersection(MAKERS[doc.doctype]):
        deny("当前岗位无权制单或修改此类单据")
    if not admin and FINANCE in roles and DIRECTOR not in roles and (
        doc.doctype in STOCK or (doc.doctype in ("Purchase Invoice", "Sales Invoice") and doc.get("update_stock"))
    ):
        deny("财务与采购负责人不能通过库存单据或发票更新库存")
    if method not in ("before_submit", "before_cancel") and previous == current == "Pending":
        return
    if not old or admin:
        deny("请使用对应企业审批岗位操作")
    # before_validate sees the submitted payload before native controller recalculations.
    # cancel has no before_validate, so compare the original voucher again there.
    if method != "before_submit" and (
        fingerprint(old.as_dict(), workflow.workflow_state_field)
        != fingerprint(doc.as_dict(), workflow.workflow_state_field)
    ):
        deny("审批或撤销期间不得同时修改业务内容")
    expected = (previous, current, int(old.docstatus), int(doc.docstatus))
    if expected not in (("Pending", "Approved", 0, 1), ("Approved", "Rejected", 1, 2)):
        deny("企业审批仅允许批准待审单据或撤销已批准单据")
    if method in ("before_submit", "before_cancel") and (method == "before_submit") != (current == "Approved"):
        deny("审批动作与状态不一致")
    for spec in enterprise_transitions(doc.doctype, doc.company):
        if spec["state"] == previous and spec["allowed"] in roles and any(
            _matches(row, spec) for row in workflow.transitions
        ):
            return
    deny("当前岗位或公司审批配置不允许批准或撤销此单据")


def _sync_workflow(workflow, company, apply):
    # Frappe v16 apply_workflow/get_transitions check transition.allowed and condition.
    # validate_workflow checks the destination, not Approved.allow_edit, on cancellation.
    # Leave every state (including the R1 manager role) and other companies' rows intact.
    states = {row.state: str(row.doc_status) for row in workflow.states}
    if (workflow.states[0].state != "Pending" or
            any(states.get(k) != v for k, v in (("Pending", "0"), ("Approved", "1"), ("Rejected", "2")))):
        raise ValueError("审批状态配置不兼容")
    wanted = enterprise_transitions(workflow.document_type, company)
    managed = [row for row in workflow.transitions
               if row.condition == wanted[0]["condition"] and row.allowed in ROLE_KEYS.values()]
    if len(managed) == len(wanted) and all(any(_matches(r, spec) for r in managed) for spec in wanted):
        return False
    if apply:
        for row in managed:
            workflow.remove(row)
        for spec in wanted:
            workflow.append("transitions", spec)
        workflow.save()
    return True


def _sync_permissions(dt, apply):
    from frappe.permissions import setup_custom_perms

    existing = frappe.get_all("Custom DocPerm", filters={"parent": dt, "role": ["in", list(ROLE_KEYS.values())]},
                              fields=["name", "role", "permlevel", "if_owner", *RIGHTS])
    if any(row.permlevel or row.if_owner for row in existing) or len({r.role for r in existing}) != len(existing):
        raise ValueError("企业岗位存在额外权限层级或重复规则，请先核对")
    submittable = frappe.get_meta(dt).is_submittable
    changed = 0
    for role in ROLE_KEYS.values():
        spec = permission_spec(dt, role)
        if not submittable:  # Frappe rejects submit/cancel/amend on non-submittable masters.
            spec.update(submit=0, cancel=0, amend=0)
        row = next((r for r in existing if r.role == role), None)
        if not spec["read"]:
            if row:
                raise ValueError("企业岗位存在未授权的额外单据权限，请先核对")
            continue
        if row and _matches(row, spec):
            continue
        changed += 1
        if apply:
            if row:
                doc = frappe.get_doc("Custom DocPerm", row.name)
            else:
                # Copy native permissions before adding the first custom rule.
                setup_custom_perms(dt)
                doc = frappe.get_doc(dict(doctype="Custom DocPerm", parent=dt, parenttype="DocType",
                                          parentfield="permissions", role=role, permlevel=0, if_owner=0))
            doc.update(spec)
            doc.save(ignore_permissions=True)
    return changed


def _sync_page(page, apply):
    if not frappe.db.exists("Page", page):
        raise ValueError("缺少企业工作台页面")
    name = frappe.db.exists("Custom Role", {"page": page})
    doc = frappe.get_doc("Custom Role", name) if name else frappe.get_doc(dict(doctype="Custom Role", page=page))
    missing = [role for role in ROLE_KEYS.values() if role not in {r.role for r in doc.roles}]
    if missing and apply:
        for role in missing:
            doc.append("roles", {"role": role})
        doc.save()
    return bool(missing)


def _sync_user(row, company, apply):
    email, username = row["email"], row["username"]
    is_system_admin = row["role_key"] == ADMIN_ROLE_KEY
    role = STAFF_ROLE_KEYS[row["role_key"]]
    roles = [DIRECTOR, FINANCE, "System Manager"] if is_system_admin else ([role, "System Manager"] if role in LEADS else [role])
    existing = frappe.db.exists("User", email)
    collision = frappe.db.exists("User", {"username": username})
    if collision and collision != email:
        raise ValueError("用户名已被其他账号占用")
    user = frappe.get_doc("User", email) if existing else frappe.get_doc(dict(doctype="User", email=email))
    current = {r.role for r in user.roles}
    managed_roles = {*ROLE_KEYS.values(), "System Manager"}
    if existing and (
        user.name != email
        or current.difference(managed_roles)
        or user.role_profiles
        or (not is_system_admin and not current.intersection(ROLE_KEYS.values()))
        or (is_system_admin and not current.intersection({"System Manager"}))
    ):
        raise ValueError("拒绝接管非企业岗位账号或具有其他授权的账号")
    bindings = frappe.get_all("User Permission", filters={"user": email, "allow": "Company"},
                              fields=["name", "for_value", "apply_to_all_doctypes"])
    if any(b.for_value != company for b in bindings):
        raise ValueError("已有其他公司授权，请先核对")
    fields = dict(email=email, username=username, first_name=row["full_name"], language="zh",
                  enabled=1, user_type="System User", send_welcome_email=0)
    changed = not existing or not _matches(user, fields) or set(roles) != current
    restricted = not is_system_admin and role not in LEADS
    bound = any(b.apply_to_all_doctypes for b in bindings)
    needs_sync = (changed or (not bound if restricted else bool(bindings))
                  or frappe.defaults.get_user_default("Company", user=email) != company)
    if apply and needs_sync:
        from frappe.utils.password import update_password

        if changed:
            user.update(fields)
            user.set("roles", [{"role": r} for r in roles])
            user.flags.no_welcome_mail = True
            user.save()
            if user.username != username or {r.role for r in user.roles} != set(roles):
                raise ValueError("企业账号岗位或用户名回读不一致")
        if restricted and not bound:
            frappe.get_doc(dict(doctype="User Permission", user=email, allow="Company", for_value=company,
                                apply_to_all_doctypes=1)).insert()
        elif not restricted:
            for binding in bindings:
                frappe.delete_doc("User Permission", binding.name)
        # v16 get_user_default("Company") consults the scrubbed key for scalar defaults.
        frappe.defaults.set_user_default("company", company, user=email)
        frappe.defaults.set_user_default("Company", company, user=email)
        if not existing:
            update_password(email, row["password"])
        frappe.clear_cache(user=email)
    return needs_sync


def configure_enterprise_access(company, staff_manifest=None, apply=False):
    """Audit by default. The POST transaction is committed or rolled back by Frappe."""
    frappe.only_for("System Manager")
    company = _company(company)
    if type(apply) is not bool or frappe.db.exists("Company", company) != company:
        raise ValueError("业务公司不存在或配置参数无效")
    manifest = validate_staff_manifest(staff_manifest) if staff_manifest is not None else None
    if manifest and manifest["company"] != company:
        raise ValueError("清单与目标公司不一致")
    users = manifest["users"] if manifest else []
    settings = frappe.get_single("System Settings")
    changes = dict(username_login=int(not settings.allow_login_using_user_name), roles=0, permissions=0,
                   pages=0, workflows=0, users=0)
    if changes["username_login"] and apply:
        settings.allow_login_using_user_name = 1
        settings.save()
    for role in ROLE_KEYS.values():
        spec = dict(role_name=role, desk_access=1, is_custom=1, disabled=0)
        current = frappe.get_doc("Role", role) if frappe.db.exists("Role", role) else None
        if not current or not _matches(current, spec):
            changes["roles"] += 1
            if apply:
                doc = current or frappe.new_doc("Role")
                doc.update(spec)
                doc.save()
    for dt in DOCTYPES:
        changes["permissions"] += _sync_permissions(dt, apply)
    for page in PAGES:
        changes["pages"] += _sync_page(page, apply)
    for dt in APPROVERS:
        names = frappe.get_all("Workflow", filters={"document_type": dt, "is_active": 1}, pluck="name")
        if len(names) != 1:
            raise ValueError("缺少唯一活跃审批流")
        changes["workflows"] += _sync_workflow(frappe.get_doc("Workflow", names[0]), company, apply)
    for row in users:
        changes["users"] += _sync_user(row, company, apply)
    if apply and any(changes.values()):
        frappe.clear_cache()
    return dict(applied=apply, roles=len(ROLE_KEYS), workflows=len(APPROVERS), pages=len(PAGES),
                users=len(users), changes=changes)


@whitelist(methods=["POST"])
def apply_enterprise_configuration(config):
    frappe.only_for("System Manager")
    data = frappe.parse_json(config)
    if not isinstance(data, dict) or set(data) - {"company", "staff_manifest", "apply"}:
        raise ValueError("配置参数无效")
    return configure_enterprise_access(data.get("company"), data.get("staff_manifest"), data.get("apply", False))
