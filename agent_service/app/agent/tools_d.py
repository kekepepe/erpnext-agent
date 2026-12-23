"""Batch D tools: personal shortcut reuse, approved enterprise procedures, and safe ERP page navigation."""

from __future__ import annotations

import json
import re
from typing import Any

from ..erp.port import ErpAdapterError
from .audit import sanitized
from .permissions import evaluate_effective_permissions, require_tool
from .registry import ALL, DOC_ROLES, LEGACY_TOOL_MAP, TOOL_REGISTRY
from .sessions import forbidden, invalid, now_iso, uid

UNSAFE_TARGET_RE = re.compile(r"(?:https?://|javascript:|file:|data:|\.\.|[/\\\r\n<>])", re.I)

VIEW_SPECS: dict[str, tuple[str, str, set[str]]] = {
    "quotation": ("Quotation", "quotation", DOC_ROLES["quotation"]),
    "报价单": ("Quotation", "quotation", DOC_ROLES["quotation"]),
    "sales_order": ("Sales Order", "sales_order", DOC_ROLES["sales_order"]),
    "sales order": ("Sales Order", "sales_order", DOC_ROLES["sales_order"]),
    "销售订单": ("Sales Order", "sales_order", DOC_ROLES["sales_order"]),
    "销售单": ("Sales Order", "sales_order", DOC_ROLES["sales_order"]),
    "purchase_order": ("Purchase Order", "purchase_order", DOC_ROLES["purchase_order"]),
    "purchase order": ("Purchase Order", "purchase_order", DOC_ROLES["purchase_order"]),
    "采购订单": ("Purchase Order", "purchase_order", DOC_ROLES["purchase_order"]),
    "采购单": ("Purchase Order", "purchase_order", DOC_ROLES["purchase_order"]),
    "delivery_note": ("Delivery Note", "shipment", DOC_ROLES["shipment"]),
    "delivery note": ("Delivery Note", "shipment", DOC_ROLES["shipment"]),
    "销售出库单": ("Delivery Note", "shipment", DOC_ROLES["shipment"]),
    "发货单": ("Delivery Note", "shipment", DOC_ROLES["shipment"]),
    "purchase_receipt": ("Purchase Receipt", "purchase_order", DOC_ROLES["purchase_order"]),
    "purchase receipt": ("Purchase Receipt", "purchase_order", DOC_ROLES["purchase_order"]),
    "采购入库单": ("Purchase Receipt", "purchase_order", DOC_ROLES["purchase_order"]),
    "item": ("Item", "item", ALL),
    "商品": ("Item", "item", ALL),
    "库存": ("Item", "item", ALL),
}

PREFIX_TO_KEY = (
    ("SAL-QTN-", "quotation"),
    ("SAL-ORD-", "sales_order"),
    ("PUR-ORD-", "purchase_order"),
    ("MAT-DN-", "delivery_note"),
    ("SHP-", "delivery_note"),
    ("MAT-PRE-", "purchase_receipt"),
)

L4_REQUEST_RE = re.compile(
    r"(正式提交|提交审批|审批通过|批准单据|直接批准|确认提交|发货过账|入库过账|收发货过账|扣减库存|付款过账|财务过账|删除单据|删除历史|对外发送|发邮件给客户|修改岗位权限|开放全部权限)",
    re.I,
)
DOC_ID_RE = re.compile(r"\b((?:SAL-QTN|SAL-ORD|PUR-ORD|MAT-DN|MAT-PRE|SHP)-[A-Za-z0-9-]+)\b", re.I)


def map_legacy_tools(tool_seq: list[str]) -> tuple[list[str], list[str], bool]:
    """Map legacy v2.0 tool identifiers to v2.1 canonical tools, flagging unmappable entries."""
    mapped: list[str] = []
    unmappable: list[str] = []
    for raw in tool_seq or []:
        if raw in TOOL_REGISTRY:
            mapped.append(raw)
        elif raw in LEGACY_TOOL_MAP:
            mapped.append(LEGACY_TOOL_MAP[raw])
        else:
            unmappable.append(str(raw))
    return mapped, unmappable, bool(unmappable)


