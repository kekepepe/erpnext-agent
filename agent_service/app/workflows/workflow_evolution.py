"""v2-Batch 5 L3 Weekly Sunday High-Threshold Self-Evolution Engine & Boss Approval Workshop.

Core design principles (aligned with V2_SCOPE.md):
1. High-threshold weekly Sunday reflection (default: 30d window + active in last 7d +
   (>= 5 successes OR >= 2 distinct users with >= 3 successes) + tool sequence consistency >= 70%
   + positive execution rate >= 80%).
2. Empty-week silent rule: if no cluster meets the high threshold, write a quiet read-only
   reflection report (`silentWeek=True`, `proposalsGenerated=0`) and generate ZERO candidate noise.
3. Mandatory Boss Approval Gate: candidates NEVER auto-promote; only boss/manager roles can
   Approve (promote to active L1 workflow), Reject (add to ignored cluster pool so it never nags
   again), Disable/Enable, or Rollback.
4. Sandbox static verification: every distilled step MUST belong to GOVERNED_TOOLS whitelist.
"""

from __future__ import annotations

import re
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from ..erp.port import ErpAdapterError
from ..auth import actor_roles, get_current_actor_context
from ..agent.permissions import is_permitted
from ..erp.synthetic import normalize_role
from ..llm.gateway import BYOKGateway, LLMGatewayError, parse_json_object_from_text
from ..security import SecretVault
from ..storage import AgentStore, utc_now_iso
from .dynamic_planner import (
    ALL_OPERATIONAL_ROLES,
    GOVERNED_TOOLS,
    _enrich_plan_with_permissions,
    _synthesize_plan_deterministically,
)

BOSS_APPROVAL_ROLES = {
    "R1业务负责人",
    "R1销售经理",
    "R1采购经理",
    "System Manager",
}

CLUSTER_META: dict[str, dict[str, Any]] = {
    "query_orders+export_xlsx": {
        "title": "高频单据筛选与 Excel 报表导出",
        "description": "按客户、金额阈值或状态自动筛选报价单/采销订单，按金额排序并一键导出标准 Excel 报表。",
        "keywords": ["报价单", "销售单", "采购单", "订单", "导出", "excel", "表格", "金额", "倒序", "报表"],
    },
    "query_orders": {
        "title": "高频单据组合筛选与排行",
        "description": "按客户、单据状态与金额条件组合筛选报价与采销单据并排序展示。",
        "keywords": ["报价单", "销售单", "采购单", "订单", "筛选", "排序", "金额", "客户"],
    },
    "query_inventory+export_xlsx": {
        "title": "高频库存盘点筛选与 Excel 导出",
        "description": "按 ABC 分类或安全库存阈值筛选现存量，并自动导出标准盘点 Excel 表格。",
        "keywords": ["库存", "商品", "盘点", "a类", "b类", "热销", "导出", "excel", "表格", "现存"],
    },
    "query_inventory": {
        "title": "高频实时库存组合查询",
        "description": "按 ABC 分类与库存阈值实时查询并排序展示商品库存。",
        "keywords": ["库存", "商品", "a类", "b类", "热销", "现存", "排序"],
    },
    "query_backorders+export_xlsx": {
        "title": "高频欠货台账统计与 Excel 导出",
        "description": "汇总当前开放欠货记录并一键导出欠货跟进清单 Excel。",
        "keywords": ["欠货", "未发", "补发", "清单", "导出", "excel", "统计"],
    },
    "query_backorders": {
        "title": "高频欠货台账快速统计",
        "description": "按客户筛选并汇总开放欠货补发记录。",
        "keywords": ["欠货", "未发", "补发", "统计", "台账"],
    },
    "restock_po_write": {
        "title": "低库存筛选与批量补货采购起草",
        "description": "先筛选低于阈值的缺口库存，再按权限草拟补货采购单草稿（提交前强制人工确认）。",
        "keywords": ["低库存", "批量补货", "自动下采购", "补货采购", "补货单"],
    },
}


def _require_boss_role(role: str) -> str:
    norm = normalize_role(role)
    if not actor_roles(role).intersection(BOSS_APPROVAL_ROLES):
        raise ErpAdapterError(
            403,
            "BOSS_APPROVAL_REQUIRED",
            f"当前角色「{norm}」无权审批或变更企业级自进化工作流，仅老板/经理角色可执行此操作。",
        )
    return norm


