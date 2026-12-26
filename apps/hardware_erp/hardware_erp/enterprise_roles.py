"""CR-009 company-scoped approvals and local enterprise account provisioning."""

from contextvars import ContextVar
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
RETURNED_STATE = "Returned"
RETURN_ACTION = "退回"
RESUBMIT_ACTION = "重新提交审批"
RETURN_REASON_FIELD = "custom_return_reason"
_RETURN_TOKEN = object()
_RETURN_CONTEXT = ContextVar("_RETURN_CONTEXT", default=None)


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
    rows = [dict(state=start, action=action, next_state=end, allowed=role,
                 condition=condition, allow_self_approval=1)
            for role in APPROVERS[doctype]
            for start, action, end in (
                ("Pending", "批准", "Approved"),
                ("Pending", RETURN_ACTION, RETURNED_STATE),
                ("Approved", "撤销", "Rejected"),
            )]
    rows.extend(dict(state=RETURNED_STATE, action=RESUBMIT_ACTION, next_state="Pending",
                     allowed=role, condition=condition, allow_self_approval=1)
                for role in MAKERS[doctype])
    return rows


def _matches(doc, fields):
    return all(doc.get(key) == value for key, value in fields.items())


def _business_fingerprint(doc, state_field):
    from .rules import fingerprint

    payload = dict(doc.as_dict())
    payload.pop(RETURN_REASON_FIELD, None)
    return fingerprint(payload, state_field)


def _active_return_context(doc):
    ctx = _RETURN_CONTEXT.get()
    if not isinstance(ctx, dict) or ctx.get("token") is not _RETURN_TOKEN:
        return None
    docname = doc.get("name")
    if (
        not docname
        or ctx.get("doctype") != doc.doctype
        or ctx.get("docname") != docname
        or ctx.get("user") != getattr(frappe.session, "user", None)
    ):
        return None
    reason = ctx.get("reason")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 500:
        return None
    return ctx


def validate_enterprise_approval(doc, method=None):
    from .approval import context, deny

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
    old_reason = (old.get(RETURN_REASON_FIELD) or "") if old is not None else ""
    new_reason = doc.get(RETURN_REASON_FIELD) or ""
    is_return_transition = (
        old is not None
        and (previous, current, int(old.docstatus), int(doc.docstatus)) == ("Pending", RETURNED_STATE, 0, 0)
        and method not in ("before_submit", "before_cancel")
    )
    if not is_return_transition:
        if old is None:
            if str(new_reason).strip():
                deny("退回原因仅可由审批退回操作自动记录，禁止手动修改")
        elif str(old_reason) != str(new_reason):
            deny("退回原因仅可由审批退回操作自动记录，禁止手动修改")
    else:
        ret_ctx = _active_return_context(doc)
        if ret_ctx is None:
            deny("退回审批必须填写本次退回原因，请通过退回对话框提交")
        expected_reason = ret_ctx["reason"]
        if str(new_reason) != expected_reason:
            if str(new_reason) == str(old_reason):
                if callable(getattr(doc, "set", None)):
                    doc.set(RETURN_REASON_FIELD, expected_reason)
                else:
                    doc[RETURN_REASON_FIELD] = expected_reason
            else:
                deny("退回原因仅可由审批退回操作自动记录，禁止手动修改")
    if method not in ("before_submit", "before_cancel") and previous == current and current in ("Pending", RETURNED_STATE):
        return
    if not old or admin:
        deny("请使用对应企业审批岗位操作")
    expected = (previous, current, int(old.docstatus), int(doc.docstatus))
    valid_transitions = (
        ("Pending", "Approved", 0, 1),
        ("Pending", RETURNED_STATE, 0, 0),
        (RETURNED_STATE, "Pending", 0, 0),
        ("Approved", "Rejected", 1, 2),
    )
    if expected not in valid_transitions:
        deny("企业审批仅允许批准/退回待审单据、重新提交已退回单据或撤销已批准单据")
    if method == "before_submit" and expected != ("Pending", "Approved", 0, 1):
        deny("审批动作与状态不一致")
    if method == "before_cancel" and expected != ("Approved", "Rejected", 1, 2):
        deny("审批动作与状态不一致")
    # before_validate sees the submitted payload before native controller recalculations.
    # cancel has no before_validate, so compare the original voucher again there.
    # Approver actions (approve / return / cancel) must not mutate business inputs.
    if expected != (RETURNED_STATE, "Pending", 0, 0) and method != "before_submit" and (
        _business_fingerprint(old, workflow.workflow_state_field)
        != _business_fingerprint(doc, workflow.workflow_state_field)
    ):
        deny("审批、退回或撤销期间不得同时修改业务内容")
    for spec in enterprise_transitions(doc.doctype, doc.company):
        if (spec["state"] == previous and spec["next_state"] == current
                and spec["allowed"] in roles
                and any(_matches(row, spec) for row in workflow.transitions)):
            return
    deny("当前岗位或公司审批配置不允许执行此审批动作")