def _infer_view_spec(document_ref: str, list_ref: str, doc_type: str) -> tuple[str, str, set[str], str]:
    for val in (document_ref, list_ref, doc_type):
        if val and UNSAFE_TARGET_RE.search(val):
            invalid("仅允许定位已授权的 ERP 单据或列表，禁止传入任意网址或路径。")
    doc_id = (document_ref or "").strip()
    if doc_id:
        if not re.fullmatch(r"[A-Za-z0-9._-]{2,140}", doc_id):
            invalid("单据编号格式无效。")
        upper = doc_id.upper()
        for prefix, key in PREFIX_TO_KEY:
            if upper.startswith(prefix):
                dt, dom, roles = VIEW_SPECS[key]
                return dt, dom, roles, doc_id
        if doc_type:
            norm = doc_type.strip().lower()
            if norm in VIEW_SPECS:
                dt, dom, roles = VIEW_SPECS[norm]
                return dt, dom, roles, doc_id
        invalid("无法识别该单据类型，请指定已授权的 ERP 单据编号。")
    key = (list_ref or doc_type or "").strip().lower()
    if key in VIEW_SPECS:
        dt, dom, roles = VIEW_SPECS[key]
        return dt, dom, roles, ""
    invalid("仅支持定位已授权的报价单、采销订单、出入库单或商品库存页面。")


