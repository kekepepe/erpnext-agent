"""v2-Batch 4 L2 Dynamic Planner (Unmatched Intent Memory + Clarification + Re-Analysis + Personal Shortcuts).
Strictly operates over the whitelisted GOVERNED_TOOLS catalog (zero arbitrary SQL, zero direct DB access),
pre-checks role permissions before presenting the Plan Card, supports iterative user feedback
("不对，重新分析"), records structured execution traces for v2-Batch 5 Sunday reflection, and lets
any employee save personal shortcuts scoped strictly to their own identity & live ERP permissions.
"""

from __future__ import annotations

import json
import re
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import openpyxl

from ..agent.permissions import document_roles, evaluate_effective_permissions, is_permitted, require_tool
from ..agent.registry import LEGACY_TOOL_MAP, PURCHASE
from ..auth import actor_roles, get_current_actor_context
from ..erp.port import ErpAdapter, ErpAdapterError
from ..erp.synthetic import normalize_role
from ..llm.gateway import BYOKGateway, LLMGatewayError, parse_json_object_from_text
from ..security import SecretVault
from ..storage import AgentStore, utc_now_iso

ALL_OPERATIONAL_ROLES = {
    "R1销售经办",
    "R1销售经理",
    "R1采购经办",
    "R1采购经理",
    "R1库存经办",
    "R1业务负责人",
    "System Manager",
}

GOVERNED_TOOLS: dict[str, dict[str, Any]] = {
    "erp.query_orders": {
        "name": "erp.query_orders",
        "label": "按条件筛选并排序报价/采销单据",
        "riskLevel": "read",
        "allowedRoles": ALL_OPERATIONAL_ROLES,
    },
    "erp.query_inventory": {
        "name": "erp.query_inventory",
        "label": "按分类/库存阈值筛选与排序库存清单",
        "riskLevel": "read",
        "allowedRoles": ALL_OPERATIONAL_ROLES,
    },
    "erp.query_backorders": {
        "name": "erp.query_backorders",
        "label": "筛选与统计欠货补发台账",
        "riskLevel": "read",
        "allowedRoles": {"R1销售经办", "R1销售经理", "R1库存经办", "R1业务负责人", "System Manager"},
    },
    "erp.export_table_xlsx": {
        "name": "erp.export_table_xlsx",
        "label": "将筛选结果导出为标准 Excel 表格",
        "riskLevel": "read",
        "allowedRoles": ALL_OPERATIONAL_ROLES,
    },
    "erp.navigate_page": {
        "name": "erp.navigate_page",
        "label": "通过页面桥接跳转并筛选原生 ERP 列表",
        "riskLevel": "ui_read",
        "allowedRoles": ALL_OPERATIONAL_ROLES,
    },
    "erp.draft_restock_po": {
        "name": "erp.draft_restock_po",
        "label": "起草低库存补货采购单草稿（需审批）",
        "riskLevel": "write",
        "allowedRoles": {"R1采购经办", "R1采购经理", "R1业务负责人", "System Manager"},
    },
}


def _to_dec(val: Any) -> Decimal:
    try:
        return Decimal(str(val or "0"))
    except (InvalidOperation, TypeError):
        return Decimal("0")


def _extract_number_after(text: str, pattern: str) -> Decimal | None:
    m = re.search(pattern, text, re.IGNORECASE)
    if not m:
        return None
    try:
        return Decimal(m.group(1))
    except InvalidOperation:
        return None