def _parse_iso(ts: str) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _extract_keywords_from_prompts(cluster_key: str, prompts: list[str]) -> list[str]:
    base = list((CLUSTER_META.get(cluster_key) or {}).get("keywords") or [])
    token_counts: Counter[str] = Counter()
    for p in prompts:
        for tok in re.findall(r"[A-Za-z0-9]+|[\u4e00-\u9fff]{2,4}", p or ""):
            low = tok.lower()
            if low in ("帮我", "把所有", "一下", "我们", "进行", "然后", "出来", "整理"):
                continue
            token_counts[low] += 1
    for tok, cnt in token_counts.most_common(6):
        if cnt >= 2 and tok not in base:
            base.append(tok)
    return base[:10]


def _sandbox_validate_tools(tool_seq: list[str]) -> dict[str, Any]:
    from ..agent.registry import LEGACY_TOOL_MAP, TOOL_REGISTRY

    invalid = [t for t in tool_seq if t not in GOVERNED_TOOLS]
    if not tool_seq or invalid:
        return {
            "passed": False,
            "invalidTools": invalid,
            "allowedRoles": [],
            "requiresConfirm": True,
            "notes": f"发现非白名单工具或空工具链：{invalid or '空序列'}",
        }
    allowed = set(ALL_OPERATIONAL_ROLES)
    has_write = False
    mapped_v21: list[str] = []
    unmappable: list[str] = []
    for t in tool_seq:
        spec = GOVERNED_TOOLS[t]
        allowed &= set(spec["allowedRoles"])
        if spec["riskLevel"] == "write":
            has_write = True
        target = LEGACY_TOOL_MAP.get(t, t)
        if target in TOOL_REGISTRY:
            mapped_v21.append(target)
        else:
            unmappable.append(t)
    return {
        "passed": True,
        "invalidTools": [],
        "allowedRoles": sorted(allowed),
        "requiresConfirm": True,
        "hasWriteStep": has_write,
        "mappedV21Tools": mapped_v21,
        "unmappableTools": unmappable,
        "requiresReverification": bool(unmappable),
        "notes": (
            "沙盒白名单校验通过；包含写步骤，上线后仍强制执行前人工确认与实时 RBAC 权限校验。"
            if has_write
            else "沙盒白名单校验通过；全部为受控只读/导出工具，无直连数据库风险。"
        ),
    }


def _try_llm_refine_candidate(
    *,
    cluster_key: str,
    prompts: list[str],
    tool_seq: list[str],
    default_title: str,
    default_desc: str,
    store: AgentStore,
    vault: SecretVault | None,
    gateway: BYOKGateway | None,
) -> tuple[str, str]:
    if not vault or not gateway:
        return default_title, default_desc
    provider = store.get_active_provider()
    if not provider:
        return default_title, default_desc
    try:
        api_key = vault.decrypt(provider["encryptedApiKey"])
        raw = gateway.complete_json(
            provider=provider,
            api_key=api_key,
            system_prompt=(
                "你是企业 ERP 工作流架构师。请根据员工重复执行的高频操作样本，提炼一个简明中文工作流标题和一句功能说明。"
                '仅输出 JSON：{"title": "不超过18字中文标题", "description": "不超过60字中文说明"}。'
            ),
            user_prompt=f"聚类标识：{cluster_key}\n工具链：{tool_seq}\n代表指令：{prompts[:5]}",
            timeout=6.0,
        )
        obj = parse_json_object_from_text(raw)
        title = str(obj.get("title") or "").strip()
        desc = str(obj.get("description") or "").strip()
        return (title[:24] if title else default_title), (desc[:120] if desc else default_desc)
    except (LLMGatewayError, ValueError, KeyError, TypeError):
        return default_title, default_desc


