"""v2-Batch 1 Single-Entry Semantic Workflow Router & Dynamic Canvas Dispatcher.
Routes natural language + optional files/screenshots into L1 built-in deterministic workflows
and returns a unified UI Artifact + Canvas + DocLink payload.
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any

from ..erp.port import ErpAdapter, ErpAdapterError
from ..llm.gateway import BYOKGateway
from ..security import SecretVault
from ..storage import AgentStore
from .alert_engine import scan_alerts_flow
from .computer_use_sandbox import URL_EXTRACT_RE, start_computer_use_task_flow
from .doc_preview import infer_doc_type
from .dynamic_planner import create_or_reanalyze_dynamic_plan
from .order_flow import create_order_flow
from .qa_flow import answer_operational_question
from .quotation_flow import run_inquiry_file_upload_flow, run_quotation_walking_skeleton
from .screenshot_purchase_flow import ingest_screenshot_purchase_flow
from .visual_choreographer import (
    build_alerts_visual_plan,
    build_order_visual_plan,
    build_quotation_visual_plan,
    build_screenshot_visual_plan,
)
from .workflow_evolution import match_evolved_l1_workflow

DOC_ID_RE = re.compile(r"\b((?:SAL-QTN|SAL-ORD|PUR-ORD|TB|SHP|CU)-[A-Za-z0-9\-]+)\b", re.IGNORECASE)
QTY_HINT_RE = re.compile(r"\d+\s*(?:件|把|支|盒|箱|套|个|包|pcs|pc|box|boxes|set|ea)", re.IGNORECASE)
ANALYTICS_QUERY_RE = re.compile(
    r"(筛选|排序|倒序|降序|升序|排出来|汇总|统计|导出\s*excel|导出表格|导出清单|金额超过|金额大于)",
    re.IGNORECASE,
)

BUILTIN_WORKFLOWS: list[dict[str, Any]] = [
    {
        "id": "wf.sales.quotation",
        "name": "客户等级询价与报价单",
        "category": "销售报价",
        "widget": "quotation",
        "description": "按客户等级自动取价、三层 SKU 匹配、三模式审批与固定模板 Excel/PDF 报价单。",
        "samplePrompt": "给客户A报价 100件 M8x30内六角螺栓，10把 14mm梅花扳手",
    },
    {
        "id": "wf.sales.po_to_bilingual_so",
        "name": "多格式/英文来单转中英销售单",
        "category": "销售订单",
        "widget": "orders",
        "description": "识别客户 Word/PDF/Excel/纯英文采购单，生成固定中英对照销售单与客户改单 Diff。",
        "samplePrompt": "客户A下单 150把 14mm梅花扳手，生成中英对照销售单",
    },
    {
        "id": "wf.purchase.order",
        "name": "采购订单起草与审批",
        "category": "采购管理",
        "widget": "orders",
        "description": "按参考采购成本起草供应商采购单，支持三模式审批与固定模板导出。",
        "samplePrompt": "向江苏精工工具制造厂采购 80把 14mm梅花扳手",
    },
    {
        "id": "wf.fulfillment.partial_ship",
        "name": "分批发货、欠货补发与一单多快递",
        "category": "发货履约",
        "widget": "fulfillment",
        "description": "按现货拆批先发、生成随箱装箱单、欠货入池管理、一单多快递关联与反查、零元补损。",
        "samplePrompt": "查一下最近哪些订单有欠货准备后续再发",
    },
    {
        "id": "wf.purchase.taobao_screenshot",
        "name": "淘宝/1688 采购截图转入库",
        "category": "采购入库",
        "widget": "screenshot",
        "description": "本地文字识别 + 算术平账 + 单号防重 + 原图挂账，审批入库自动唤醒欠货补发。",
        "samplePrompt": "打开淘宝截图转采购入库工作台",
    },
    {
        "id": "wf.alerts.proactive",
        "name": "热销低库存与加急超时主动预警",
        "category": "主动预警",
        "widget": "alerts",
        "description": "监控 A/B 类热销与常用件可用库存、加急/超时未处理单据，一键草拟补货采购单。",
        "samplePrompt": "立即执行一次热销低库存和超时订单巡检",
    },
    {
        "id": "wf.erp.doc_preview",
        "name": "单据与原件在线预览",
        "category": "文件查看",
        "widget": "preview",
        "description": "点击任意单据号弹窗直接查看正式 PDF、固定 Excel、客户 Word/PDF 原单与截图。",
        "samplePrompt": "预览最近一张报价单的 PDF 和 Excel 文件",
    },
    {
        "id": "wf.computer_use.sandbox",
        "name": "受控浏览器沙盒兜底（Tier 3）",
        "category": "浏览器兜底",
        "widget": "computer_use",
        "description": "针对无 API 的白名单页面或物流门户，基于 ARIA 语义树操作并在敏感点击前强制截图暂停确认。",
        "samplePrompt": "用受控浏览器打开 http://127.0.0.1:8080/app/query-report 导出库存报表并截图",
    },
]


def _extract_doc_links(text: str) -> list[dict[str, str]]:
    seen: set[str] = set()
    links: list[dict[str, str]] = []
    for m in DOC_ID_RE.finditer(text or ""):
        raw_id = m.group(1).upper()
        if raw_id in seen:
            continue
        seen.add(raw_id)
        links.append({"docType": infer_doc_type(raw_id), "docId": raw_id, "label": raw_id})
    return links


def dispatch_v2_chat(
    *,
    message: str,
    file_name: str = "",
    file_bytes: bytes | None = None,
    approval_mode: int = 0,
    customer_id: str | None = None,
    operator: str,
    role: str,
    erp: ErpAdapter,
    store: AgentStore,
    vault: SecretVault,
    gateway: BYOKGateway,
    export_dir: Path,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Single-entry semantic router dispatching into L1 workflows and returning dynamic canvas state."""
    msg = (message or "").strip()
    ext = (file_name.rsplit(".", 1)[-1].lower() if "." in (file_name or "") else "")
    idem = idempotency_key or f"v2-{uuid.uuid4().hex[:12]}"

    # 1. Uploaded image -> Taobao/1688 screenshot purchase workflow
    if file_bytes and ext in ("png", "jpg", "jpeg", "webp"):
        data = ingest_screenshot_purchase_flow(
            image_bytes=file_bytes,
            image_filename=file_name,
            fallback_text=msg,
            target_mode="po_and_receipt",
            approval_mode=approval_mode if approval_mode in (1, 2, 3) else 2,
            operator=operator,
            role=role,
            erp=erp,
            store=store,
            vault=vault,
            gateway=gateway,
            upload_dir=export_dir.parent / "uploads",
        )
        rec_id = data["id"]
        reply = (
            f"已识别为「淘宝/1688 采购截图转入库」工作流，生成草稿 {rec_id}（平台单号 {data['externalOrderNo']}，"
            f"实付 ¥{data['paidAmount']}，{'平账通过' if data['mathBalanced'] else '存在平账差异需人工核对'}）。"
            f"右侧已自动唤出截图采购工作台，也可直接点击 {rec_id} 弹窗预览原图。"
        )
        return {
            "workflowId": "wf.purchase.taobao_screenshot",
            "workflowName": "淘宝/1688 采购截图转入库",
            "matchType": "builtin",
            "confidence": 0.98,
            "reply": reply,
            "docLinks": [{"docType": "screenshot_purchase", "docId": rec_id, "label": rec_id}],
            "canvas": {"widget": "screenshot", "title": f"淘宝截图入库 · {rec_id}", "props": {"recordId": rec_id}},
            "visualPlan": build_screenshot_visual_plan(data),
            "data": data,
        }

    # 2. Uploaded business document (.docx / .pdf / .xlsx / .csv / .txt)
    if file_bytes and ext in ("docx", "pdf", "xlsx", "xlsm", "csv", "txt"):
        is_inquiry = (
            ext in ("xlsx", "xlsm", "csv", "txt")
            and bool(re.search(r"(报价|询价|quote|quotation|inquiry)", msg, re.IGNORECASE))
            and not bool(re.search(r"(销售单|采购单|客户来单|po\b|purchase\s+order)", msg, re.IGNORECASE))
        )
        if is_inquiry:
            data = run_inquiry_file_upload_flow(
                filename=file_name,
                content=file_bytes,
                note=msg,
                customer_id_override=customer_id,
                requested_approval_mode=approval_mode if approval_mode in (1, 2, 3) else None,
                operator=operator,
                role=role,
                idempotency_key=idem,
                erp=erp,
                store=store,
                export_dir=export_dir,
            )
            qid = data["erpQuotationId"]
            return {
                "workflowId": "wf.sales.quotation",
                "workflowName": "客户等级询价与报价单",
                "matchType": "builtin",
                "confidence": 0.96,
                "reply": f"{data['assistantReply']}\n点击单号 {qid} 可直接弹窗预览正式 PDF 与固定表格。",
                "docLinks": [{"docType": "quotation", "docId": qid, "label": qid}],
                "canvas": {"widget": "quotation", "title": f"报价单 · {qid}", "props": {"quotationId": qid}},
                "visualPlan": build_quotation_visual_plan(data),
                "data": data,
            }

        # Default document upload -> Multi-format/English/Word Customer PO to Bilingual Sales Order
        data = create_order_flow(
            order_type="sales_order",
            message=msg,
            file_name=file_name,
            file_bytes=file_bytes,
            partner_id_override=customer_id,
            external_po_no_override="",
            transaction_date_override="",
            requested_approval_mode=approval_mode if approval_mode in (1, 2, 3) else None,
            operator=operator,
            role=role,
            idempotency_key=idem,
            erp=erp,
            store=store,
            vault=vault,
            gateway=gateway,
            export_dir=export_dir,
            attachments_dir=export_dir.parent / "attachments",
        )
        oid = data["erpOrderId"]
        return {
            "workflowId": "wf.sales.po_to_bilingual_so",
            "workflowName": "多格式/英文来单转中英销售单",
            "matchType": "builtin",
            "confidence": 0.96,
            "reply": (
                f"已识别客户文件「{file_name}」并路由至「中英对照销售单」工作流，生成销售订单 {oid}"
                f"（合计 ¥{data['order']['grandTotal']}）。右侧已展开可编辑工作台，点击单号 {oid} 可直接弹窗查看正式 PDF、Excel 及原始来单。"
            ),
            "docLinks": [{"docType": "sales_order", "docId": oid, "label": oid}],
            "canvas": {
                "widget": "orders",
                "title": f"销售订单 · {oid}",
                "props": {"orderType": "sales_order", "orderId": oid},
            },
            "visualPlan": build_order_visual_plan(data),
            "data": data,
        }

    # 3. Direct Document Preview intent (mentions a doc ID + preview/view keyword)
    mentioned_links = _extract_doc_links(msg)
    if mentioned_links and re.search(r"(预览|查看|打开|看下|看看|文件|原件|pdf|word|excel|docx|xlsx)", msg, re.IGNORECASE):
        target = mentioned_links[0]
        return {
            "workflowId": "wf.erp.doc_preview",
            "workflowName": "单据与原件在线预览",
            "matchType": "builtin",
            "confidence": 0.97,
            "reply": f"已为您打开单据 {target['docId']} 的内置在线预览窗口，可在弹窗内切换查看正式 PDF、固定表格及原始附件。",
            "docLinks": mentioned_links,
            "previewDoc": target,
            "canvas": {"widget": "keep", "title": f"预览 · {target['docId']}", "props": {}},
            "data": {"previewDoc": target},
        }

    # 4. Proactive Alerts & Low-Stock Scan intent
    if re.search(r"(预警|低库存|缺货提醒|巡检|超时未处理|加急订单提醒|库存提醒|安全库存)", msg, re.IGNORECASE) and not re.search(
        r"(批量补货|自动下采购|起草补货采购|生成补货单)", msg
    ):
        scan_data = scan_alerts_flow(operator=operator, role=role, erp=erp, store=store)
        s = scan_data["summary"]
        return {
            "workflowId": "wf.alerts.proactive",
            "workflowName": "热销低库存与加急超时主动预警",
            "matchType": "builtin",
            "confidence": 0.95,
            "reply": (
                f"已完成全量主动预警巡检：当前待处理 {s['badgeTotal']} 条"
                f"（其中热销/常用低库存 {s['lowStockCount']} 条、加急/超时订单 {s['orderSlaCount']} 条、"
                f"逾期欠货 {s['backorderOverdueCount']} 条、到货唤醒待补发 {s['openWakeupCount']} 条）。"
                "右侧已唤出主动预警中心，可直接一键草拟补货采购单或暂缓处理。"
            ),
            "docLinks": [],
            "canvas": {"widget": "alerts", "title": "主动预警提醒中心", "props": {}},
            "visualPlan": build_alerts_visual_plan(scan_data),
            "data": scan_data,
        }

    # 5. Operational Q&A / Backorder / Multi-Tracking intent
    if re.search(
        r"(没发|未发|欠货|补发|几月几号|快递号|物流单号|反查|顺丰|德邦|中通|圆通|韵达|极兔|分批发货|装箱单|补损|售后)",
        msg,
        re.IGNORECASE,
    ):
        qa_data = answer_operational_question(
            question=msg,
            operator=operator,
            role=role,
            erp=erp,
            store=store,
        )
        links = _extract_doc_links(qa_data.get("answer", ""))
        return {
            "workflowId": "wf.fulfillment.partial_ship",
            "workflowName": "分批发货、欠货补发与一单多快递",
            "matchType": "builtin",
            "confidence": 0.93,
            "reply": qa_data["answer"],
            "docLinks": links,
            "canvas": {"widget": "fulfillment", "title": "欠货补发池与多快递", "props": {"qaResult": qa_data}},
            "data": qa_data,
        }

    # 6. Governance / Settings / Model Center intent
    if re.search(r"(审批策略|两阶段|单人确认|别名库|审计日志)", msg, re.IGNORECASE):
        return {
            "workflowId": "wf.governance.settings",
            "workflowName": "审批策略与别名库",
            "matchType": "builtin",
            "confidence": 0.92,
            "reply": "已在右侧为您打开「审批策略与别名库」工作台，可一键切换经理复核/单人自确认，管理商品别名库与审计日志。",
            "docLinks": [],
            "canvas": {"widget": "governance", "title": "审批策略与别名库", "props": {}},
            "data": {},
        }

    if re.search(r"(大模型|模型配置|api\s*key|deepseek|minimax|密钥)", msg, re.IGNORECASE):
        return {
            "workflowId": "wf.governance.models",
            "workflowName": "自有模型与密钥管理",
            "matchType": "builtin",
            "confidence": 0.92,
            "reply": "已在右侧为您打开「自有模型与密钥」配置台，可添加或测通 DeepSeek API 与 MiniMax 编程套餐。",
            "docLinks": [],
            "canvas": {"widget": "models", "title": "自有模型与密钥", "props": {}},
            "data": {},
        }

    if re.search(r"(工作流工坊|自进化|周日复盘|本周复盘|候选工作流|审批工作流)", msg, re.IGNORECASE):
        return {
            "workflowId": "wf.governance.evolution",
            "workflowName": "自进化工作流工坊（周日高阈值复盘）",
            "matchType": "builtin",
            "confidence": 0.94,
            "reply": "已在右侧为您打开「自进化工作流工坊」，可查看每周周日高阈值复盘报告、审批候选工作流转正，或管理已上线 L1 工作流的启停与回滚。",
            "docLinks": [],
            "canvas": {"widget": "evolution", "title": "工作流工坊（自进化审批）", "props": {}},
            "data": {},
        }

    # 6.8 Tier 3 Governed Computer Use Sandbox Fallback
    if URL_EXTRACT_RE.search(msg) or re.search(
        r"(受控浏览器|浏览器兜底|computer\s*use|沙盒浏览器|网页兜底|打开白名单网页|抓拍网页)",
        msg,
        re.IGNORECASE,
    ):
        cu_task = start_computer_use_task_flow(
            prompt=msg,
            target_url="",
            operator=operator,
            role=role,
            store=store,
            data_dir=export_dir.parent,
        )
        tid = cu_task["id"]
        return {
            "workflowId": "wf.computer_use.sandbox",
            "workflowName": "受控浏览器沙盒兜底（Tier 3）",
            "matchType": "computer_use",
            "confidence": 0.95,
            "reply": (
                f"{cu_task['auditSummary']}\n"
                f"任务编号 {tid} 已在右侧受控浏览器沙盒面板展开；点击 {tid} 也可弹窗离线预览全部截图与导出表格。"
            ),
            "docLinks": [{"docType": "computer_use_artifact", "docId": tid, "label": tid}],
            "canvas": {
                "widget": "computer_use",
                "title": f"受控沙盒 · {tid}",
                "props": {"taskId": tid},
            },
            "data": cu_task,
        }

    # 7. Taobao / 1688 screenshot purchase intent (text fallback or open workbench)
    if re.search(r"(淘宝|1688|拼多多|京东|截图采购|截图入库|实付款)", msg, re.IGNORECASE):
        if re.search(r"(订单编号|实付款|实付)", msg):
            data = ingest_screenshot_purchase_flow(
                image_bytes=None,
                image_filename="",
                fallback_text=msg,
                target_mode="po_and_receipt",
                approval_mode=approval_mode if approval_mode in (1, 2, 3) else 2,
                operator=operator,
                role=role,
                erp=erp,
                store=store,
                vault=vault,
                gateway=gateway,
                upload_dir=export_dir.parent / "uploads",
            )
            rec_id = data["id"]
            return {
                "workflowId": "wf.purchase.taobao_screenshot",
                "workflowName": "淘宝/1688 采购截图转入库",
                "matchType": "builtin",
                "confidence": 0.94,
                "reply": f"已按淘宝/电商采购文本生成草稿 {rec_id}（实付 ¥{data['paidAmount']}），右侧已打开核对与入库工作台。",
                "docLinks": [{"docType": "screenshot_purchase", "docId": rec_id, "label": rec_id}],
                "canvas": {"widget": "screenshot", "title": f"淘宝截图入库 · {rec_id}", "props": {"recordId": rec_id}},
                "data": data,
            }
        return {
            "workflowId": "wf.purchase.taobao_screenshot",
            "workflowName": "淘宝/1688 采购截图转入库",
            "matchType": "builtin",
            "confidence": 0.90,
            "reply": "已在右侧唤出「淘宝截图转采购入库」工作台，您可以直接在下方聊天框拖入/上传采购截图，或在右侧上传识别。",
            "docLinks": [],
            "canvas": {"widget": "screenshot", "title": "淘宝截图转采购入库", "props": {}},
            "data": {},
        }

    # 8. Purchase Order intent (skip pure analytics/export queries without quantities so L3/L2 handles them)
    if re.search(r"(采购单|采购订单|向.+采购|供应商采购|进货单)", msg, re.IGNORECASE) and not (
        ANALYTICS_QUERY_RE.search(msg) and not QTY_HINT_RE.search(msg)
    ):
        if QTY_HINT_RE.search(msg):
            data = create_order_flow(
                order_type="purchase_order",
                message=msg,
                file_name="",
                file_bytes=None,
                partner_id_override=customer_id,
                external_po_no_override="",
                transaction_date_override="",
                requested_approval_mode=approval_mode if approval_mode in (1, 2, 3) else None,
                operator=operator,
                role=role,
                idempotency_key=idem,
                erp=erp,
                store=store,
                vault=vault,
                gateway=gateway,
                export_dir=export_dir,
                attachments_dir=export_dir.parent / "attachments",
            )
            oid = data["erpOrderId"]
            return {
                "workflowId": "wf.purchase.order",
                "workflowName": "采购订单起草与审批",
                "matchType": "builtin",
                "confidence": 0.94,
                "reply": (
                    f"已为您起草采购订单 {oid}（供应商：{data['order']['partnerName']}，合计 ¥{data['order']['grandTotal']}）。"
                    f"右侧已展开采购单工作台等待您核对确认，点击 {oid} 可直接弹窗预览正式 PDF/Excel。"
                ),
                "docLinks": [{"docType": "purchase_order", "docId": oid, "label": oid}],
                "canvas": {
                    "widget": "orders",
                    "title": f"采购订单 · {oid}",
                    "props": {"orderType": "purchase_order", "orderId": oid},
                },
                "visualPlan": build_order_visual_plan(data),
                "data": data,
            }
        return {
            "workflowId": "wf.purchase.order",
            "workflowName": "采购订单起草与审批",
            "matchType": "builtin",
            "confidence": 0.88,
            "reply": "已在右侧打开「采购订单」工作台；您也可以直接告诉我供应商、商品名和数量（例如：向江苏精工工具制造厂采购 80把 14mm梅花扳手）。",
            "docLinks": [],
            "canvas": {"widget": "orders", "title": "采购订单工作台", "props": {"orderType": "purchase_order"}},
            "data": {},
        }

    # 9. Sales Order intent (skip pure analytics/export queries without quantities)
    if re.search(
        r"(销售单|销售订单|中英对照|客户下单|客户采购单|下单|purchase\s+order|\bpo\s*#|\bpo\s*no)",
        msg,
        re.IGNORECASE,
    ) and not (ANALYTICS_QUERY_RE.search(msg) and not QTY_HINT_RE.search(msg)):
        if QTY_HINT_RE.search(msg):
            data = create_order_flow(
                order_type="sales_order",
                message=msg,
                file_name="",
                file_bytes=None,
                partner_id_override=customer_id,
                external_po_no_override="",
                transaction_date_override="",
                requested_approval_mode=approval_mode if approval_mode in (1, 2, 3) else None,
                operator=operator,
                role=role,
                idempotency_key=idem,
                erp=erp,
                store=store,
                vault=vault,
                gateway=gateway,
                export_dir=export_dir,
                attachments_dir=export_dir.parent / "attachments",
            )
            oid = data["erpOrderId"]
            return {
                "workflowId": "wf.sales.po_to_bilingual_so",
                "workflowName": "多格式/英文来单转中英销售单",
                "matchType": "builtin",
                "confidence": 0.94,
                "reply": (
                    f"已为您生成中英对照销售订单 {oid}（客户：{data['order']['partnerName']}，合计 ¥{data['order']['grandTotal']}）。"
                    f"右侧已唤出销售单工作台供您核对修改与审批，点击单号 {oid} 可直接弹窗预览正式 PDF 与 Excel。"
                ),
                "docLinks": [{"docType": "sales_order", "docId": oid, "label": oid}],
                "canvas": {
                    "widget": "orders",
                    "title": f"销售订单 · {oid}",
                    "props": {"orderType": "sales_order", "orderId": oid},
                },
                "visualPlan": build_order_visual_plan(data),
                "data": data,
            }
        return {
            "workflowId": "wf.sales.po_to_bilingual_so",
            "workflowName": "多格式/英文来单转中英销售单",
            "matchType": "builtin",
            "confidence": 0.88,
            "reply": "已在右侧打开「中英销售单」工作台；您可以直接把客户发来的英文/中文 Word、PDF、Excel 采购单拖到下方聊天框，或直接说出客户与商品明细。",
            "docLinks": [],
            "canvas": {"widget": "orders", "title": "中英销售单工作台", "props": {"orderType": "sales_order"}},
            "data": {},
        }

    # 10. Quotation intent (explicit keyword OR has customer + quantity; skip pure analytics/export queries)
    if (
        re.search(r"(报价|询价|报个价|quote|quotation)", msg, re.IGNORECASE)
        or (QTY_HINT_RE.search(msg) and re.search(r"(客户|螺栓|螺母|扳手|钻头)", msg))
    ) and not (ANALYTICS_QUERY_RE.search(msg) and not QTY_HINT_RE.search(msg)):
        if QTY_HINT_RE.search(msg):
            try:
                data = run_quotation_walking_skeleton(
                    message=msg,
                    customer_id_override=customer_id,
                    requested_approval_mode=approval_mode if approval_mode in (1, 2, 3) else None,
                    operator=operator,
                    role=role,
                    idempotency_key=idem,
                    erp=erp,
                    store=store,
                    vault=vault,
                    gateway=gateway,
                    export_dir=export_dir,
                )
            except ErpAdapterError:
                raise
            qid = data["erpQuotationId"]
            return {
                "workflowId": "wf.sales.quotation",
                "workflowName": "客户等级询价与报价单",
                "matchType": "builtin",
                "confidence": 0.96,
                "reply": (
                    f"{data['assistantReply']}\n"
                    f"右侧已自动展开报价单工作台，支持手动改价/切换三模式/提交经理；点击 {qid} 可直接弹窗预览正式 PDF 与表格。"
                ),
                "docLinks": [{"docType": "quotation", "docId": qid, "label": qid}],
                "canvas": {"widget": "quotation", "title": f"报价单 · {qid}", "props": {"quotationId": qid}},
                "visualPlan": build_quotation_visual_plan(data),
                "data": data,
            }
        return {
            "workflowId": "wf.sales.quotation",
            "workflowName": "客户等级询价与报价单",
            "matchType": "builtin",
            "confidence": 0.90,
            "reply": "已为您匹配「客户等级询价与报价单」工作流并打开右侧报价工作台。请补充客户名称与商品数量（例如：给客户A报价 100件 M8x30内六角螺栓，10把 14mm梅花扳手），或直接上传询价表格。",
            "docLinks": [],
            "canvas": {"widget": "quotation", "title": "智能询价报价工作台", "props": {}},
            "data": {},
        }

    # 10.5 Boss-approved Evolved L1 Workflows (promoted from weekly Sunday reflection!)
    evolved_hit = match_evolved_l1_workflow(
        prompt=msg,
        operator=operator,
        role=role,
        store=store,
    )
    if evolved_hit:
        ewf = evolved_hit["workflow"]
        plan_rec = evolved_hit["planRecord"]
        return {
            "workflowId": ewf["id"],
            "workflowName": f"{ewf['name']}（已转正 L1）",
            "matchType": "evolved_l1",
            "confidence": evolved_hit["confidence"],
            "reply": (
                f"已命中老板批准转正的企业级自进化 L1 工作流「{ewf['name']}」（v{ewf['version']}，累计命中 {ewf['hitCount']} 次）。"
                "右侧已按固化模板拆解好执行步骤并完成实时权限预检，请核对后点击「确认执行」。"
            ),
            "docLinks": mentioned_links,
            "canvas": {
                "widget": "dynamic_plan",
                "title": f"L1自进化 · {ewf['name'][:14]}",
                "props": {"intentId": plan_rec["id"]},
            },
            "data": plan_rec,
        }

    # 11. Unmatched intent -> v2-Batch 4 L2 Dynamic Planner (records intent memory + generates governed Plan Card!)
    plan_rec = create_or_reanalyze_dynamic_plan(
        prompt=msg,
        operator=operator,
        role=role,
        store=store,
        vault=vault,
        gateway=gateway,
    )
    plan = plan_rec["plan"]
    is_clarify = bool(plan.get("needsClarification"))
    reply_text = (
        plan.get("summary")
        or (
            "您的需求暂未命中内置固定工作流，且部分条件较宽泛，请在右侧先补充具体范围。"
            if is_clarify
            else f"未命中内置固定工作流，已写入意图记忆库并在右侧生成动态执行计划「{plan.get('title', '')}」，请核对步骤后点「确认执行」或「不对，重新分析」。"
        )
    )
    return {
        "workflowId": "",
        "workflowName": "动态规划器（未命中内置工作流）",
        "matchType": "clarifying" if is_clarify else "dynamic_plan",
        "confidence": 0.0,
        "reply": reply_text,
        "docLinks": mentioned_links,
        "suggestedWorkflows": BUILTIN_WORKFLOWS[:6],
        "canvas": {
            "widget": "dynamic_plan",
            "title": f"动态计划 · {plan.get('title', plan_rec['id'])[:16]}",
            "props": {"intentId": plan_rec["id"]},
        },
        "data": plan_rec,
    }
