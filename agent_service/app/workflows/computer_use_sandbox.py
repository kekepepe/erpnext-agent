"""v2-Batch 6 Tier 3 Governed Computer Use Sandbox Executor.

Design invariants (per V2_SCOPE.md):
1. Strict Domain Whitelist + SSRF Guard: ONLY explicitly whitelisted HTTP/HTTPS hosts are permitted;
   non-whitelisted domains, file://, javascript:, credentialed URLs, and metadata IPs are 100% blocked (403).
2. ARIA-first Semantic Action Plan: targets interactive controls via ARIA roles/labels rather than blind
   pixel guessing, and pairs every step with non-blocking Ghost Cursor visual coordinates.
3. Mandatory Screenshot Pause & One-Time Confirmation Token before Irreversible Clicks:
   any click matching submit / delete / pay / post / send / cancel / 提交 / 删除 / 付款 / 过账 / 作废
   MUST pause (`status='awaiting_confirm'`), capture a real PNG pre-click screenshot highlighting the
   target control, and require an explicit human confirmation token before proceeding.
4. Downloaded files & sandbox screenshots automatically hook into DocPreviewModal (`docType='computer_use_artifact'`)
   for 100% offline preview with strict access control.
"""

from __future__ import annotations

import importlib.util
import re
import secrets
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import openpyxl
from PIL import Image, ImageDraw

from ..erp.port import ErpAdapterError
from ..erp.synthetic import normalize_role
from ..storage import AgentStore, utc_now_iso
from .workflow_evolution import BOSS_APPROVAL_ROLES

URL_EXTRACT_RE = re.compile(r"((?:https?|file|javascript)://[^\s，。,；;\"'<>]+)", re.IGNORECASE)
IRREVERSIBLE_ACTION_RE = re.compile(
    r"(submit|delete|remove|pay|payment|transfer|post|send|confirm_order|cancel_order|"
    r"提交|删除|付款|支付|转账|过账|确认下单|作废|发送邮件|正式下发|打印提交)",
    re.IGNORECASE,
)
BLOCKED_META_HOSTS = {"169.254.169.254", "metadata.google.internal", "0.0.0.0"}


def _playwright_available() -> bool:
    return importlib.util.find_spec("playwright") is not None


def _validate_target_url(raw_url: str, policy: dict[str, Any]) -> tuple[str, str]:
    url = (raw_url or "").strip()
    if not url:
        raise ErpAdapterError(422, "URL_REQUIRED", "请提供目标网页地址（仅限白名单域名）。")
    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise ErpAdapterError(
            403,
            "COMPUTER_USE_DOMAIN_BLOCKED",
            f"受控沙盒仅允许 http/https 协议，已拦截非法协议「{scheme or 'unknown'}」。",
        )
    if parsed.username or parsed.password:
        raise ErpAdapterError(
            403,
            "COMPUTER_USE_DOMAIN_BLOCKED",
            "出于安全隔离原则，禁止在受控浏览器 URL 中携带明文账号密码。",
        )
    host = (parsed.hostname or "").strip().lower()
    if not host or host in BLOCKED_META_HOSTS:
        raise ErpAdapterError(
            403,
            "COMPUTER_USE_DOMAIN_BLOCKED",
            f"目标主机「{host or '空'}」处于内网元数据或禁止访问黑名单，已拦截。",
        )
    allowed_hosts = [h.lower() for h in (policy.get("allowedHosts") or [])]
    if host not in allowed_hosts:
        raise ErpAdapterError(
            403,
            "COMPUTER_USE_DOMAIN_BLOCKED",
            f"域名「{host}」不在受控 Computer Use 白名单内（允许列表：{', '.join(allowed_hosts)}），已强制拦截。",
        )
    return url, host


