"""Intersect ERP grants, role policies, resource boundaries and task restrictions."""

from ..auth import ROLE_NAMES, ROLE_PRIORITY, public_actor_dict
from ..erp.port import ErpAdapterError
from .registry import (DOC_ROLES, L4_NATIVE_ONLY_ACTIONS, PURCHASE, SALES,
                       TOOL_CATALOG, TOOL_REGISTRY)


def _defaults(role):
    overrides = {}
    if role in {"业务员", "R1销售经办", "R1采购经办", "R1库存经办"}:
        overrides["run_analysis_sandbox"] = {
            "enabled": False, "requireConfirm": False,
            "dataScopeNote": "经办岗位默认关闭，可由管理员按需开启",
        }
    return {
        "zhLabel": "系统管理员" if role == "System Manager" else role.removeprefix("R1"), "canonicalRole": role, "roleCode": dict(ROLE_PRIORITY)[role],
        "canExport": True, "allowSanitizedLlm": True, "allowedWarehouses": [],
        "blockedFields": [], "toolOverrides": overrides,
    }


def _policy(policies, role):
    # Existing 34-tool policies may predate the sandbox opt-in.
    base = _defaults(role)
    saved = policies.get(role, base)
    return {**saved, "toolOverrides": {**base["toolOverrides"], **saved["toolOverrides"]}}


def require_admin(actor):
    if not actor["isAdmin"]:
        raise ErpAdapterError(403, "ADMIN_REQUIRED", "仅管理员可查看或调整岗位策略。")


def policy_overview(actor, store):
    require_admin(actor)
    version, policies, logs = store.permission_snapshot(history=True)
    return {"policyVersion": version, "roles": [_policy(policies, r) for r in ROLE_NAMES.values()],
            "catalog": TOOL_CATALOG, "l4NativeOnly": L4_NATIVE_ONLY_ACTIONS, "changeLogs": logs}


def change_policy(actor, store, key, payload):
    require_admin(actor)
    role = ROLE_NAMES.get(key, key)
    if role not in ROLE_NAMES.values():
        raise ErpAdapterError(422, "UNKNOWN_ROLE", "未知岗位。")
    patch = dict(payload)
    note = patch.pop("note", "")

    def invalid():
        raise ErpAdapterError(422, "INVALID_POLICY", "请检查策略字段、工具编号和参数格式。")

    if not isinstance(note, str) or len(note) > 300 or set(patch) - {
        "canExport", "allowSanitizedLlm", "allowedWarehouses", "blockedFields", "toolOverrides"
    }:
        invalid()
    for field in ("canExport", "allowSanitizedLlm"):
        if field in patch and not isinstance(patch[field], bool):
            invalid()
    for field in ("allowedWarehouses", "blockedFields"):
        if field not in patch or (field == "allowedWarehouses" and patch[field] is None):
            continue
        values = patch[field]
        if not isinstance(values, list) or not all(isinstance(v, str) and v.strip() for v in values):
            invalid()
        patch[field] = sorted({v.strip() for v in values})
    if "allowedWarehouses" in patch and patch["allowedWarehouses"] is None:
        patch["allowedWarehouses"] = []
    overrides = patch.get("toolOverrides", {})
    if not isinstance(overrides, dict):
        invalid()
    for key, enabled in overrides.items():
        if any(key in (a["action"], a["zhName"]) for a in L4_NATIVE_ONLY_ACTIONS) or key.lower().startswith((
            "approve", "submit", "post_", "pay", "delete", "send", "change_permission",
            "update_permission", "l4", "external_send", "stock_post", "permission_change",
        )):
            raise ErpAdapterError(422, "L4_ACTION_FORBIDDEN", "该操作仅限原业务流程办理。")
        if isinstance(enabled, dict):
            if set(enabled) - {"enabled", "requireConfirm", "dataScopeNote"}:
                invalid()
            confirm, scope_note = enabled.get("requireConfirm", False), enabled.get("dataScopeNote", "")
            enabled = enabled.get("enabled")
        else:
            confirm, scope_note = False, ""
        if not isinstance(confirm, bool) or not isinstance(scope_note, str) or len(scope_note) > 300:
            invalid()
        overrides[key] = {"enabled": enabled, "requireConfirm": confirm, "dataScopeNote": scope_note}
        if key not in TOOL_REGISTRY or not isinstance(enabled, bool):
            invalid()
        if enabled and role not in TOOL_REGISTRY[key]["erpAllowedRoles"]:
            raise ErpAdapterError(422, "CANNOT_EXCEED_ERP_PERMISSION", "不能扩大 ERP 岗位权限。")
    return store.update_permission_policy(actor, role, _defaults(role), patch, note.strip())


def _intersection(*limits):
    sets = [set(limit) for limit in limits if limit is not None]
    return sorted(set.intersection(*sets)) if sets else None


def document_roles(doc_type, tool_id):
    if doc_type in ("purchase_order", "sales_order") and tool_id in {
        "prepare_draft", "validate_draft", "create_draft", "update_draft", "search_documents"
    }:
        roles = PURCHASE if doc_type == "purchase_order" else SALES
        return roles | {"仓库负责人"} if tool_id == "search_documents" else roles
    return DOC_ROLES.get(doc_type, set())