def _ensure_workflow_masters(apply):
    if frappe is None:
        return False
    changed = False
    if not frappe.db.exists("Workflow State", RETURNED_STATE):
        changed = True
        if apply:
            frappe.get_doc(dict(
                doctype="Workflow State",
                workflow_state_name=RETURNED_STATE,
                style="Warning",
            )).insert(ignore_permissions=True)
    elif frappe.db.get_value("Workflow State", RETURNED_STATE, "style") != "Warning":
        changed = True
        if apply:
            master = frappe.get_doc("Workflow State", RETURNED_STATE)
            master.style = "Warning"
            master.save(ignore_permissions=True)
    for action_name in (RETURN_ACTION, RESUBMIT_ACTION):
        if not frappe.db.exists("Workflow Action Master", action_name):
            changed = True
            if apply:
                frappe.get_doc(dict(
                    doctype="Workflow Action Master",
                    workflow_action_name=action_name,
                )).insert(ignore_permissions=True)
    return changed


def _sync_workflow(workflow, company, apply):
    # Frappe v16 apply_workflow/get_transitions check transition.allowed and condition.
    # validate_workflow checks the destination, not Approved.allow_edit, on cancellation.
    # Leave existing states (including R1 roles) and other companies' rows intact.
    states = {row.state: str(row.doc_status) for row in workflow.states}
    if (not workflow.states or workflow.states[0].state != "Pending" or
            any(states.get(k) != v for k, v in (("Pending", "0"), ("Approved", "1"), ("Rejected", "2")))):
        raise ValueError("审批状态配置不兼容")
    returned_rows = [row for row in workflow.states if row.state == RETURNED_STATE]
    if len(returned_rows) > 1 or (returned_rows and str(returned_rows[0].doc_status) != "0"):
        raise ValueError("审批状态配置不兼容")
    returned_row = returned_rows[0] if returned_rows else None
    state_needed = returned_row is None or not (
        str(returned_row.doc_status) == "0"
        and returned_row.get("allow_edit") == "All"
    )
    wanted = enterprise_transitions(workflow.document_type, company)
    managed = [row for row in workflow.transitions
               if row.condition == wanted[0]["condition"] and row.allowed in ROLE_KEYS.values()]
    transitions_needed = not (
        len(managed) == len(wanted) and all(any(_matches(r, spec) for r in managed) for spec in wanted)
    )
    masters_needed = _ensure_workflow_masters(apply=False)
    if not (state_needed or transitions_needed or masters_needed):
        return False
    if apply:
        _ensure_workflow_masters(apply=True)
        if state_needed:
            if returned_row is None:
                workflow.append("states", dict(state=RETURNED_STATE, doc_status="0", allow_edit="All"))
            else:
                returned_row.doc_status = "0"
                returned_row.allow_edit = "All"
        if transitions_needed:
            for row in managed:
                workflow.remove(row)
            for spec in wanted:
                workflow.append("transitions", spec)
        if state_needed or transitions_needed:
            workflow.save()
    return True


def record_return_reason(*args, **kwargs):
    """Deprecated non-atomic endpoint closed to prevent comment/reason bypass."""
    frappe.throw("该接口已停用，请通过原子审批退回接口 return_document_for_revision 提交退回原因与流转。", frappe.ValidationError)


def _reject_return_version(message, status):
    frappe.local.response["http_status_code"] = status
    try:
        frappe.throw(message, frappe.ValidationError)
    except frappe.ValidationError as exc:
        exc.http_status_code = status
        raise