def run_weekly_reflection_flow(
    *,
    trigger_mode: str = "manual",
    operator: str,
    role: str,
    store: AgentStore,
    vault: SecretVault | None = None,
    gateway: BYOKGateway | None = None,
    reference_time: datetime | None = None,
) -> dict[str, Any]:
    """Run the weekly Sunday high-threshold self-evolution reflection job.

    - Evaluates traces in the configured lookback window (default 30d).
    - Requires activity in the past `activeRecentDays` (default 7d) so stale patterns don't resurface.
    - Requires high threshold:
        total_count >= minOccurrences
        OR (distinct_users >= minDistinctUsers AND total_count >= minMultiUserOccurrences)
      AND dominant tool sequence consistency >= minConsistency
      AND positive feedback rate >= minPositiveRate.
    - Empty-week silent rule: if zero clusters pass, creates ZERO candidates and logs a quiet report.
    """
    cfg = store.get_evolution_config()
    now_dt = (reference_time or datetime.now(timezone.utc)).astimezone(timezone.utc)
    lookback_start = now_dt - timedelta(days=cfg["lookbackDays"])
    recent_start = now_dt - timedelta(days=cfg["activeRecentDays"])

    all_traces = store.list_execution_traces(limit=1000)
    window_traces: list[dict[str, Any]] = []
    for tr in all_traces:
        dt = _parse_iso(tr.get("createdAt", ""))
        if dt and dt >= lookback_start:
            window_traces.append(tr)

    ignored_keys = {x["clusterKey"] for x in store.list_ignored_clusters()}
    pending_keys = {c["clusterKey"] for c in store.list_workflow_candidates(status="pending_boss", limit=200)}
    active_evolved_keys = {w["clusterKey"] for w in store.list_evolved_workflows(only_active=True)}

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for tr in window_traces:
        ck = (tr.get("clusterKey") or "").strip()
        if not ck or ck in ("adhoc", "vague_clarification"):
            continue
        grouped[ck].append(tr)

    report_id = f"REF-{uuid.uuid4().hex[:8].upper()}"
    created_candidates: list[dict[str, Any]] = []
    evaluated_details: list[dict[str, Any]] = []

    for cluster_key, traces in grouped.items():
        if cluster_key in ignored_keys:
            evaluated_details.append({"clusterKey": cluster_key, "decision": "skipped_ignored", "count": len(traces)})
            continue
        if cluster_key in pending_keys:
            evaluated_details.append({"clusterKey": cluster_key, "decision": "skipped_pending_exists", "count": len(traces)})
            continue
        if cluster_key in active_evolved_keys:
            evaluated_details.append({"clusterKey": cluster_key, "decision": "skipped_already_active", "count": len(traces)})
            continue

        total_count = len(traces)
        recent_count = sum(
            1 for t in traces if (_parse_iso(t.get("createdAt", "")) or lookback_start) >= recent_start
        )
        distinct_users = sorted({t.get("operator", "") for t in traces if t.get("operator")})
        positive_count = sum(1 for t in traces if t.get("positiveFeedback", True))
        positive_rate = round(positive_count / total_count, 3) if total_count else 0.0

        seq_counter: Counter[tuple[str, ...]] = Counter(
            tuple(t.get("toolSequence") or []) for t in traces if t.get("toolSequence")
        )
        if not seq_counter:
            evaluated_details.append({"clusterKey": cluster_key, "decision": "rejected_empty_tools", "count": total_count})
            continue
        dominant_tuple, dominant_count = seq_counter.most_common(1)[0]
        dominant_seq = list(dominant_tuple)
        consistency_rate = round(dominant_count / total_count, 3)

        meets_frequency = total_count >= cfg["minOccurrences"] or (
            len(distinct_users) >= cfg["minDistinctUsers"] and total_count >= cfg["minMultiUserOccurrences"]
        )
        meets_recent = recent_count >= 1
        meets_quality = consistency_rate >= cfg["minConsistency"] and positive_rate >= cfg["minPositiveRate"]

        if not (meets_frequency and meets_recent and meets_quality):
            reasons: list[str] = []
            if not meets_recent:
                reasons.append(f"近{cfg['activeRecentDays']}天无活跃")
            if not meets_frequency:
                reasons.append(
                    f"频次未达高阈值（当前 {total_count} 次/{len(distinct_users)} 人，需 ≥{cfg['minOccurrences']} 次或 ≥{cfg['minDistinctUsers']} 人且 ≥{cfg['minMultiUserOccurrences']} 次）"
                )
            if consistency_rate < cfg["minConsistency"]:
                reasons.append(f"工具链一致率 {int(consistency_rate*100)}% 低于 {int(cfg['minConsistency']*100)}%")
            if positive_rate < cfg["minPositiveRate"]:
                reasons.append(f"正反馈率 {int(positive_rate*100)}% 低于 {int(cfg['minPositiveRate']*100)}%")
            evaluated_details.append(
                {
                    "clusterKey": cluster_key,
                    "decision": "below_threshold",
                    "count": total_count,
                    "recentCount": recent_count,
                    "distinctUsers": len(distinct_users),
                    "consistencyRate": consistency_rate,
                    "positiveRate": positive_rate,
                    "reasons": reasons,
                }
            )
            continue

        sandbox_check = _sandbox_validate_tools(dominant_seq)
        if not sandbox_check["passed"]:
            evaluated_details.append(
                {
                    "clusterKey": cluster_key,
                    "decision": "sandbox_blocked",
                    "count": total_count,
                    "reason": sandbox_check["notes"],
                }
            )
            continue

        sample_prompt = {
            "query_inventory": "整理商品库存", "query_orders": "按金额整理订单", "query_backorders": "整理欠货台账",
        }.get(cluster_key.split("+")[0], "整理业务数据") + ("并导出Excel" if "export_xlsx" in cluster_key else "")
        prompts = [sample_prompt]
        meta = CLUSTER_META.get(cluster_key) or {}
        default_title = meta.get("title") or (traces[0].get("slots", {}).get("title") or f"高频组合工作流 · {cluster_key}")
        default_desc = meta.get("description") or f"由近 {cfg['lookbackDays']} 天 {total_count} 次成功轨迹提炼，覆盖工具：{' → '.join(dominant_seq)}。"
        title, desc = _try_llm_refine_candidate(
            cluster_key=cluster_key,
            prompts=prompts,
            tool_seq=dominant_seq,
            default_title=default_title,
            default_desc=default_desc,
            store=store,
            vault=vault,
            gateway=gateway,
        )

        # Pick step templates from the latest trace matching the dominant tool sequence
        step_templates: list[dict[str, Any]] = []
        for tr in traces:
            if list(tr.get("toolSequence") or []) == dominant_seq:
                raw_steps = (tr.get("slots") or {}).get("steps") or []
                for idx, st in enumerate(raw_steps, start=1):
                    tname = st.get("tool", "")
                    step_templates.append(
                        {
                            "stepNo": idx,
                            "tool": tname,
                            "title": (GOVERNED_TOOLS.get(tname) or {}).get("label", tname),
                            "params": {},
                        }
                    )
                break
        if not step_templates:
            step_templates = [
                {
                    "stepNo": idx,
                    "tool": tname,
                    "title": (GOVERNED_TOOLS.get(tname) or {}).get("label", tname),
                    "params": {},
                }
                for idx, tname in enumerate(dominant_seq, start=1)
            ]

        keywords = _extract_keywords_from_prompts(cluster_key, prompts)
        est_minutes = max(5, round(recent_count * len(dominant_seq) * 2.5))

        cand = store.save_workflow_candidate(
            {
                "id": f"WFC-{uuid.uuid4().hex[:8].upper()}",
                "clusterKey": cluster_key,
                "title": title,
                "description": desc,
                "triggerKeywords": keywords,
                "samplePrompt": sample_prompt,
                "toolSequence": dominant_seq,
                "stepTemplates": step_templates,
                "evidence": {
                    "occurrences30d": total_count,
                    "occurrences7d": recent_count,
                    "distinctUsers": len(distinct_users),
                    "userList": distinct_users,
                    "consistencyRate": consistency_rate,
                    "positiveRate": positive_rate,
                    "estimatedWeeklyMinutesSaved": est_minutes,
                    "samplePrompts": prompts[:5],
                },
                "sandboxCheck": sandbox_check,
                "status": "pending_boss",
                "reportId": report_id,
            }
        )
        created_candidates.append(cand)
        evaluated_details.append(
            {
                "clusterKey": cluster_key,
                "decision": "candidate_generated",
                "candidateId": cand["id"],
                "count": total_count,
                "distinctUsers": len(distinct_users),
            }
        )

    silent_week = len(created_candidates) == 0
    if silent_week:
        summary = (
            f"本周周日高阈值复盘完成（扫描近 {cfg['lookbackDays']} 天 {len(window_traces)} 条轨迹、"
            f"{len(grouped)} 个需求簇）：未发现达到高阈值的新高频需求，保持空周静默，不生成候选工作流，不打扰老板。"
        )
    else:
        summary = (
            f"本周周日高阈值复盘完成（扫描 {len(window_traces)} 条轨迹）："
            f"发现 {len(created_candidates)} 项达到高阈值的高频刚需，已生成候选工作流提案送老板审批工坊。"
        )

    report = store.save_reflection_report(
        {
            "id": report_id,
            "triggerMode": trigger_mode,
            "windowStart": lookback_start.replace(microsecond=0).isoformat(),
            "windowEnd": now_dt.replace(microsecond=0).isoformat(),
            "tracesScanned": len(window_traces),
            "clustersEvaluated": len(grouped),
            "proposalsGenerated": len(created_candidates),
            "silentWeek": silent_week,
            "summary": summary,
            "details": {"clusters": evaluated_details, "thresholds": cfg},
            "triggeredBy": operator,
        }
    )

    store.record_audit(
        operator=operator,
        role=role,
        action="run_weekly_reflection",
        target_type="ReflectionReport",
        target_id=report_id,
        status="OK",
        detail={
            "triggerMode": trigger_mode,
            "tracesScanned": len(window_traces),
            "proposalsGenerated": len(created_candidates),
            "silentWeek": silent_week,
        },
    )

    return {
        "report": report,
        "generatedCandidates": created_candidates,
        "silentWeek": silent_week,
    }