def invoke_d(box: Any, name: str, params: dict[str, Any], hidden: set[str]) -> dict[str, Any]:
    repo = box.repo
    store = repo.store
    read_only = bool(box.session.get("constraints", {}).get("readOnly"))
    live_perms = evaluate_effective_permissions(repo.actor, store, {"readOnly": read_only})
    permitted_set = {t["toolId"] for t in live_perms["tools"] if t["permitted"]}

    if name == "read_shortcut":
        ref = (params.get("shortcutRef") or "").strip()
        query = (params.get("query") or "").strip().lower()
        items: list[dict[str, Any]] = []
        if ref:
            rec = store.get_personal_shortcut(ref)
            if not rec:
                return _wrap(box, name, "empty", "未找到该个人快捷指令。", {"shortcuts": [], "template": None, "parameters": {}}, hidden)
            if rec["ownerOperator"] != repo.owner:
                forbidden()
            items = [rec]
        else:
            mine = store.list_personal_shortcuts(repo.owner)
            items = [
                sc for sc in mine
                if not query or query in (sc.get("title", "") + " " + sc.get("promptTemplate", "")).lower()
            ]
        out = []
        for sc in items:
            mapped, unmappable, needs_reverify = map_legacy_tools(sc.get("toolSequence") or [])
            blocked = [t for t in mapped if t not in permitted_set]
            out.append({
                "shortcutId": sc["id"],
                "title": sc["title"],
                "promptTemplate": sc["promptTemplate"],
                "toolSequence": mapped,
                "blockedTools": blocked,
                "unmappableTools": unmappable,
                "requiresReverification": bool(needs_reverify or blocked),
                "readOnlyEnforced": read_only,
                "useCount": sc.get("useCount", 0),
            })
        status = "ok" if out else "empty"
        summary = f"已读取 {len(out)} 条本人快捷指令（复用时按当前权限重新校验）" if out else "当前暂无匹配的个人快捷指令"
        return _wrap(box, name, status, summary, {
            "shortcuts": out,
            "template": out[0]["promptTemplate"] if out else "",
            "parameters": {"readOnly": read_only},
        }, hidden)

    if name == "read_procedure":
        ref = (params.get("templateRef") or "").strip()
        goal = (params.get("goal") or "").strip().lower()
        roles = set(repo.actor.get("canonicalRoles") or [])
        if ref:
            wf = store.get_evolved_workflow(ref)
            if not wf:
                return _wrap(box, name, "empty", "未找到对应的企业操作模板。", {"procedures": [], "steps": [], "version": "", "conditions": {}}, hidden)
            if wf.get("status") != "active":
                return _wrap(box, name, "unavailable", "该企业操作模板已停用或已回滚，禁止继续沿用旧版本。", {
                    "procedures": [],
                    "steps": [],
                    "version": str(wf.get("version", "")),
                    "conditions": {"status": wf.get("status"), "blockedReason": "disabled_or_rolled_back"},
                }, hidden, warnings=["模板已停用或回滚，请按当前需求重新规划。"])
            if wf.get("allowedRoles") and not roles.intersection(wf["allowedRoles"]):
                forbidden()
            matched = [wf]
        else:
            active_wfs = store.list_evolved_workflows(only_active=True)
            matched = []
            for wf in active_wfs:
                if wf.get("allowedRoles") and not roles.intersection(wf["allowedRoles"]):
                    continue
                hay = " ".join([
                    wf.get("name", ""),
                    wf.get("description", ""),
                    wf.get("samplePrompt", ""),
                    " ".join(wf.get("triggerKeywords") or []),
                ]).lower()
                if not goal or any(tok in hay for tok in re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-z0-9]+", goal) if len(tok) >= 2):
                    matched.append(wf)
        procedures = []
        warnings: list[str] = []
        for wf in matched:
            mapped, unmappable, needs_reverify = map_legacy_tools(wf.get("toolSequence") or [])
            blocked = [t for t in mapped if t not in permitted_set]
            if needs_reverify or blocked:
                warnings.append(f"模板「{wf['name']}」存在需重新核对或当前无权的步骤，不能跳过权限或确认。")
            procedures.append({
                "workflowId": wf["id"],
                "name": wf["name"],
                "version": wf["version"],
                "status": wf["status"],
                "description": wf.get("description", ""),
                "recommendedSteps": mapped,
                "blockedTools": blocked,
                "unmappableTools": unmappable,
                "requiresReverification": bool(needs_reverify or blocked),
                "conditions": {"allowedRoles": wf.get("allowedRoles", []), "advisoryOnly": True, "readOnlyEnforced": read_only},
            })
        status = "ok" if procedures else "empty"
        summary = f"找到 {len(procedures)} 个已批准启用的企业操作模板（仅推荐步骤，须重新校验权限）" if procedures else "暂无符合当前岗位与目标的已批准企业模板"
        return _wrap(box, name, status, summary, {
            "procedures": procedures,
            "steps": procedures[0]["recommendedSteps"] if procedures else [],
            "version": str(procedures[0]["version"]) if procedures else "",
            "conditions": procedures[0]["conditions"] if procedures else {},
        }, hidden, warnings=warnings)

    # open_erp_view
    doctype, domain_key, allowed_roles, doc_id = _infer_view_spec(
        params.get("documentRef", ""), params.get("listRef", ""), params.get("docType", "")
    )
    roles = set(repo.actor.get("canonicalRoles") or [])
    if not roles.intersection(allowed_roles):
        forbidden()
    if domain_key in DOC_ROLES:
        scoped_perm = evaluate_effective_permissions(repo.actor, store, {"readOnly": True}, {"docType": domain_key})
        require_tool(scoped_perm, "open_erp_view")

    active_doc = box.session.get("activeDocRef") or {}
    if active_doc.get("isDirty"):
        cur_dt = str(active_doc.get("doctype") or active_doc.get("docType") or "")
        cur_dn = str(active_doc.get("docname") or active_doc.get("docId") or "")
        if (cur_dt, cur_dn) != (doctype, doc_id):
            page_action = {
                "action": "open_erp_view",
                "targetKind": "document" if doc_id else "list",
                "doctype": doctype,
                "docname": doc_id,
                "erpRoute": ["Form", doctype, doc_id] if doc_id else ["List", doctype],
                "nativeTodoNote": "当前表单有未保存改动，请先保存或明确确认后再切换，系统未自动跳转。",
                "protectUnsaved": True,
                "status": "blocked_unsaved",
                "provesErpSuccess": False,
            }
            box.page_action = page_action
            return _wrap(
                box, name, "needs_clarification",
                "当前 ERP 表单存在未保存修改，已暂停定位以保护现场。",
                {"target": page_action, "pageAction": page_action, "feedback": "未保存表单保护生效，未执行跳转。"},
                hidden,
                warnings=["当前表单存在未保存修改，未自动跳转。"],
            )

    erp_route = ["Form", doctype, doc_id] if doc_id else ["List", doctype]
    page_action = {
        "action": "open_erp_view",
        "targetKind": "document" if doc_id else "list",
        "doctype": doctype,
        "docname": doc_id,
        "erpRoute": erp_route,
        "nativeTodoNote": "已定位至原 ERP 页面；审批、正式提交、收发货过账、付款或删除等受控操作须由有权人员在原业务入口人工办理。",
        "protectUnsaved": True,
        "status": "pending_client_ack",
        "provesErpSuccess": False,
    }
    box.page_action = page_action
    label = f"{doctype} {doc_id}".strip()
    return _wrap(
        box, name, "ok",
        f"已生成授权页面定位指令：{label}（仅定位高亮，不触发保存或提交）",
        {"target": page_action, "pageAction": page_action, "feedback": "等待前端页面执行定位并回报结果。"},
        hidden,
    )