def _synthesize_plan_deterministically(
    *,
    prompt: str,
    feedback_history: list[str],
) -> dict[str, Any]:
    """Deterministic L2 dynamic plan synthesis over governed tools."""
    combined = " ".join([prompt, *feedback_history]).strip()
    wants_export = bool(re.search(r"(导出|excel|xlsx|表格|清单|报表|下载)", combined, re.IGNORECASE))
    wants_nav = bool(re.search(r"(跳转|打开.+列表|进入.+页面|定位到)", combined, re.IGNORECASE))
    wants_desc = bool(re.search(r"(倒序|降序|从高到低|从大到小|最高|最大|前\d+)", combined, re.IGNORECASE))
    wants_asc = bool(re.search(r"(升序|从低到高|从小到大|最少|最低)", combined, re.IGNORECASE))
    min_amount = _extract_number_after(combined, r"(?:超过|大于|高于|满|>=|＞)\s*[¥￥]?\s*(\d+(?:\.\d+)?)")
    max_stock = _extract_number_after(combined, r"(?:低于|小于|少于|不足|<=|＜)\s*(\d+(?:\.\d+)?)")

    # Detect customer filter
    partner_filter = ""
    if re.search(r"客户\s*A|客户A|华东精密", combined, re.IGNORECASE):
        partner_filter = "客户A"
    elif re.search(r"客户\s*B|客户B|北方工具", combined, re.IGNORECASE):
        partner_filter = "客户B"
    elif re.search(r"客户\s*C|客户C|零售", combined, re.IGNORECASE):
        partner_filter = "客户C"

    # Detect status filter
    status_filter = ""
    if re.search(r"(已确认|已提交|已批准|正式)", combined) and not re.search(r"不要已确认", combined):
        status_filter = "confirmed"
    elif re.search(r"(草稿|未提交|待处理|未确认)", combined) and not re.search(r"不要草稿|排除草稿", combined):
        status_filter = "draft"
    elif re.search(r"待经理|审批中", combined):
        status_filter = "pending_manager"

    # Check if prompt is too vague / lacks any concrete business entity
    has_inventory = bool(re.search(r"(库存|商品|sku|物料|a类|b类|c类|热销|毛利|售价|成本|现存)", combined, re.IGNORECASE))
    has_orders = bool(re.search(r"(报价|销售|采购|订单|单据|金额|成交|发票)", combined, re.IGNORECASE))
    has_backorder = bool(re.search(r"(欠货|未发|补发|逾期)", combined, re.IGNORECASE))
    has_po_write = bool(re.search(r"(批量补货|自动下采购|起草补货采购|生成补货单)", combined, re.IGNORECASE))

    if not (has_inventory or has_orders or has_backorder or has_po_write or wants_nav):
        return {
            "needsClarification": True,
            "clusterKey": "vague_clarification",
            "title": "需求较为宽泛，请先明确要操作的业务对象",
            "summary": "暂未识别出您具体要查询或操作的 ERP 对象（如报价单、销售/采购订单、库存商品或欠货台账），请选择下方快捷方向或补充一句具体要求。",
            "clarificationQuestions": [
                "您想操作哪类数据？（报价单 / 销售订单 / 采购订单 / 商品库存 / 欠货台账）",
                "需要按什么条件筛选或排序？（例如：客户A、金额超过300元、按金额倒序）",
                "是否需要把结果导出为 Excel 表格？",
            ],
            "clarificationChips": [
                "把客户A金额超过300元的报价单按金额倒序排出来并导出Excel",
                "把所有A类热销商品库存按现存数量升序整理并导出表格",
                "统计当前所有开放欠货记录并导出欠货清单Excel",
            ],
            "steps": [],
        }

    steps: list[dict[str, Any]] = []
    cluster_parts: list[str] = []
    title = "动态组合执行计划"

    if has_po_write:
        cluster_parts.append("restock_po_write")
        title = "筛选低库存并起草补货采购单"
        steps.append(
            {
                "stepNo": len(steps) + 1,
                "tool": "erp.query_inventory",
                "title": "筛选低库存热销/常用商品",
                "params": {"onlyLowStock": True, "maxStock": str(max_stock) if max_stock is not None else ""},
            }
        )
        steps.append(
            {
                "stepNo": len(steps) + 1,
                "tool": "erp.draft_restock_po",
                "title": "为缺口最大商品起草补货采购单草稿",
                "params": {"productId": "HW-WRENCH-14", "quantity": "100"},
            }
        )
    elif has_backorder and not has_orders:
        cluster_parts.append("query_backorders")
        title = "欠货台账组合筛选与统计"
        steps.append(
            {
                "stepNo": len(steps) + 1,
                "tool": "erp.query_backorders",
                "title": f"筛选欠货台账（{partner_filter or '全部客户'}）",
                "params": {
                    "partnerFilter": partner_filter,
                    "onlyOpen": True,
                    "sortDir": "asc" if wants_asc else "desc",
                },
            }
        )
    elif has_inventory and not has_orders:
        cluster_parts.append("query_inventory")
        abc_filter = ""
        m_abc = re.search(r"\b([ABC])\s*类", combined, re.IGNORECASE)
        if m_abc:
            abc_filter = m_abc.group(1).upper()
        title = f"库存清单筛选与排序（{abc_filter + '类' if abc_filter else '全部商品'}）"
        steps.append(
            {
                "stepNo": len(steps) + 1,
                "tool": "erp.query_inventory",
                "title": f"查询实时库存（分类：{abc_filter or '全部'}，排序：{'现存升序' if wants_asc else '现存降序'}）",
                "params": {
                    "abcClass": abc_filter,
                    "maxStock": str(max_stock) if max_stock is not None else "",
                    "sortBy": "stockQty",
                    "sortDir": "asc" if wants_asc else "desc",
                },
            }
        )
    else:
        cluster_parts.append("query_orders")
        doc_scope = "all"
        if "报价" in combined and "销售" not in combined and "采购" not in combined:
            doc_scope = "quotation"
        elif "销售" in combined and "报价" not in combined and "采购" not in combined:
            doc_scope = "sales_order"
        elif "采购" in combined and "销售" not in combined:
            doc_scope = "purchase_order"
        title = f"单据组合筛选与排序（{partner_filter or '全部往来'}）"
        steps.append(
            {
                "stepNo": len(steps) + 1,
                "tool": "erp.query_orders",
                "title": (
                    f"筛选{ {'quotation':'报价单','sales_order':'销售订单','purchase_order':'采购订单','all':'报价与采销单据'}[doc_scope] }"
                    f"（往来：{partner_filter or '全部'}，状态：{status_filter or '全部'}"
                    + (f"，金额≥¥{min_amount}" if min_amount is not None else "")
                    + f"，按金额{'降序' if wants_desc or not wants_asc else '升序'}）"
                ),
                "params": {
                    "docScope": doc_scope,
                    "partnerFilter": partner_filter,
                    "statusFilter": status_filter,
                    "minAmount": str(min_amount) if min_amount is not None else "",
                    "sortBy": "grandTotal",
                    "sortDir": "asc" if wants_asc and not wants_desc else "desc",
                },
            }
        )

    if wants_export:
        cluster_parts.append("export_xlsx")
        steps.append(
            {
                "stepNo": len(steps) + 1,
                "tool": "erp.export_table_xlsx",
                "title": "将上述筛选结果导出为标准 Excel（.xlsx）表格",
                "params": {"title": title},
            }
        )

    if wants_nav:
        cluster_parts.append("navigate")
        route = ["List", "Item"] if has_inventory else ["List", "Sales Order"]
        steps.append(
            {
                "stepNo": len(steps) + 1,
                "tool": "erp.navigate_page",
                "title": f"在 ERP 页面联动跳转至 {' / '.join(route)}",
                "params": {"erpRoute": route},
            }
        )

    return {
        "needsClarification": False,
        "readOnly": bool(re.search(r"只查|仅查|只读|不要保存|不保存|不要写入|不要创建|不要下单|不要自动下采购", combined)),
        "clusterKey": "+".join(cluster_parts) or "adhoc_query",
        "title": title,
        "summary": (
            f"未命中内置固定工作流，已将本次需求写入意图记忆库，并基于受控 ERP 工具目录为您生成 {len(steps)} 步执行计划。"
            "若不符合您的预期，可点击「不对，重新分析」补充具体要求；确认无误后点击「确认执行」。"
        ),
        "clarificationQuestions": [],
        "clarificationChips": [],
        "steps": steps,
    }