def approve_workflow_candidate_flow(
    *,
    candidate_id: str,
    name_override: str = "",
    description_override: str = "",
    review_note: str = "",
    operator: str,
    role: str,
    store: AgentStore,
) -> dict[str, Any]:
    """Boss approves a candidate workflow -> promotes into active L1 evolved workflow."""
    norm_role = _require_boss_role(role)
    cand = store.get_workflow_candidate(candidate_id)
    if not cand:
        raise ErpAdapterError(404, "CANDIDATE_NOT_FOUND", f"找不到候选工作流：{candidate_id}")
    if cand["status"] != "pending_boss":
        raise ErpAdapterError(409, "CANDIDATE_ALREADY_REVIEWED", f"该候选工作流当前状态为 {cand['status']}，不可重复审批。")

    sandbox = _sandbox_validate_tools(cand["toolSequence"])
    if not sandbox["passed"]:
        raise ErpAdapterError(422, "SANDBOX_VALIDATION_FAILED", sandbox["notes"])

    safe_slug = re.sub(r"[^a-z0-9_]+", "_", cand["clusterKey"].lower()).strip("_") or "custom"
    wf_id = f"wf.evolved.{safe_slug}"
    existing = store.get_evolved_workflow(wf_id) or store.get_evolved_workflow(cand["clusterKey"])

    prev_versions: list[dict[str, Any]] = []
    next_version = 1
    hit_count = 0
    if existing:
        wf_id = existing["id"]
        hit_count = existing["hitCount"]
        prev_versions = list(existing.get("previousVersions") or [])
        prev_versions.append(
            {
                "version": existing["version"],
                "name": existing["name"],
                "description": existing["description"],
                "triggerKeywords": existing["triggerKeywords"],
                "samplePrompt": existing["samplePrompt"],
                "toolSequence": existing["toolSequence"],
                "stepTemplates": existing["stepTemplates"],
                "allowedRoles": existing["allowedRoles"],
                "archivedAt": utc_now_iso(),
            }
        )
        next_version = int(existing["version"]) + 1

    now = utc_now_iso()
    evolved = store.save_evolved_workflow(
        {
            "id": wf_id,
            "clusterKey": cand["clusterKey"],
            "name": (name_override or cand["title"]).strip(),
            "category": "自进化工作流",
            "description": (description_override or cand["description"]).strip(),
            "triggerKeywords": cand["triggerKeywords"],
            "samplePrompt": cand["samplePrompt"],
            "toolSequence": cand["toolSequence"],
            "stepTemplates": cand["stepTemplates"],
            "allowedRoles": sandbox["allowedRoles"],
            "version": next_version,
            "previousVersions": prev_versions[-5:],
            "status": "active",
            "hitCount": hit_count,
            "approvedBy": operator,
            "approvedAt": now,
        }
    )

    updated_cand = store.save_workflow_candidate(
        {
            **cand,
            "status": "approved",
            "reviewNote": review_note or "老板已批准转正上线为内置 L1 工作流",
            "reviewedBy": operator,
            "reviewedAt": now,
            "promotedWorkflowId": wf_id,
        }
    )

    store.record_audit(
        operator=operator,
        role=norm_role,
        action="approve_workflow_candidate",
        target_type="EvolvedWorkflow",
        target_id=wf_id,
        status="OK",
        detail={"candidateId": candidate_id, "version": next_version},
    )
    return {"candidate": updated_cand, "workflow": evolved}