@whitelist(methods=["POST"])
def return_document_for_revision(doctype, docname, reason, expected_modified=None):
    from frappe.model.workflow import apply_workflow, get_workflow, is_transition_condition_satisfied

    user = getattr(frappe.session, "user", None)
    if not user or user == "Guest":
        frappe.throw("请先登录后再执行退回操作。", frappe.PermissionError)
    if user == "Administrator":
        frappe.throw("管理员不得承担日常业务审批，请使用对应企业审批岗位操作。", frappe.PermissionError)
    if frappe.db.get_value("User", user, "user_type") != "System User":
        frappe.throw("仅系统用户可执行审批退回操作。", frappe.PermissionError)
    if not isinstance(doctype, str) or doctype not in APPROVERS:
        frappe.throw("该单据类型不支持企业审批退回。", frappe.ValidationError)
    if not isinstance(docname, str) or not docname.strip():
        frappe.throw("请指定有效单据编号。", frappe.ValidationError)
    docname = docname.strip()
    clean_reason = reason.strip() if isinstance(reason, str) else ""
    if not clean_reason or len(clean_reason) > 500:
        frappe.throw("退回原因不能为空，且长度不得超过 500 字。", frappe.ValidationError)

    if not isinstance(expected_modified, str) or not expected_modified.strip():
        _reject_return_version("请提供打开退回对话框时的单据版本。", 422)
    doc = frappe.get_doc(doctype, docname, for_update=True)
    if not doc.has_permission("read") or not doc.has_permission("write"):
        frappe.throw("当前账号缺少此单据的读取或写入权限，无法执行退回。", frappe.PermissionError)
    company = doc.get("company")
    if not isinstance(company, str) or not company.strip() or company.strip().casefold() in {c.casefold() for c in SYNTHETIC}:
        frappe.throw("合成验证公司单据不支持此企业退回接口。", frappe.ValidationError)

    workflow_name = doc.meta.get_workflow() if getattr(doc, "meta", None) else None
    if not workflow_name:
        frappe.throw("审批配置缺失，无法执行审批退回。", frappe.ValidationError)
    workflow = get_workflow(doctype)
    state_field = workflow.workflow_state_field

    if int(doc.get("docstatus") or 0) != 0 or doc.get(state_field) != "Pending":
        frappe.throw("仅待审批草稿允许执行审批退回。", frappe.ValidationError)
    if str(doc.get("modified") or "") != expected_modified.strip():
        _reject_return_version("单据已被他人更新，请刷新后重试。", 409)

    roles = set(frappe.get_roles(user))
    expected_specs = [
        spec for spec in enterprise_transitions(doctype, company)
        if spec["state"] == "Pending"
        and spec["action"] == RETURN_ACTION
        and spec["next_state"] == RETURNED_STATE
        and spec["allowed"] in roles
    ]
    matched_transitions = [
        row for row in (workflow.transitions or [])
        if any(_matches(row, spec) for spec in expected_specs)
        and is_transition_condition_satisfied(row, doc)
    ]
    if not matched_transitions:
        frappe.throw("当前岗位或本公司审批流未配置匹配的退回流转，无权执行退回。", frappe.PermissionError)

    ctx_token = _RETURN_CONTEXT.set(dict(
        token=_RETURN_TOKEN,
        doctype=doctype,
        docname=doc.name,
        user=user,
        reason=clean_reason,
    ))
    try:
        if callable(getattr(doc, "set", None)):
            doc.set(RETURN_REASON_FIELD, clean_reason)
        else:
            doc[RETURN_REASON_FIELD] = clean_reason
        updated = apply_workflow(doc, RETURN_ACTION)
        if updated is not None:
            doc = updated
        doc.add_comment("Comment", f"审批退回原因：{clean_reason}")
    finally:
        _RETURN_CONTEXT.reset(ctx_token)

    return dict(
        doctype=doctype,
        docname=doc.name,
        workflow_state=doc.get(state_field) or RETURNED_STATE,
        reason=clean_reason,
        modified=str(doc.get("modified") or ""),
    )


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
    missing_return_fields = sum(
        not frappe.db.exists("Custom Field", f"{dt}-{RETURN_REASON_FIELD}") for dt in APPROVERS
    )
    changes["custom_fields"] = missing_return_fields
    if apply and missing_return_fields:
        from . import trade_fields

        trade_fields.install()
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