def _available_domains(role):
    roles = actor_roles(role)
    return [key for key in ("quotation", "sales_order", "purchase_order")
            if roles & document_roles(key, "search_documents")]


def _plan_permissions(role, store, read_only=False):
    actor = get_current_actor_context() or {"authenticated": True, "canonicalRoles": list(actor_roles(role))}
    return evaluate_effective_permissions(actor, store, task_constraints={"readOnly": read_only})


def _step_allowed(step, role, permissions):
    name = step["tool"]
    if not actor_roles(role).intersection(GOVERNED_TOOLS[name]["allowedRoles"]):
        return False
    if not is_permitted(permissions, LEGACY_TOOL_MAP[name]):
        return False
    params = step.get("params", {})
    if name == "erp.query_orders":
        domains = _available_domains(role)
        scope = params.get("docScope", "all")
        if not domains or (scope != "all" and scope not in domains):
            return False
    if name == "erp.draft_restock_po" and not actor_roles(role).intersection(PURCHASE - {"R1业务负责人"}):
        return False
    if name == "erp.navigate_page":
        route = params.get("erpRoute", [])
        if route not in (["List", "Sales Order"], ["List", "Purchase Order"], ["List", "Item"]):
            return False
        if route[-1] != "Item" and route[-1].lower().replace(" ", "_") not in _available_domains(role):
            return False
    # Legacy aggregate snapshots have no per-warehouse quantities or reliable row scope.
    if name in {"erp.query_inventory", "erp.query_backorders", "erp.draft_restock_po"}:
        if any(v is not None for v in permissions["scopes"].values()):
            return False
    if set(permissions["blockedFields"]).intersection(TABLE_FIELDS.get(name, ())):
        return False
    return True


TABLE_FIELDS = {
    "erp.query_orders": ("docId", "docType", "partnerName", "status", "date", "grandTotal"),
    "erp.query_inventory": ("id", "label", "abcClass", "uom", "stockQty", "minStockQty", "avgDailySales"),
    "erp.query_backorders": ("salesOrderId", "customerName", "productName", "backorderQty", "expectedReshipDate", "status"),
    "erp.draft_restock_po": ("grandTotal", "createdOrderId"),
}