def _wrap(box: Any, name: str, status: str, summary: str, data: dict[str, Any], hidden: set[str], warnings: list[str] | None = None) -> dict[str, Any]:
    ref = uid("result")
    result = {
        "status": status,
        "resultRef": ref,
        "source": TOOL_REGISTRY[name]["dataSource"],
        "scope": {"companyId": box.session["companyId"], "sessionId": box.sid},
        "asOf": now_iso(),
        "complete": status in ("ok", "empty"),
        "warnings": list(warnings or []),
        "nextActions": ["请先保存或确认切换表单"] if status == "needs_clarification" else [],
        "data": sanitized(data, hidden),
        "summary": summary,
    }
    box.refs[ref] = result
    box.repo.result(box.sid, box.rid, name, result)
    return result


def migration_request(text: str, session: dict[str, Any]) -> dict[str, Any] | None:
    msg = (text or "").strip()
    if not msg:
        return None
    doc_m = DOC_ID_RE.search(msg)
    doc_id = doc_m.group(1).upper() if doc_m else ""
    if L4_REQUEST_RE.search(msg):
        return {"kind": "l4_handoff", "documentRef": doc_id, "message": msg}
    sc_m = re.search(r"\b(SC-[A-Za-z0-9-]+)\b", msg, re.I)
    if sc_m or re.search(r"(个人快捷指令|我的快捷指令|复用快捷指令|查看快捷指令)", msg):
        return {"kind": "read_shortcut", "shortcutRef": sc_m.group(1).upper() if sc_m else "", "query": msg}
    wf_m = re.search(r"\b(EVW-[A-Za-z0-9-]+)\b", msg, re.I)
    if wf_m or re.search(r"(企业操作模板|已批准模板|自进化模板|企业流程模板)", msg):
        return {"kind": "read_procedure", "templateRef": wf_m.group(1).upper() if wf_m else "", "goal": msg}
    if re.search(r"(定位到|打开.*(?:页面|表单|列表)|前往.*(?:单据|页面|列表)|跳转.*(?:单据|页面|列表))", msg):
        list_ref = ""
        for k in ("报价单", "销售订单", "采购订单", "销售出库单", "采购入库单", "商品", "库存"):
            if k in msg:
                list_ref = k
                break
        if doc_id or list_ref or re.search(r"https?://|javascript:|file:", msg, re.I):
            url_m = re.search(r"((?:https?://|javascript:|file:)[^\s，。,；;]+)", msg, re.I)
            return {
                "kind": "open_erp_view",
                "documentRef": url_m.group(1) if url_m else doc_id,
                "listRef": "" if (doc_id or url_m) else list_ref,
            }
    return None