def evaluate_effective_permissions(actor, store, task_constraints=None, resource_scope=None):
    task, resource = task_constraints or {}, resource_scope or {}
    version, policies, _ = store.permission_snapshot()
    roles = set(actor.get("canonicalRoles", [])) & set(ROLE_NAMES.values()) if actor.get("authenticated") else set()
    rules = [_policy(policies, role) for role in roles]
    # Any explicit restriction still applies to a user wearing multiple hats.
    blocked = {key for rule in rules for key in rule["blockedFields"]}
    blocked.update(resource.get("blockedFields", ()))
    blocked.update(task.get("blockedFields", ()))
    scopes = actor.get("scopes") or {}
    warehouses = _intersection(scopes.get("warehouses"), resource.get("warehouses"), task.get("warehouses"),
                               *(rule["allowedWarehouses"] or None for rule in rules))
    companies = _intersection(scopes.get("companies"), resource.get("companies"), task.get("companies"))
    denied = (resource.get("allowed") is False or resource.get("canRead") is False
              or resource.get("ownerOperator", resource.get("operator", actor.get("operator"))) != actor.get("operator")
              or not roles.intersection(resource.get("allowedRoles", roles)))
    for key, limit in (("company", companies), ("warehouse", warehouses)):
        requested = resource.get(key, resource.get(key + "Id"))
        if limit is not None and (not limit or (requested is not None and requested not in limit)):
            denied = True
    doc_type = (resource.get("docType") or "").lower().replace(" ", "_")
    allow_llm = bool(roles) and not denied and all(r["allowSanitizedLlm"] for r in rules)
    tools = []
    for spec in TOOL_CATALOG:
        tool = spec["toolId"]
        eligible = roles.intersection(spec["erpAllowedRoles"])
        reasons = []
        if not eligible:
            reasons.append("当前 ERP 岗位无权使用")
        scoped_roles = eligible.intersection(resource.get("allowedRoles", roles))
        if denied or not scoped_roles or (doc_type and not scoped_roles.intersection(document_roles(doc_type, tool))):
            reasons.append("超出资料或单据范围")
        explicit_overrides = [policies.get(role, {}).get("toolOverrides", {}).get(tool) for role in roles]
        overrides = [rule["toolOverrides"].get(tool, {}) for rule in rules]
        if any(item is not None and not item.get("enabled", True) for item in explicit_overrides):
            admin_allowed = False
        elif any(item is not None and item.get("enabled", True) for item in explicit_overrides):
            admin_allowed = True
        else:
            admin_allowed = any(item.get("enabled", True) for item in overrides) if overrides else False
        if not admin_allowed:
            reasons.append("管理员已禁用")
        if spec["requiresExportPerm"] and (not all(rule["canExport"] for rule in rules)
                                          or not resource.get("canExport", True) or not task.get("canExport", True)):
            admin_allowed = False
            reasons.append("不允许导出")
        if (task.get("readOnly") and spec["riskLevel"] == "L3" or tool in task.get("blockedTools", ())
                or any(tool not in limit["allowedTools"] for limit in (task, resource) if "allowedTools" in limit)):
            reasons.append("本次任务或资料不允许该操作")
        fields = [f for f in spec["availableFields"] if f not in blocked and
                  all("allowedFields" not in source or f in source["allowedFields"] for source in (resource, task))]
        if not fields or blocked.intersection(resource.get("requiredFields", [])):
            reasons.append("字段受限")
        # Authorization and rollout are distinct. Legacy routes only reuse the authorization check.
        permitted = not reasons
        tools.append({**spec, "permitted": permitted, "allowed": permitted, "erpAllowed": bool(eligible),
                      "adminAllowed": admin_allowed, "effectiveAllowed": permitted,
                      "allowSanitizedLlm": allow_llm, "allowedFields": fields if permitted else [],
                      "maskedFields": sorted(set(spec["availableFields"]) - set(fields)) if permitted else spec["availableFields"],
                      "requireExtraConfirm": any(item.get("requireConfirm") for item in overrides),
                      "dataScopeNote": "、".join(item["dataScopeNote"] for item in overrides if item.get("dataScopeNote"))
                                       or ("限仓库 " + "、".join(warehouses) if warehouses is not None else "沿用 ERP 数据范围"),
                      "reasons": reasons, "denialReason": "，".join(reasons)})
    can_export = next(t["permitted"] for t in tools if t["toolId"] == "export_file")
    for item in tools:
        item["canExport"] = can_export and item["permitted"]
    return {
        "actor": public_actor_dict(actor), "policyVersion": version, "isAdmin": actor.get("isAdmin", False),
        "summary": {"totalCatalogTools": len(tools), "enabledInCurrentBatch": sum(t["enabledInBatch"] for t in tools),
                    "permittedToolsCount": sum(t["permitted"] for t in tools),
                    "canExport": can_export, "allowSanitizedLlm": allow_llm},
        "tools": tools, "l4NativeOnly": L4_NATIVE_ONLY_ACTIONS, "blockedFields": sorted(blocked),
        "scopes": {"companies": companies, "warehouses": warehouses},
    }


def is_permitted(permissions, tool):
    return any(t["toolId"] == tool and t["permitted"] for t in permissions["tools"])


def require_tool(permissions, tool):
    if not is_permitted(permissions, tool):
        raise ErpAdapterError(403, "FORBIDDEN", "当前身份、资料范围或岗位策略不允许此操作。")