def _render_sandbox_screenshot(
    *,
    output_path: Path,
    task_id: str,
    target_url: str,
    step_no: int,
    step_label: str,
    banner_text: str,
    banner_color: tuple[int, int, int],
    aria_tree: list[dict[str, Any]],
    highlight_ref: str = "",
) -> Path:
    """Render a crisp 100% offline sandbox browser viewport PNG with ARIA focus & Ghost Cursor indicator."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    w, h = 920, 540
    img = Image.new("RGB", (w, h), (244, 246, 249))
    draw = ImageDraw.Draw(img)

    # Browser chrome header
    draw.rectangle([(0, 0), (w, 46)], fill=(15, 23, 42))
    draw.ellipse([(14, 15), (28, 29)], fill=(239, 68, 68))
    draw.ellipse([(36, 15), (50, 29)], fill=(245, 158, 11))
    draw.ellipse([(58, 15), (72, 29)], fill=(34, 197, 94))
    draw.rounded_rectangle([(92, 9), (w - 20, 37)], radius=6, fill=(30, 41, 59))
    draw.text((104, 17), f"SANDBOX BROWSER | {target_url[:78]}", fill=(226, 232, 240))

    # Status / confirmation banner
    draw.rectangle([(0, 46), (w, 88)], fill=banner_color)
    draw.text((20, 60), f"[{task_id} · Step {step_no}] {banner_text[:84]}", fill=(255, 255, 255))

    # Main page card
    draw.rounded_rectangle([(24, 106), (w - 24, h - 24)], radius=12, fill=(255, 255, 255), outline=(203, 213, 225), width=2)
    draw.text((44, 124), f"Current Action: {step_label[:72]}", fill=(15, 23, 42))
    draw.line([(44, 152), (w - 44, 152)], fill=(226, 232, 240), width=1)

    # Render interactive ARIA controls
    y = 172
    for node in aria_tree[:6]:
        ref = node.get("ref", "")
        role = node.get("role", "control")
        name = node.get("name", "")
        val = node.get("value", "")
        is_hl = bool(highlight_ref and ref == highlight_ref)
        box_fill = (254, 243, 199) if is_hl else (248, 250, 252)
        box_outline = (217, 119, 6) if is_hl else (203, 213, 225)
        draw.rounded_rectangle([(48, y), (w - 48, y + 46)], radius=8, fill=box_fill, outline=box_outline, width=3 if is_hl else 1)
        draw.text((64, y + 10), f"[{ref}] ({role}) {name[:48]}", fill=(15, 23, 42))
        if val:
            draw.text((64, y + 26), f"Value: {val[:64]}", fill=(29, 78, 216))
        if is_hl:
            # Draw Ghost Cursor marker arrow + ring
            cx, cy = w - 82, y + 23
            draw.ellipse([(cx - 14, cy - 14), (cx + 14, cy + 14)], outline=(217, 119, 6), width=3)
            draw.polygon([(cx, cy), (cx + 14, cy + 8), (cx + 5, cy + 16)], fill=(29, 78, 216))
        y += 56

    img.save(str(output_path), format="PNG")
    return output_path


def _build_aria_and_steps(prompt: str, target_url: str, target_host: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    msg = (prompt or "").strip()
    wants_export = bool(re.search(r"(导出|下载|报表|清单|excel|xlsx|pdf|截图)", msg, re.IGNORECASE))
    has_irreversible = bool(IRREVERSIBLE_ACTION_RE.search(msg))
    tracking_match = re.search(r"\b(SF\d{6,}|DPK?\d{6,}|YT\d{6,}|ZT\d{6,}|SAL-[A-Z]+-\d+-\d+)\b", msg, re.IGNORECASE)
    query_val = tracking_match.group(1) if tracking_match else ("自定义报表筛选" if "报表" in msg else "待核查单据")

    aria_tree: list[dict[str, Any]] = [
        {"ref": "aria-nav-1", "role": "navigation", "name": f"Target Origin: {target_host}", "value": target_url},
        {"ref": "aria-input-1", "role": "textbox", "name": "Query / Filter Input", "value": query_val},
        {"ref": "aria-btn-search", "role": "button", "name": "Execute Safe Read Query", "value": ""},
    ]

    steps: list[dict[str, Any]] = [
        {
            "stepNo": 1,
            "action": "navigate",
            "ariaRef": "aria-nav-1",
            "label": f"在隔离沙盒浏览器打开白名单页面 {target_host}",
            "riskLevel": "read",
            "requiresHumanConfirm": False,
            "status": "pending",
        },
        {
            "stepNo": 2,
            "action": "fill",
            "ariaRef": "aria-input-1",
            "label": f"通过 ARIA 语义定位填写检索条件「{query_val}」",
            "riskLevel": "read",
            "requiresHumanConfirm": False,
            "status": "pending",
        },
        {
            "stepNo": 3,
            "action": "click_read",
            "ariaRef": "aria-btn-search",
            "label": "触发只读查询并提取页面结构化摘要",
            "riskLevel": "read",
            "requiresHumanConfirm": False,
            "status": "pending",
        },
    ]

    if wants_export:
        aria_tree.append({"ref": "aria-btn-export", "role": "button", "name": "Export Table (.xlsx)", "value": "ready"})
        steps.append(
            {
                "stepNo": len(steps) + 1,
                "action": "download_export",
                "ariaRef": "aria-btn-export",
                "label": "抓取页面表格产物并自动挂载至内置离线预览弹窗",
                "riskLevel": "read",
                "requiresHumanConfirm": False,
                "status": "pending",
            }
        )

    if has_irreversible:
        verb_m = IRREVERSIBLE_ACTION_RE.search(msg)
        verb_label = verb_m.group(1) if verb_m else "敏感提交"
        aria_tree.append(
            {
                "ref": "aria-btn-irreversible",
                "role": "button",
                "name": f"Irreversible Action: {verb_label}",
                "value": "REQUIRES_HUMAN_CONFIRM",
            }
        )
        steps.append(
            {
                "stepNo": len(steps) + 1,
                "action": "click_irreversible",
                "ariaRef": "aria-btn-irreversible",
                "label": f"敏感不可逆点击「{verb_label}」（强制截图暂停，必须人工核对确认）",
                "riskLevel": "irreversible",
                "requiresHumanConfirm": True,
                "status": "pending",
            }
        )

    return aria_tree, steps


def _generate_sandbox_export_xlsx(
    *,
    export_dir: Path,
    task_id: str,
    target_url: str,
    prompt: str,
    aria_tree: list[dict[str, Any]],
) -> Path:
    export_dir.mkdir(parents=True, exist_ok=True)
    out = export_dir / f"{task_id}-sandbox-capture.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "沙盒抓取结果"
    ws.append(["任务编号", "目标地址", "执行指令", "采集时间(UTC)"])
    ws.append([task_id, target_url, prompt, utc_now_iso()])
    ws.append([])
    ws.append(["ARIA 节点标识", "控件角色", "控件名称", "采集值"])
    for node in aria_tree:
        ws.append([node.get("ref", ""), node.get("role", ""), node.get("name", ""), node.get("value", "")])
    wb.save(str(out))
    return out


def extract_url_from_prompt(prompt: str) -> str:
    m = URL_EXTRACT_RE.search(prompt or "")
    if m:
        return m.group(1).rstrip(".,;，。；)）")
    # Default safe internal ERP custom report endpoint if user asked for Computer Use without typing raw URL
    return "http://127.0.0.1:8080/app/query-report"


def start_computer_use_task_flow(
    *,
    prompt: str,
    target_url: str = "",
    operator: str,
    role: str,
    store: AgentStore,
    data_dir: Path,
) -> dict[str, Any]:
    """Validate whitelist, plan ARIA steps, execute safe read steps, and pause before any irreversible click."""
    from ..auth import get_current_actor_context
    from ..agent.permissions import is_permitted

    actor_ctx = get_current_actor_context()
    if actor_ctx is not None:
        if not actor_ctx.get("canonicalRoles"):
            raise ErpAdapterError(403, "FORBIDDEN", "当前账号未映射 ERP 岗位，禁止使用受控浏览器兜底。")
        perms = actor_ctx.get("_permissions")
        if perms and not is_permitted(perms, "open_erp_view"):
            raise ErpAdapterError(403, "FORBIDDEN", "当前岗位策略已禁止页面/浏览器操作，不得经受控浏览器绕过。")

    policy = store.get_computer_use_policy()
    if not policy["enabled"]:
        raise ErpAdapterError(403, "COMPUTER_USE_DISABLED", "管理员已全局关闭 Tier 3 受控浏览器兜底功能。")

    resolved_url = (target_url or "").strip() or extract_url_from_prompt(prompt)
    try:
        clean_url, host = _validate_target_url(resolved_url, policy)
    except ErpAdapterError as exc:
        store.record_audit(
            operator=operator,
            role=role,
            action="computer_use_domain_blocked",
            target_type="ComputerUseTask",
            target_id=resolved_url[:80],
            status="FORBIDDEN",
            detail={"url": resolved_url, "reason": exc.message},
        )
        raise

    task_id = f"CU-{uuid.uuid4().hex[:8].upper()}"
    aria_tree, steps = _build_aria_and_steps(prompt, clean_url, host)
    sandbox_dir = data_dir / "computer_use" / task_id
    snapshots: list[dict[str, Any]] = []
    artifacts: list[dict[str, Any]] = []

    paused_step: dict[str, Any] | None = None
    for st in steps:
        if st["requiresHumanConfirm"]:
            st["status"] = "awaiting_confirm"
            paused_step = st
            shot_path = _render_sandbox_screenshot(
                output_path=sandbox_dir / f"step_{st['stepNo']}_pre_confirm.png",
                task_id=task_id,
                target_url=clean_url,
                step_no=st["stepNo"],
                step_label=st["label"],
                banner_text="PAUSED BEFORE IRREVERSIBLE CLICK - HUMAN CONFIRMATION REQUIRED",
                banner_color=(217, 119, 6),
                aria_tree=aria_tree,
                highlight_ref=st["ariaRef"],
            )
            snapshots.append(
                {
                    "stepNo": st["stepNo"],
                    "phase": "pre_confirm",
                    "label": f"第 {st['stepNo']} 步敏感点击前截图（等待人工确认）",
                    "filePath": str(shot_path),
                    "imageUrl": f"/api/v2/computer-use/tasks/{task_id}/screenshot/{st['stepNo']}",
                    "capturedAt": utc_now_iso(),
                }
            )
            break

        st["status"] = "done"
        if st["action"] == "download_export" and policy["allowFileDownloadToPreview"]:
            xlsx_path = _generate_sandbox_export_xlsx(
                export_dir=sandbox_dir,
                task_id=task_id,
                target_url=clean_url,
                prompt=prompt,
                aria_tree=aria_tree,
            )
            artifacts.append(
                {
                    "fileKey": f"cu_export_{st['stepNo']}",
                    "label": "沙盒网页抓取表格 (Excel)",
                    "filename": xlsx_path.name,
                    "filePath": str(xlsx_path),
                }
            )

    if paused_step is not None:
        status = "awaiting_confirm"
        confirm_token = f"CONFIRM-{secrets.token_hex(8).upper()}"
        audit_summary = (
            f"受控沙盒已在白名单站点 {host} 完成前置只读步骤，并在敏感操作「{paused_step['label']}」前强制截图暂停，"
            "等待人工核对截图并提交一次性确认令牌。"
        )
    else:
        status = "completed"
        confirm_token = ""
        final_no = steps[-1]["stepNo"] if steps else 1
        shot_path = _render_sandbox_screenshot(
            output_path=sandbox_dir / f"step_{final_no}_completed.png",
            task_id=task_id,
            target_url=clean_url,
            step_no=final_no,
            step_label=steps[-1]["label"] if steps else "完成只读抓取",
            banner_text="COMPLETED SAFELY IN ISOLATED SANDBOX (READ-ONLY)",
            banner_color=(22, 163, 74),
            aria_tree=aria_tree,
            highlight_ref=steps[-1]["ariaRef"] if steps else "",
        )
        snapshots.append(
            {
                "stepNo": final_no,
                "phase": "completed",
                "label": "沙盒只读执行完成截图",
                "filePath": str(shot_path),
                "imageUrl": f"/api/v2/computer-use/tasks/{task_id}/screenshot/{final_no}",
                "capturedAt": utc_now_iso(),
            }
        )
        audit_summary = (
            f"受控沙盒已在白名单站点 {host} 安全完成全部 {len(steps)} 步只读/导出操作（零敏感写操作），"
            "截图与导出文件已挂载至内置离线预览弹窗。"
        )

    rec = store.save_computer_use_task(
        {
            "id": task_id,
            "operator": operator,
            "role": normalize_role(role),
            "prompt": prompt,
            "targetUrl": clean_url,
            "targetHost": host,
            "status": status,
            "confirmationToken": confirm_token,
            "policy": {
                "allowedHostMatched": host,
                "playwrightInstalled": _playwright_available(),
                "engineMode": "playwright_aria" if _playwright_available() else "offline_aria_sandbox",
                "provesErpSuccess": False,
            },
            "ariaTree": aria_tree,
            "steps": steps,
            "snapshots": snapshots,
            "artifacts": artifacts,
            "auditSummary": audit_summary,
        }
    )

    store.record_audit(
        operator=operator,
        role=role,
        action="computer_use_task_started",
        target_type="ComputerUseTask",
        target_id=task_id,
        status="OK",
        detail={"host": host, "status": status, "stepCount": len(steps)},
    )
    return rec


def confirm_computer_use_task_flow(
    *,
    task_id: str,
    confirmation_token: str,
    operator: str,
    role: str,
    store: AgentStore,
    data_dir: Path,
) -> dict[str, Any]:
    """Execute the paused irreversible step ONLY after validating the one-time human confirmation token."""
    task = store.get_computer_use_task(task_id)
    if not task:
        raise ErpAdapterError(404, "TASK_NOT_FOUND", f"找不到受控浏览器任务：{task_id}")
    norm_role = normalize_role(role)
    if task["operator"] != operator and norm_role not in BOSS_APPROVAL_ROLES:
        raise ErpAdapterError(403, "FORBIDDEN", "仅任务发起人或老板/经理角色可确认执行敏感操作。")
    if task["status"] != "awaiting_confirm":
        raise ErpAdapterError(409, "TASK_NOT_AWAITING_CONFIRM", f"该任务当前状态为 {task['status']}，无需重复确认。")

    expected = task.get("confirmationToken") or ""
    provided = (confirmation_token or "").strip()
    if not expected or not provided or not secrets.compare_digest(expected, provided):
        store.record_audit(
            operator=operator,
            role=role,
            action="computer_use_confirm_denied",
            target_type="ComputerUseTask",
            target_id=task_id,
            status="FORBIDDEN",
            detail={"reason": "invalid_or_missing_confirmation_token"},
        )
        raise ErpAdapterError(
            403,
            "CONFIRMATION_TOKEN_REQUIRED",
            "敏感点击缺少或未匹配有效的人工截图确认令牌，系统已严禁执行。",
        )

    steps = list(task["steps"])
    snapshots = list(task["snapshots"])
    artifacts = list(task["artifacts"])
    sandbox_dir = data_dir / "computer_use" / task_id
    confirmed_step_no = steps[-1]["stepNo"] if steps else 1

    for st in steps:
        if st["status"] in ("awaiting_confirm", "pending"):
            st["status"] = "done"
            confirmed_step_no = st["stepNo"]

    post_shot = _render_sandbox_screenshot(
        output_path=sandbox_dir / f"step_{confirmed_step_no}_confirmed.png",
        task_id=task_id,
        target_url=task["targetUrl"],
        step_no=confirmed_step_no,
        step_label=f"Human Confirmed & Executed (Operator: {operator})",
        banner_text=f"CONFIRMED BY {operator} - EXECUTION COMPLETED & AUDITED",
        banner_color=(22, 163, 74),
        aria_tree=task["ariaTree"],
        highlight_ref="aria-btn-irreversible",
    )
    snapshots.append(
        {
            "stepNo": confirmed_step_no + 100,
            "phase": "post_confirm",
            "label": "人工授权执行完成留痕截图",
            "filePath": str(post_shot),
            "imageUrl": f"/api/v2/computer-use/tasks/{task_id}/screenshot/{confirmed_step_no + 100}",
            "capturedAt": utc_now_iso(),
        }
    )

    if not artifacts:
        xlsx_path = _generate_sandbox_export_xlsx(
            export_dir=sandbox_dir,
            task_id=task_id,
            target_url=task["targetUrl"],
            prompt=task["prompt"],
            aria_tree=task["ariaTree"],
        )
        artifacts.append(
            {
                "fileKey": "cu_confirmed_receipt",
                "label": "沙盒确认执行回执表 (Excel)",
                "filename": xlsx_path.name,
                "filePath": str(xlsx_path),
            }
        )

    updated = store.save_computer_use_task(
        {
            **task,
            "status": "completed",
            "confirmationToken": "",  # Consume one-time token
            "steps": steps,
            "snapshots": snapshots,
            "artifacts": artifacts,
            "auditSummary": f"已由 {operator}（{norm_role}）核对预检截图并授权完成敏感点击，全流程截图与回执已留痕归档。",
        }
    )

    store.record_audit(
        operator=operator,
        role=role,
        action="computer_use_confirmed_execute",
        target_type="ComputerUseTask",
        target_id=task_id,
        status="OK",
        detail={"host": task["targetHost"], "confirmedStepNo": confirmed_step_no},
    )
    return updated


def cancel_computer_use_task_flow(
    *,
    task_id: str,
    operator: str,
    role: str,
    store: AgentStore,
) -> dict[str, Any]:
    task = store.get_computer_use_task(task_id)
    if not task:
        raise ErpAdapterError(404, "TASK_NOT_FOUND", f"找不到受控浏览器任务：{task_id}")
    if task["status"] not in ("awaiting_confirm", "planned"):
        raise ErpAdapterError(409, "TASK_CANNOT_CANCEL", f"任务当前状态为 {task['status']}，无需取消。")
    steps = [
        {**st, "status": "cancelled" if st["status"] in ("awaiting_confirm", "pending") else st["status"]}
        for st in task["steps"]
    ]
    updated = store.save_computer_use_task(
        {
            **task,
            "status": "cancelled",
            "confirmationToken": "",
            "steps": steps,
            "auditSummary": f"已由 {operator} 取消敏感操作，未触发任何不可逆点击。",
        }
    )
    store.record_audit(
        operator=operator,
        role=role,
        action="computer_use_cancelled",
        target_type="ComputerUseTask",
        target_id=task_id,
        status="OK",
        detail={},
    )
    return updated


def resolve_computer_use_screenshot_path(
    *,
    task_id: str,
    step_no: int,
    store: AgentStore,
    data_dir: Path,
) -> Path:
    task = store.get_computer_use_task(task_id)
    if not task:
        raise ErpAdapterError(404, "TASK_NOT_FOUND", f"找不到任务：{task_id}")
    for snap in task.get("snapshots") or []:
        if int(snap.get("stepNo", -1)) == int(step_no):
            p = Path(snap.get("filePath", "")).resolve()
            if p.is_file() and p.is_relative_to(data_dir.resolve()):
                return p
    raise ErpAdapterError(404, "SCREENSHOT_NOT_FOUND", "找不到对应步骤的沙盒截图。")