def deliver_d(runner: Any) -> None:
    req = runner.box.migration
    kind = req["kind"]
    if kind == "l4_handoff":
        doc_id = req.get("documentRef") or ""
        active = runner.box.session.get("activeDocRef") or {}
        target_doc = doc_id or active.get("docId") or active.get("docname") or ""
        if target_doc:
            res = runner.tool("open_erp_view", {"documentRef": target_doc})
            if res["status"] == "needs_clarification":
                return runner.finish(
                    "审批、正式提交、过账、付款、删除和权限变更属于受控业务操作，Agent 不会自动执行。"
                    "且当前表单存在未保存改动，已暂停跳转保护现场，请先处理当前表单后再前往原单办理。",
                    "awaiting_clarification",
                )
            return runner.finish(
                f"审批、正式提交、收发货过账、付款、删除、外发和权限变更均属于受控 L4 业务操作，不通过对话自动执行。"
                f"已为您定位原单 {target_doc}，请点击「前往原 ERP 页面办理」由有权人员在原生流程完成审批或提交。",
                "completed",
            )
        return runner.finish(
            "审批、正式提交、收发货过账、付款、删除、外发和权限变更均属于受控 L4 业务操作，不向模型开放执行工具。"
            "请提供单据编号以定位原单，或直接前往原 ERP 业务入口由有权人员办理。",
            "completed",
        )

    if kind == "read_shortcut":
        res = runner.tool("read_shortcut", {"shortcutRef": req.get("shortcutRef", ""), "query": "" if req.get("shortcutRef") else req.get("query", "")})
        items = res["data"].get("shortcuts") or []
        if not items:
            return runner.finish("未找到匹配的本人个人快捷指令。", "completed")
        lines = [
            f"- {s['title']}（{s['shortcutId']}）：{s['promptTemplate']}"
            + ("【部分步骤当前受限，须按当前权限重新核对】" if s["requiresReverification"] else "")
            for s in items[:8]
        ]
        return runner.finish("已读取本人个人快捷指令（复用时严格遵守当前权限与只读约束）：\n" + "\n".join(lines), "completed")

    if kind == "read_procedure":
        res = runner.tool("read_procedure", {"templateRef": req.get("templateRef", ""), "goal": "" if req.get("templateRef") else req.get("goal", "")})
        if res["status"] == "unavailable":
            return runner.finish(res["summary"], "partial")
        procs = res["data"].get("procedures") or []
        if not procs:
            return runner.finish("当前没有匹配且处于启用状态的已批准企业操作模板。", "completed")
        lines = [
            f"- {p['name']}（v{p['version']}，{p['workflowId']}）：推荐步骤 {' → '.join(p['recommendedSteps']) or '待核对'}"
            + ("【含需重新核对或无权步骤】" if p["requiresReverification"] else "")
            for p in procs[:8]
        ]
        return runner.finish("已读取已批准启用的企业操作模板（仅推荐步骤，不跳过权限与人工确认）：\n" + "\n".join(lines), "completed")

    # open_erp_view
    res = runner.tool("open_erp_view", {"documentRef": req.get("documentRef", ""), "listRef": req.get("listRef", "")})
    if res["status"] == "needs_clarification":
        return runner.finish(res["summary"], "awaiting_clarification")
    return runner.finish(res["summary"] + "。如需审批或提交，请在原 ERP 页面办理。", "completed")


def record_page_feedback(repo: Any, run_id: str, body: dict[str, Any]) -> dict[str, Any]:
    from . import runtime

    if not isinstance(body, dict):
        invalid("页面回执格式无效。")
    status = str(body.get("status") or "").strip().lower()
    if status not in ("navigated", "blocked_unsaved", "human_takeover", "failed"):
        invalid("不支持的页面回执状态。")
    action = str(body.get("action") or "open_erp_view").strip()
    if action not in ("open_erp_view", "highlight", "human_takeover", "visual_plan"):
        invalid("不支持的页面操作类型。")
    call_id = str(body.get("callId") or "").strip() or None
    detail = sanitized(str(body.get("detail") or "").strip()[:300])

    repo.run(run_id)
    with repo.store._connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT detail_json FROM agent_runs WHERE run_id=?", (run_id,)).fetchone()
        if not row:
            raise ErpAdapterError(404, "RUN_NOT_FOUND", "运行记录不存在。")
        run = json.loads(row[0])
        if run.get("operator") != repo.owner:
            forbidden()
        label_map = {
            "navigated": "ERP 页面已定位打开（未自动保存或提交）",
            "blocked_unsaved": "检测到未保存表单，已保护现场未跳转",
            "human_takeover": "用户已人工接管页面操作",
            "failed": "ERP 页面定位未完成",
        }
        payload = {
            "action": action,
            "status": status,
            "label": label_map[status],
            "detail": detail or label_map[status],
            "provesErpSuccess": False,
        }
        evt = runtime._append(conn, run, "page_action", payload, parent=call_id)
    return {"recorded": True, "event": evt}


def _tokens_for_match(text: str) -> set[str]:
    norm = (text or "").lower()
    words = set(re.findall(r"[a-z0-9_-]{2,}", norm))
    for seg in re.findall(r"[\u4e00-\u9fff]{2,}", norm):
        words.add(seg)
        for i in range(len(seg) - 1):
            words.add(seg[i : i + 2])
    return words