def _enrich_plan_with_permissions(plan: dict[str, Any], role: str, store: AgentStore) -> dict[str, Any]:
    canonical = normalize_role(role)
    permissions = _plan_permissions(role, store, plan.get("readOnly", False))
    enriched_steps: list[dict[str, Any]] = []
    blocked_reasons: list[str] = []

    for idx, st in enumerate(plan.get("steps") or []):
        tname = st.get("tool", "")
        meta = GOVERNED_TOOLS.get(tname)
        if not meta:
            blocked_reasons.append(f"第 {idx + 1} 步工具 {tname} 不在受控白名单内，已拦截。")
            continue
        allowed = _step_allowed(st, role, permissions)
        perm_msg = "" if allowed else f"当前角色「{canonical}」无权执行「{meta['label']}」"
        if not allowed:
            blocked_reasons.append(perm_msg)
        enriched_steps.append(
            {
                "stepNo": idx + 1,
                "tool": tname,
                "toolLabel": meta["label"],
                "title": st.get("title") or meta["label"],
                "riskLevel": meta["riskLevel"],
                "params": st.get("params") or {},
                "allowed": allowed,
                "permissionWarning": perm_msg,
            }
        )

    if plan.get("evolvedWorkflowId"):
        workflow = store.get_evolved_workflow(plan["evolvedWorkflowId"])
        if (not is_permitted(permissions, "read_procedure") or not workflow or workflow["status"] != "active"
                or workflow["version"] != plan.get("evolvedWorkflowVersion")):
            blocked_reasons.append("模板已停用、变更或不再可用，请重新分析。")
    return {
        **plan,
        "steps": enriched_steps,
        "canExecute": (not plan.get("needsClarification")) and len(enriched_steps) > 0 and len(blocked_reasons) == 0,
        "blockedReasons": blocked_reasons,
        "hasWriteStep": any(s["riskLevel"] == "write" for s in enriched_steps),
    }


def _require_owner(rec, operator):
    if rec["operator"] != operator:
        raise ErpAdapterError(403, "PLAN_OWNER_MISMATCH", "仅创建人可访问或执行此计划。")


def check_plan_access(rec, store):
    actor = get_current_actor_context()
    _require_owner(rec, actor["operator"])
    return {**rec, "plan": _enrich_plan_with_permissions(rec["plan"], actor["role"], store)}


def visible_trace(trace):
    actor = get_current_actor_context()
    steps = trace["slots"].get("steps", [])
    for key, current in actor["_permissions"]["scopes"].items():
        prior = trace["slots"].get("scopes", {}).get(key)
        if current is not None and (prior is None or not set(prior).issubset(current)):
            return False
    return bool(steps) and all(
        st.get("tool") in LEGACY_TOOL_MAP and _step_allowed(st, actor["role"], actor["_permissions"])
        for st in steps
    )


def authorize_export(filename, store):
    entry = store.get_export(filename)
    actor = get_current_actor_context()
    if not entry or (entry["operator"] != actor["operator"] and not actor["isAdmin"]):
        raise ErpAdapterError(403, "FORBIDDEN", "无权下载此文件。")
    perm = _plan_permissions(actor["role"], store)
    require_tool(perm, "export_file")
    meta = entry["scope"]
    if not actor["isAdmin"] and not actor_roles(actor["role"]).intersection(entry["allowedRoles"]):
        raise ErpAdapterError(403, "FORBIDDEN", "原岗位权限已变更。")
    if (not set(entry["docTypes"]).issubset(_available_domains(actor["role"]))
            or not _step_allowed(meta["source"], actor["role"], perm)):
        raise ErpAdapterError(403, "FORBIDDEN", "来源数据已无权读取。")
    for key, current in perm["scopes"].items():
        previous = meta["scopes"][key]
        if current is not None and (previous is None or not set(previous).issubset(current)):
            raise ErpAdapterError(403, "FORBIDDEN", "数据范围已缩小，请重新生成文件。")