def reject_workflow_candidate_flow(
    *,
    candidate_id: str,
    reason: str = "",
    operator: str,
    role: str,
    store: AgentStore,
) -> dict[str, Any]:
    """Boss rejects a candidate -> adds its clusterKey to ignored pool so Sunday job stops nagging."""
    norm_role = _require_boss_role(role)
    cand = store.get_workflow_candidate(candidate_id)
    if not cand:
        raise ErpAdapterError(404, "CANDIDATE_NOT_FOUND", f"找不到候选工作流：{candidate_id}")
    if cand["status"] != "pending_boss":
        raise ErpAdapterError(409, "CANDIDATE_ALREADY_REVIEWED", f"该候选工作流已处理（状态：{cand['status']}）。")

    now = utc_now_iso()
    clean_reason = (reason or "非公司长期通用需求，员工个人用快捷指令即可").strip()
    updated_cand = store.save_workflow_candidate(
        {
            **cand,
            "status": "rejected",
            "reviewNote": clean_reason,
            "reviewedBy": operator,
            "reviewedAt": now,
        }
    )
    ignored = store.add_ignored_cluster(cand["clusterKey"], reason=clean_reason, operator=operator)
    store.record_audit(
        operator=operator,
        role=norm_role,
        action="reject_workflow_candidate",
        target_type="WorkflowCandidate",
        target_id=candidate_id,
        status="OK",
        detail={"clusterKey": cand["clusterKey"], "reason": clean_reason},
    )
    return {"candidate": updated_cand, "ignoredCluster": ignored}