def save_session_memory(repo: Any, session_id: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    """Save a verified session workflow into owner-isolated personal operational memory."""
    payload = body if isinstance(body, dict) else {}
    sess = repo.get(session_id)
    runs = sess.get("runs") or []
    target_run_id = str(payload.get("runId") or "").strip()
    target_run = None
    if target_run_id:
        target_run = next((r for r in runs if r.get("runId") == target_run_id), None)
        if not target_run:
            invalid("指定的运行记录不属于当前会话。")
    elif runs:
        target_run = next((r for r in reversed(runs) if r.get("status") in ("completed", "partial")), runs[-1])

    tool_seq: list[str] = []
    source_runs = [target_run] if target_run else list(runs)
    for run in source_runs:
        for res in run.get("results") or []:
            tid = res.get("toolId")
            if tid in TOOL_REGISTRY and TOOL_REGISTRY[tid]["riskLevel"] != "L4" and res.get("status") not in ("forbidden",):
                if tid not in tool_seq:
                    tool_seq.append(tid)

    raw_title = str(payload.get("title") or "").strip()
    raw_prompt = str(payload.get("promptTemplate") or "").strip()
    if not raw_prompt:
        if target_run and target_run.get("message"):
            raw_prompt = str(target_run["message"]).strip()
        else:
            user_msgs = [m.get("content", "") for m in sess.get("messages") or [] if m.get("role") == "user" and m.get("content")]
            raw_prompt = str(user_msgs[0]).strip() if user_msgs else str(sess.get("title") or "").strip()
    if not raw_prompt:
        invalid("当前会话暂无可保存的操作内容。")
    title = (raw_title or str(sess.get("title") or raw_prompt).strip())[:60]
    prompt_template = raw_prompt[:1000]

    attachments = sess.get("attachments") or []
    formats = sorted({str(a.get("format") or "") for a in attachments if a.get("format")})
    mem_id = f"SC-MEM-{uid('m').split('_')[-1][:8].upper()}"
    saved = repo.store.save_personal_shortcut({
        "id": mem_id,
        "ownerOperator": repo.owner,
        "title": title,
        "promptTemplate": prompt_template,
        "toolSequence": tool_seq,
        "planTemplate": {
            "sourceSessionId": session_id,
            "sourceRunId": target_run.get("runId") if target_run else "",
            "fileTypes": formats,
            "readOnly": bool((sess.get("constraints") or {}).get("readOnly")),
            "kind": "agent_operational_memory",
        },
        "useCount": 0,
    })
    repo.store.record_audit(
        repo.owner,
        repo.actor["role"],
        "agent_memory_saved",
        "AgentSession",
        session_id,
        "OK",
        {"memoryId": saved["id"], "toolCount": len(tool_seq)},
    )
    return {
        "memoryId": saved["id"],
        "title": saved["title"],
        "promptTemplate": saved["promptTemplate"],
        "toolSequence": saved["toolSequence"],
        "useCount": saved["useCount"],
        "createdAt": saved["createdAt"],
    }


def list_memories(repo: Any) -> dict[str, Any]:
    """Return owner-isolated personal memories, active approved enterprise procedures, and built-in workflow guides."""
    from . import knowledge

    live_perms = evaluate_effective_permissions(repo.actor, repo.store, {"readOnly": False})
    permitted_set = {t["toolId"] for t in live_perms["tools"] if t["permitted"]}
    roles = set(repo.actor.get("canonicalRoles") or [])

    personal = []
    for sc in repo.store.list_personal_shortcuts(repo.owner):
        mapped, unmappable, _ = map_legacy_tools(sc.get("toolSequence") or [])
        blocked = [t for t in mapped if t not in permitted_set]
        personal.append({
            "memoryId": sc["id"],
            "title": sc["title"],
            "promptTemplate": sc["promptTemplate"],
            "toolSequence": [t for t in mapped if t in permitted_set],
            "blockedTools": blocked,
            "unmappableTools": unmappable,
            "useCount": sc.get("useCount", 0),
            "createdAt": sc.get("createdAt", ""),
        })

    enterprise = []
    for wf in repo.store.list_evolved_workflows(only_active=True):
        if wf.get("allowedRoles") and not roles.intersection(wf["allowedRoles"]):
            continue
        mapped, unmappable, _ = map_legacy_tools(wf.get("toolSequence") or [])
        blocked = [t for t in mapped if t not in permitted_set]
        enterprise.append({
            "workflowId": wf["id"],
            "name": wf["name"],
            "version": wf["version"],
            "description": wf.get("description", ""),
            "toolSequence": [t for t in mapped if t in permitted_set],
            "blockedTools": blocked,
            "unmappableTools": unmappable,
        })

    builtin = []
    for proc in knowledge.builtin_procedures_for(roles):
        allowed_steps = [t for t in proc["toolSequence"] if t in permitted_set]
        if allowed_steps:
            builtin.append({
                "docId": proc["docId"],
                "title": proc["title"],
                "domain": proc["domain"],
                "version": proc["version"],
                "toolSequence": allowed_steps,
                "fileTypes": proc["fileTypes"],
            })

    return {"personal": personal, "enterprise": enterprise, "builtinProcedures": builtin}


def match_memories_for_run(
    repo: Any,
    message: str,
    *,
    has_attachment: bool = False,
    read_only: bool = False,
) -> list[dict[str, Any]]:
    """Match authorized personal memories, approved enterprise procedures, and built-in workflow guides for a run."""
    from . import knowledge

    msg_tokens = _tokens_for_match(message)
    if not msg_tokens and not has_attachment:
        return []
    live_perms = evaluate_effective_permissions(repo.actor, repo.store, {"readOnly": read_only})
    permitted_set = {
        t["toolId"]
        for t in live_perms["tools"]
        if t["enabledInBatch"] and t["permitted"] and not t["requireExtraConfirm"]
    }
    roles = set(repo.actor.get("canonicalRoles") or [])
    scored: list[tuple[int, int, dict[str, Any]]] = []

    # 1. Owner-isolated personal operational memories (highest priority)
    for sc in repo.store.list_personal_shortcuts(repo.owner):
        hay_tokens = _tokens_for_match(f"{sc.get('title', '')} {sc.get('promptTemplate', '')}")
        overlap = len(msg_tokens & hay_tokens)
        if overlap < 2:
            continue
        mapped, _, _ = map_legacy_tools(sc.get("toolSequence") or [])
        allowed_steps = [t for t in mapped if t in permitted_set]
        if not allowed_steps:
            continue
        scored.append((3, overlap, {
            "source": "personal_memory",
            "id": sc["id"],
            "title": sc["title"],
            "steps": allowed_steps,
            "guidance": f"用户已验证并保存的个人操作记忆：{sc['promptTemplate'][:180]}",
            "fileTypes": list((sc.get("planTemplate") or {}).get("fileTypes") or []),
            "requiresConfirmationForWrites": True,
        }))

    # 2. Active approved enterprise procedures allowed for current user's roles
    for wf in repo.store.list_evolved_workflows(only_active=True):
        if wf.get("allowedRoles") and not roles.intersection(wf["allowedRoles"]):
            continue
        hay_tokens = _tokens_for_match(
            " ".join([wf.get("name", ""), wf.get("description", ""), wf.get("samplePrompt", ""), " ".join(wf.get("triggerKeywords") or [])])
        )
        overlap = len(msg_tokens & hay_tokens)
        if overlap < 2:
            continue
        mapped, _, _ = map_legacy_tools(wf.get("toolSequence") or [])
        allowed_steps = [t for t in mapped if t in permitted_set]
        if not allowed_steps:
            continue
        scored.append((2, overlap, {
            "source": "enterprise_procedure",
            "id": wf["id"],
            "title": wf["name"],
            "steps": allowed_steps,
            "guidance": wf.get("description") or wf.get("samplePrompt", "")[:180],
            "fileTypes": [],
            "requiresConfirmationForWrites": True,
        }))

    # 3. Built-in workflow procedures (former fixed workflows internalized as guidance)
    for proc in knowledge.builtin_procedures_for(roles):
        kw_hits = sum(1 for kw in proc["keywords"] if kw.lower() in (message or "").lower())
        overlap = len(msg_tokens & _tokens_for_match(proc["title"] + " " + proc["guidance"]))
        score = kw_hits * 2 + overlap
        if score < 2:
            continue
        allowed_steps = [t for t in proc["toolSequence"] if t in permitted_set]
        if not allowed_steps:
            continue
        scored.append((1, score, {
            "source": "builtin_procedure",
            "id": proc["docId"],
            "title": proc["title"],
            "steps": allowed_steps,
            "guidance": proc["guidance"][:220],
            "fileTypes": proc["fileTypes"],
            "requiresConfirmationForWrites": True,
        }))

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [item[2] for item in scored[:3]]