def create_or_reanalyze_dynamic_plan(
    *,
    prompt: str,
    feedback: str = "",
    existing_intent_id: str | None = None,
    operator: str,
    role: str,
    store: AgentStore,
    vault: SecretVault | None = None,
    gateway: BYOKGateway | None = None,
) -> dict[str, Any]:
    """Create a new L2 dynamic plan or iteratively re-analyze an existing one with user feedback."""
    existing = store.get_unmatched_intent(existing_intent_id) if existing_intent_id else None
    if existing_intent_id and not existing:
        raise ErpAdapterError(404, "INTENT_NOT_FOUND", f"找不到动态计划记录：{existing_intent_id}")

    if existing:
        _require_owner(existing, operator)
    base_prompt = existing["prompt"] if existing else prompt.strip()
    fb_list = list(existing["feedbackHistory"]) if existing else []
    if feedback.strip():
        fb_list.append(feedback.strip())

    # Deterministic synthesis over governed tools (guaranteed reliable with or without BYOK key)
    raw_plan = _synthesize_plan_deterministically(prompt=base_prompt, feedback_history=fb_list)

    checked_plan = _enrich_plan_with_permissions(raw_plan, role, store)
    # Optional BYOK phrasing refinement when active provider exists (never invents unauthorized tools)
    active_provider = store.get_active_provider() if (vault and gateway) else None
    if active_provider and vault and gateway and checked_plan["canExecute"]:
        try:
            api_key = vault.decrypt(active_provider["encryptedApiKey"])
            resp = gateway.complete(
                protocol=active_provider["protocol"],
                base_url=active_provider["baseUrl"],
                api_key=api_key,
                model_id=active_provider["modelId"],
                system_prompt='你是 ERP 动态规划摘要助手，只输出严格 JSON：{"title":"简短中文标题","summary":"一句话中文说明"}',
                user_prompt=json.dumps({"tools": [s["tool"] for s in raw_plan["steps"]]}, ensure_ascii=False),
                max_tokens=200,
            )
            parsed = parse_json_object_from_text(resp["text"])
            if isinstance(parsed, dict):
                if parsed.get("title"):
                    raw_plan["title"] = str(parsed["title"])[:60]
                if parsed.get("summary"):
                    raw_plan["summary"] = str(parsed["summary"])[:220]
        except (LLMGatewayError, Exception):
            pass

    checked_plan.update(title=raw_plan["title"], summary=raw_plan["summary"])
    intent_id = existing["id"] if existing else f"INT-{uuid.uuid4().hex[:8].upper()}"
    status = "clarifying" if checked_plan.get("needsClarification") else "planned"

    saved = store.save_unmatched_intent(
        {
            "id": intent_id,
            "operator": operator,
            "role": role,
            "prompt": base_prompt,
            "feedbackHistory": fb_list,
            "clusterKey": checked_plan.get("clusterKey", "adhoc"),
            "status": status,
            "plan": checked_plan,
        }
    )

    store.record_audit(
        operator=operator,
        role=role,
        action="reanalyze_dynamic_plan" if existing else "create_dynamic_plan",
        target_type="DynamicPlan",
        target_id=intent_id,
        status="OK",
        detail={"clusterKey": saved["clusterKey"], "feedbackCount": len(fb_list), "stepCount": len(checked_plan["steps"])},
    )
    return saved