def toggle_evolved_workflow_flow(
    *,
    workflow_id: str,
    status: str,
    operator: str,
    role: str,
    store: AgentStore,
) -> dict[str, Any]:
    norm_role = _require_boss_role(role)
    if status not in ("active", "disabled"):
        raise ErpAdapterError(400, "INVALID_STATUS", "工作流状态仅支持 active 或 disabled。")
    wf = store.get_evolved_workflow(workflow_id)
    if not wf:
        raise ErpAdapterError(404, "WORKFLOW_NOT_FOUND", f"找不到自进化工作流：{workflow_id}")
    updated = store.save_evolved_workflow({**wf, "status": status})
    store.record_audit(
        operator=operator,
        role=norm_role,
        action="toggle_evolved_workflow",
        target_type="EvolvedWorkflow",
        target_id=wf["id"],
        status="OK",
        detail={"status": status},
    )
    return updated


def rollback_evolved_workflow_flow(
    *,
    workflow_id: str,
    operator: str,
    role: str,
    store: AgentStore,
) -> dict[str, Any]:
    """Rollback evolved L1 workflow to previous version (or cleanly disable if at v1)."""
    norm_role = _require_boss_role(role)
    wf = store.get_evolved_workflow(workflow_id)
    if not wf:
        raise ErpAdapterError(404, "WORKFLOW_NOT_FOUND", f"找不到自进化工作流：{workflow_id}")

    prev_list = list(wf.get("previousVersions") or [])
    if prev_list:
        snap = prev_list.pop()
        updated = store.save_evolved_workflow(
            {
                **wf,
                "name": snap["name"],
                "description": snap["description"],
                "triggerKeywords": snap["triggerKeywords"],
                "samplePrompt": snap["samplePrompt"],
                "toolSequence": snap["toolSequence"],
                "stepTemplates": snap["stepTemplates"],
                "allowedRoles": snap["allowedRoles"],
                "version": int(snap["version"]),
                "previousVersions": prev_list,
                "status": "active",
            }
        )
        mode = f"rolled_back_to_v{snap['version']}"
    else:
        updated = store.save_evolved_workflow({**wf, "status": "disabled"})
        mode = "disabled_from_v1"

    store.record_audit(
        operator=operator,
        role=norm_role,
        action="rollback_evolved_workflow",
        target_type="EvolvedWorkflow",
        target_id=wf["id"],
        status="OK",
        detail={"mode": mode, "version": updated["version"], "status": updated["status"]},
    )
    return {"workflow": updated, "rollbackMode": mode}


def match_evolved_l1_workflow(
    *,
    prompt: str,
    operator: str,
    role: str,
    store: AgentStore,
) -> dict[str, Any] | None:
    """Match an incoming prompt against boss-approved active evolved L1 workflows.

    Returns a ready-to-confirm governed DynamicPlanRecord + evolved workflow metadata if matched,
    else None (so router falls back to L2 Dynamic Planner).
    """
    actor = get_current_actor_context()
    if actor and not is_permitted(actor["_permissions"], "read_procedure"):
        return None
    active_wfs = store.list_evolved_workflows(only_active=True)
    if not active_wfs:
        return None

    # First check deterministic clusterKey equivalence (exact semantic match)
    synth = _synthesize_plan_deterministically(prompt=prompt, feedback_history=[])
    if synth.get("needsClarification"):
        return None

    inferred_cluster = synth.get("clusterKey", "")
    matched_wf: dict[str, Any] | None = None
    best_score = 0.0

    for wf in active_wfs:
        if not actor_roles(role).intersection(wf["allowedRoles"]):
            continue
        score = 0.0
        if inferred_cluster and wf["clusterKey"] == inferred_cluster:
            score = 0.94
        else:
            kws = [k.lower() for k in (wf.get("triggerKeywords") or []) if k]
            low = (prompt or "").lower()
            hits = sum(1 for k in kws if k in low)
            if hits >= 2:
                score = min(0.90, 0.65 + hits * 0.08)
        if score > best_score:
            best_score = score
            matched_wf = wf

    if not matched_wf or best_score < 0.78:
        return None

    store.increment_evolved_workflow_hit(matched_wf["id"])
    refreshed_wf = store.get_evolved_workflow(matched_wf["id"]) or matched_wf

    # Build governed plan using live parameter extraction from synth (or template fallback)
    steps = synth.get("steps") or matched_wf.get("stepTemplates") or []
    plan_payload = {
        "needsClarification": False,
        "clusterKey": matched_wf["clusterKey"],
        "title": f"{matched_wf['name']}（已转正 L1 · v{matched_wf['version']}）",
        "summary": (
            f"已直接命中老板批准转正的自进化 L1 工作流「{matched_wf['name']}」（v{matched_wf['version']}，"
            f"历史命中 {refreshed_wf['hitCount']} 次）。请核对步骤后点击「确认执行」。"
        ),
        "steps": steps,
        "readOnly": synth.get("readOnly", False),
        "plannerTrack": "evolved_l1_workflow",
        "evolvedWorkflowId": matched_wf["id"],
        "evolvedWorkflowVersion": matched_wf["version"],
    }
    enriched_plan = _enrich_plan_with_permissions(plan_payload, role, store)

    intent_rec = store.save_unmatched_intent(
        {
            "id": f"EVL-{uuid.uuid4().hex[:8].upper()}",
            "operator": operator,
            "role": normalize_role(role),
            "prompt": prompt,
            "feedbackHistory": [],
            "clusterKey": matched_wf["clusterKey"],
            "status": "planned",
            "plan": enriched_plan,
        }
    )

    return {
        "workflow": refreshed_wf,
        "confidence": round(best_score, 2),
        "planRecord": intent_rec,
    }


def get_evolution_overview(store: AgentStore) -> dict[str, Any]:
    config = store.get_evolution_config()
    candidates = store.list_workflow_candidates(limit=50)
    evolved = store.list_evolved_workflows(only_active=False)
    reports = store.list_reflection_reports(limit=20)
    ignored = store.list_ignored_clusters()
    pending_count = sum(1 for c in candidates if c["status"] == "pending_boss")
    active_evolved_count = sum(1 for w in evolved if w["status"] == "active")
    return {
        "config": config,
        "pendingBossCount": pending_count,
        "activeEvolvedCount": active_evolved_count,
        "candidates": candidates,
        "evolvedWorkflows": evolved,
        "reports": reports,
        "ignoredClusters": ignored,
    }