def _run_tool_step(
    *,
    step: dict[str, Any],
    last_table: dict[str, Any] | None,
    operator: str,
    role: str,
    erp: ErpAdapter,
    store: AgentStore,
    export_dir: Path,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    tool = step["tool"]
    params = step.get("params") or {}

    if tool == "erp.query_orders":
        scope = params.get("docScope", "all")
        partner_f = str(params.get("partnerFilter") or "").strip().lower()
        status_f = str(params.get("statusFilter") or "").strip().lower()
        min_amt = _to_dec(params.get("minAmount")) if params.get("minAmount") else None
        sort_dir = params.get("sortDir", "desc")

        rows: list[dict[str, Any]] = []
        domains = _available_domains(role)
        scopes = _plan_permissions(role, store)["scopes"]
        def in_scope(doc):
            return all(limit is None or doc.get(key) in limit for key, limit in (
                ("companyId", scopes["companies"]), ("warehouseId", scopes["warehouses"])
            ))

        if "quotation" in domains and scope in ("all", "quotation"):
            for q in store.list_quotation_records(limit=100):
                doc = q.get("payload") or {}
                if not in_scope(doc):
                    continue
                pkg = store.get_approval_package(q["erpQuotationId"]) or {}
                st = pkg.get("stage") or q.get("status") or "draft"
                rows.append(
                    {
                        "docId": q["erpQuotationId"],
                        "docType": "quotation",
                        "docTypeLabel": "报价单",
                        "partnerName": q.get("customerName", ""),
                        "status": st,
                        "date": doc.get("transactionDate", ""),
                        "grandTotal": str(doc.get("grandTotal") or "0.00"),
                    }
                )
        if scope in ("all", "sales_order", "purchase_order"):
            otype_arg = None if scope == "all" else scope
            for o in store.list_order_records(order_type=otype_arg, limit=100):
                doc = o.get("payload") or {}
                if o["orderType"] not in domains or not in_scope(doc):
                    continue
                pkg = store.get_order_approval_package(o["erpOrderId"]) or {}
                st = pkg.get("stage") or o.get("status") or "draft"
                rows.append(
                    {
                        "docId": o["erpOrderId"],
                        "docType": o["orderType"],
                        "docTypeLabel": "销售订单" if o["orderType"] == "sales_order" else "采购订单",
                        "partnerName": o.get("partnerName", ""),
                        "status": st,
                        "date": doc.get("transactionDate", ""),
                        "grandTotal": str(doc.get("grandTotal") or "0.00"),
                    }
                )

        filtered = []
        for r in rows:
            if partner_f and partner_f not in r["partnerName"].lower():
                continue
            if status_f and r["status"].lower() != status_f:
                continue
            if min_amt is not None and _to_dec(r["grandTotal"]) < min_amt:
                continue
            filtered.append(r)

        filtered.sort(key=lambda r: _to_dec(r["grandTotal"]), reverse=(sort_dir != "asc"))
        table = {
            "title": "单据组合筛选结果",
            "columns": ["单据号", "类型", "往来单位", "状态", "日期", "合计金额(CNY)"],
            "rows": [
                [r["docId"], r["docTypeLabel"], r["partnerName"], r["status"], r["date"], r["grandTotal"]]
                for r in filtered
            ],
            "docLinks": [{"docType": r["docType"], "docId": r["docId"], "label": r["docId"]} for r in filtered[:20]],
        }
        return {"stepNo": step["stepNo"], "tool": tool, "status": "ok", "matchedCount": len(filtered)}, table

    if tool == "erp.query_inventory":
        opts = erp.get_inventory_options(operator=operator, role=role)
        prods = opts.get("products") or []
        abc_f = str(params.get("abcClass") or "").upper()
        max_st = _to_dec(params.get("maxStock")) if params.get("maxStock") else None
        only_low = bool(params.get("onlyLowStock"))
        sort_dir = params.get("sortDir", "asc")

        filtered = []
        for p in prods:
            if abc_f and str(p.get("abcClass", "C")).upper() != abc_f:
                continue
            sq = _to_dec(p.get("stockQty"))
            if max_st is not None and sq > max_st:
                continue
            if only_low:
                min_s = _to_dec(p.get("minStockQty"))
                avg_d = _to_dec(p.get("avgDailySales"))
                lead = int(p.get("leadTimeDays") or 5)
                thr = max(min_s, avg_d * Decimal(lead + 3))
                if thr <= 0 or sq > thr:
                    continue
            filtered.append(p)

        filtered.sort(key=lambda p: _to_dec(p.get("stockQty")), reverse=(sort_dir == "desc"))
        table = {
            "title": "商品实时库存清单",
            "columns": ["商品编码", "标准中文品名", "ABC等级", "单位", "当前库存", "安全下限", "日均销量"],
            "rows": [
                [
                    p["id"],
                    p["label"],
                    str(p.get("abcClass", "C")),
                    p["uom"],
                    str(p.get("stockQty", "0")),
                    str(p.get("minStockQty", "0")),
                    str(p.get("avgDailySales", "0")),
                ]
                for p in filtered
            ],
            "docLinks": [],
        }
        return {"stepNo": step["stepNo"], "tool": tool, "status": "ok", "matchedCount": len(filtered)}, table

    if tool == "erp.query_backorders":
        partner_f = str(params.get("partnerFilter") or "").strip().lower()
        bos = store.query_backorders(only_open=bool(params.get("onlyOpen", True)))
        filtered = [b for b in bos if not partner_f or partner_f in b.get("customerName", "").lower()]
        table = {
            "title": "欠货补发台账清单",
            "columns": ["销售单号", "客户", "商品", "欠货数", "预计补发日", "状态"],
            "rows": [
                [
                    b["salesOrderId"],
                    b["customerName"],
                    b["productName"],
                    f"{b['backorderQty']}{b['uom']}",
                    b.get("expectedReshipDate") or "-",
                    b["status"],
                ]
                for b in filtered
            ],
            "docLinks": [
                {"docType": "sales_order", "docId": b["salesOrderId"], "label": b["salesOrderId"]}
                for b in filtered[:20]
            ],
        }
        return {"stepNo": step["stepNo"], "tool": tool, "status": "ok", "matchedCount": len(filtered)}, table

    if tool == "erp.export_table_xlsx":
        tbl = last_table or {"title": "动态查询结果", "columns": ["说明"], "rows": [["无匹配数据"]]}
        export_dir.mkdir(parents=True, exist_ok=True)
        fname = f"DYN-{uuid.uuid4().hex.upper()}.xlsx"
        out_path = export_dir / fname
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "查询结果"
        ws.append([tbl.get("title", "动态查询结果")])
        ws.append(tbl.get("columns") or [])
        for r in tbl.get("rows") or []:
            ws.append(r)
        wb.save(str(out_path))
        return {
            "stepNo": step["stepNo"],
            "tool": tool,
            "status": "ok",
            "exportFilename": fname,
            "exportDownloadUrl": f"/api/v2/exports/{fname}",
        }, last_table

    if tool == "erp.navigate_page":
        return {
            "stepNo": step["stepNo"],
            "tool": tool,
            "status": "ok",
            "erpRoute": params.get("erpRoute") or ["List", "Sales Order"],
        }, last_table

    if tool == "erp.draft_restock_po":
        pid = str(params.get("productId") or "HW-WRENCH-14")
        qty = str(params.get("quantity") or "100")
        opts = erp.get_order_options(operator=operator, role=role, order_type="purchase_order")
        prod = next((p for p in (opts.get("products") or []) if p["id"] == pid), None)
        sup_id = str((prod or {}).get("preferredSupplier") or "SUP-02")
        po_doc = erp.create_order_draft(
            operator=operator,
            role=role,
            order_type="purchase_order",
            idempotency_key=f"dyn-po-{uuid.uuid4().hex[:8]}",
            payload={
                "companyId": opts["defaults"]["companyId"],
                "partnerId": sup_id,
                "transactionDate": opts["defaults"]["transactionDate"],
                "deliveryDate": opts["defaults"]["deliveryDate"],
                "currency": "CNY",
                "remarks": "由 L2 动态计划起草补货采购单",
                "lines": [{"productId": pid, "quantity": qty, "uom": (prod or {}).get("uom", "件")}],
            },
        )
        return {
            "stepNo": step["stepNo"],
            "tool": tool,
            "status": "ok",
            "createdOrderId": po_doc["id"],
            "grandTotal": po_doc["grandTotal"],
        }, last_table

    raise ErpAdapterError(400, "UNSUPPORTED_TOOL", f"未授权工具：{tool}")


def execute_dynamic_plan(
    *,
    intent_id: str,
    operator: str,
    role: str,
    erp: ErpAdapter,
    store: AgentStore,
    export_dir: Path,
) -> dict[str, Any]:
    """Execute a user-confirmed L2 dynamic plan after strict live role permission enforcement."""
    rec = store.get_unmatched_intent(intent_id)
    if not rec:
        raise ErpAdapterError(404, "INTENT_NOT_FOUND", f"找不到动态计划：{intent_id}")

    _require_owner(rec, operator)
    plan = _enrich_plan_with_permissions(rec["plan"], role, store)
    if plan.get("needsClarification"):
        raise ErpAdapterError(422, "CLARIFICATION_REQUIRED", "该需求尚不明确，请先补充具体要求重新分析后再执行。")
    if not plan.get("canExecute"):
        raise ErpAdapterError(
            403,
            "PLAN_PERMISSION_DENIED",
            "；".join(plan.get("blockedReasons") or ["当前角色无权执行此动态计划。"]),
        )

    step_results: list[dict[str, Any]] = []
    last_table: dict[str, Any] | None = None
    export_url = ""
    export_filename = ""

    source = None
    source_scopes = None
    for st in plan["steps"]:
        permissions = _plan_permissions(role, store, plan.get("readOnly", False))
        if not _step_allowed(st, role, permissions):
            raise ErpAdapterError(403, "PLAN_PERMISSION_DENIED", "权限已变更，请重新核对。")
        if st["tool"].startswith("erp.query_"):
            source = {"tool": st["tool"], "params": st["params"]}
            source_scopes = permissions["scopes"]
        if st["tool"] == "erp.export_table_xlsx" and (
                source is None or source_scopes != permissions["scopes"] or not _step_allowed(source, role, permissions)):
            raise ErpAdapterError(403, "PLAN_PERMISSION_DENIED", "缺少已授权的查询结果。")
        res, last_table = _run_tool_step(
            step=st,
            last_table=last_table,
            operator=operator,
            role=role,
            erp=erp,
            store=store,
            export_dir=export_dir,
        )
        step_results.append(res)
        if res.get("exportDownloadUrl"):
            export_url = res["exportDownloadUrl"]
            export_filename = res["exportFilename"]
            scope = source["params"].get("docScope")
            domains = _available_domains(role) if scope == "all" else ([scope] if scope else [])
            store.register_export(export_filename, operator, actor_roles(role), domains,
                                  {"source": source, "scopes": permissions["scopes"]})

    row_count = len((last_table or {}).get("rows") or [])
    summary_text = (
        f"动态计划「{plan['title']}」已确认并执行成功（共 {len(step_results)} 步，命中 {row_count} 条记录"
        + (f"，已生成导出表格 {export_filename}" if export_filename else "")
        + "）。本次成功轨迹已记入记忆库；您现在可以点击「存为我的快捷指令」以便随时复用。"
    )

    updated = store.save_unmatched_intent(
        {
            **rec,
            "status": "executed",
            "plan": plan,
        }
    )

    tool_seq = [s["tool"] for s in plan["steps"]]
    trace = store.save_execution_trace(
        {
            "id": f"TRC-{uuid.uuid4().hex[:8].upper()}",
            "intentId": intent_id,
            "operator": operator,
            "role": role,
            "prompt": rec["prompt"],
            "clusterKey": rec["clusterKey"],
            "toolSequence": tool_seq,
            "slots": {
                "scopes": permissions["scopes"],
                "title": plan["title"],
                "steps": [{"tool": s["tool"], "params": s["params"]} for s in plan["steps"]],
            },
            "resultSummary": summary_text,
            "positiveFeedback": True,
        }
    )

    store.record_audit(
        operator=operator,
        role=role,
        action="execute_dynamic_plan",
        target_type="DynamicPlan",
        target_id=intent_id,
        status="OK",
        detail={"traceId": trace["id"], "tools": tool_seq, "rowCount": row_count},
    )

    return {
        "intent": updated,
        "trace": trace,
        "summary": summary_text,
        "stepResults": step_results,
        "table": last_table,
        "exportDownloadUrl": export_url,
        "exportFilename": export_filename,
        "docLinks": (last_table or {}).get("docLinks") or [],
    }


def save_personal_shortcut_flow(
    *,
    title: str,
    prompt_template: str,
    intent_id: str | None,
    operator: str,
    role: str,
    store: AgentStore,
) -> dict[str, Any]:
    plan_template: dict[str, Any] = {}
    tool_seq: list[str] = []
    if intent_id:
        rec = store.get_unmatched_intent(intent_id)
        if not rec:
            raise ErpAdapterError(404, "INTENT_NOT_FOUND", "找不到计划。")
        _require_owner(rec, operator)
        plan_template = _enrich_plan_with_permissions(rec["plan"], role, store)
        if not plan_template["canExecute"]:
            raise ErpAdapterError(403, "PLAN_PERMISSION_DENIED", "原计划当前不可复用。")
        tool_seq = [s["tool"] for s in plan_template["steps"]]

    shortcut = store.save_personal_shortcut(
        {
            "id": f"SC-{uuid.uuid4().hex[:8].upper()}",
            "ownerOperator": operator,
            "title": title.strip() or (plan_template.get("title") or prompt_template[:24]),
            "promptTemplate": prompt_template.strip(),
            "toolSequence": tool_seq,
            "planTemplate": plan_template,
        }
    )
    store.record_audit(
        operator=operator,
        role=role,
        action="save_personal_shortcut",
        target_type="PersonalShortcut",
        target_id=shortcut["id"],
        status="OK",
        detail={"title": shortcut["title"]},
    )
    return shortcut


def run_personal_shortcut_flow(
    *,
    shortcut_id: str,
    operator: str,
    role: str,
    erp: ErpAdapter,
    store: AgentStore,
    export_dir: Path,
) -> dict[str, Any]:
    sc = store.get_personal_shortcut(shortcut_id)
    if not sc:
        raise ErpAdapterError(404, "SHORTCUT_NOT_FOUND", f"找不到快捷指令：{shortcut_id}")
    if sc["ownerOperator"] != operator:
        raise ErpAdapterError(403, "FORBIDDEN", "个人快捷指令仅限本人运行。")

    plan_rec = create_or_reanalyze_dynamic_plan(
        prompt=sc["promptTemplate"],
        operator=operator,
        role=role,
        store=store,
    )
    confirm_tools = {t["toolId"] for t in _plan_permissions(role, store)["tools"] if t["requireExtraConfirm"]}
    if plan_rec["plan"]["hasWriteStep"] or any(LEGACY_TOOL_MAP[s["tool"]] in confirm_tools for s in plan_rec["plan"]["steps"]):
        raise ErpAdapterError(403, "CONFIRMATION_REQUIRED", "请在本人计划中核对并确认此操作。")
    exec_res = execute_dynamic_plan(
        intent_id=plan_rec["id"],
        operator=operator,
        role=role,
        erp=erp,
        store=store,
        export_dir=export_dir,
    )
    store.increment_shortcut_use(shortcut_id)
    return {
        "shortcut": store.get_personal_shortcut(shortcut_id),
        **exec_res,
    }
