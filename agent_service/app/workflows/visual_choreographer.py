"""v2-Batch 3 Visual Action Plan Choreographer.
Generates step-by-step deterministic visual choreography instructions for the independent
Ghost Cursor (both inside ERPNext Desk via copilot_embed/agent_ghost_cursor.js and inside
agent_web's Dynamic Canvas) — ALWAYS stopping before submit/confirm for human verification.
"""

from __future__ import annotations

import uuid
from typing import Any


def build_quotation_visual_plan(data: dict[str, Any]) -> dict[str, Any]:
    q = data.get("quotation") or {}
    qid = data.get("erpQuotationId") or q.get("id") or ""
    customer_name = q.get("customerName") or ""
    lines = q.get("lines") or []

    steps: list[dict[str, Any]] = [
        {
            "stepNo": 1,
            "action": "navigate",
            "label": f"打开报价单表单（{qid}）",
            "erpRoute": ["Form", "Quotation", qid],
            "erpFallbackNewDoc": "Quotation",
            "webSelector": "[data-agent-field='quotation-header']",
            "value": qid,
            "riskLevel": "read",
        },
        {
            "stepNo": 2,
            "action": "focus_and_type",
            "label": f"选定客户并匹配档位：{customer_name}（{q.get('priceList') or '默认档位'}）",
            "erpField": "party_name",
            "webSelector": "[data-agent-field='quotation-customer']",
            "value": customer_name,
            "riskLevel": "write_draft",
        },
    ]

    step_no = 3
    for idx, ln in enumerate(lines[:8]):
        pname = ln.get("productName") or ln.get("productId") or ""
        pcode = ln.get("productId") or ""
        qty = ln.get("quantity") or ""
        uom = ln.get("uom") or ""
        rate = ln.get("rate") or ""
        amount = ln.get("amount") or ""
        steps.append(
            {
                "stepNo": step_no,
                "action": "fill_child_row",
                "label": f"第 {idx + 1} 行定位商品：{pname}",
                "erpField": f"items[{idx}].item_code",
                "erpRowData": {
                    "idx": idx,
                    "itemCode": pcode,
                    "itemName": pname,
                    "qty": qty,
                    "uom": uom,
                    "rate": rate,
                    "amount": amount,
                },
                "webSelector": f"[data-agent-field='quotation-line-{idx}-product']",
                "value": pname,
                "riskLevel": "write_draft",
            }
        )
        step_no += 1
        steps.append(
            {
                "stepNo": step_no,
                "action": "focus_and_type",
                "label": f"第 {idx + 1} 行填入数量 {qty}{uom}、档位单价 ¥{rate}",
                "erpField": f"items[{idx}].rate",
                "erpRowData": {
                    "idx": idx,
                    "itemCode": pcode,
                    "itemName": pname,
                    "qty": qty,
                    "uom": uom,
                    "rate": rate,
                    "amount": amount,
                },
                "webSelector": f"[data-agent-field='quotation-line-{idx}-rate']",
                "value": str(rate),
                "riskLevel": "write_draft",
            }
        )
        step_no += 1

    steps.append(
        {
            "stepNo": step_no,
            "action": "api_notice",
            "label": f"已完成确定性合计核算：¥{q.get('grandTotal', '0.00')}（未触发自动提交）",
            "erpField": "grand_total",
            "webSelector": "[data-agent-field='quotation-total']",
            "value": f"¥{q.get('grandTotal', '0.00')}",
            "riskLevel": "read",
        }
    )
    step_no += 1

    steps.append(
        {
            "stepNo": step_no,
            "action": "await_confirm",
            "label": "所有明细已填入对应位置，虚拟鼠标停在确认/提交按钮旁，请人工核对后决定",
            "erpField": "__submit__",
            "webSelector": "[data-agent-field='quotation-confirm-bar']",
            "value": "",
            "riskLevel": "confirm_gate",
        }
    )

    return {
        "planId": f"VP-{uuid.uuid4().hex[:8].upper()}",
        "workflowId": "wf.sales.quotation",
        "title": f"报价单可视化填单演示 · {qid}",
        "requiresFinalConfirm": True,
        "visualOnly": True,
        "provesErpSuccess": False,
        "steps": steps,
    }


def build_order_visual_plan(data: dict[str, Any]) -> dict[str, Any]:
    order = data.get("order") or {}
    oid = data.get("erpOrderId") or order.get("id") or ""
    otype = data.get("orderType") or order.get("orderType") or "sales_order"
    doctype = "Sales Order" if otype == "sales_order" else "Purchase Order"
    type_cn = "中英对照销售单" if otype == "sales_order" else "采购订单"
    lines = order.get("lines") or []

    steps: list[dict[str, Any]] = [
        {
            "stepNo": 1,
            "action": "navigate",
            "label": f"切换到{type_cn}表单（{oid}）",
            "erpRoute": ["Form", doctype, oid],
            "erpFallbackNewDoc": doctype,
            "webSelector": "[data-agent-field='order-header']",
            "value": oid,
            "riskLevel": "read",
        },
        {
            "stepNo": 2,
            "action": "focus_and_type",
            "label": f"核对往来单位：{order.get('partnerName') or ''}",
            "erpField": "customer" if otype == "sales_order" else "supplier",
            "webSelector": "[data-agent-field='order-partner']",
            "value": order.get("partnerName") or "",
            "riskLevel": "write_draft",
        },
    ]

    step_no = 3
    for idx, ln in enumerate(lines[:6]):
        bilingual = ln.get("bilingualName") or ln.get("productName") or ln.get("productId") or ""
        steps.append(
            {
                "stepNo": step_no,
                "action": "fill_child_row",
                "label": f"第 {idx + 1} 行匹配中英品名：{bilingual} × {ln.get('quantity')}{ln.get('uom')}",
                "erpField": f"items[{idx}].item_code",
                "erpRowData": {
                    "idx": idx,
                    "itemCode": ln.get("productId") or "",
                    "itemName": bilingual,
                    "qty": ln.get("quantity") or "",
                    "uom": ln.get("uom") or "",
                    "rate": ln.get("rate") or "",
                    "amount": ln.get("amount") or "",
                },
                "webSelector": f"[data-agent-field='order-line-{idx}-product']",
                "value": bilingual,
                "riskLevel": "write_draft",
            }
        )
        step_no += 1

    steps.append(
        {
            "stepNo": step_no,
            "action": "await_confirm",
            "label": f"{type_cn}已填表完成（合计 ¥{order.get('grandTotal', '0.00')}），停在提交确认前等待人工核对",
            "erpField": "__submit__",
            "webSelector": "[data-agent-field='order-confirm-bar']",
            "value": "",
            "riskLevel": "confirm_gate",
        }
    )

    return {
        "planId": f"VP-{uuid.uuid4().hex[:8].upper()}",
        "workflowId": "wf.sales.po_to_bilingual_so" if otype == "sales_order" else "wf.purchase.order",
        "title": f"{type_cn}可视化填单演示 · {oid}",
        "requiresFinalConfirm": True,
        "steps": steps,
    }


def build_alerts_visual_plan(scan_data: dict[str, Any]) -> dict[str, Any]:
    s = scan_data.get("summary") or {}
    return {
        "planId": f"VP-{uuid.uuid4().hex[:8].upper()}",
        "workflowId": "wf.alerts.proactive",
        "title": "主动预警巡检可视化定位",
        "requiresFinalConfirm": False,
        "steps": [
            {
                "stepNo": 1,
                "action": "navigate",
                "label": "切至主动预警提醒中心",
                "erpRoute": ["List", "Item"],
                "webSelector": "[data-agent-field='alert-center-header']",
                "value": "",
                "riskLevel": "read",
            },
            {
                "stepNo": 2,
                "action": "api_notice",
                "label": f"巡检完成：检出 {s.get('lowStockCount', 0)} 条热销低库存、{s.get('orderSlaCount', 0)} 条超时订单",
                "erpField": "alert_summary",
                "webSelector": "[data-agent-field='alert-kpi-row']",
                "value": str(s.get("badgeTotal", 0)),
                "riskLevel": "read",
            },
        ],
    }


def build_screenshot_visual_plan(data: dict[str, Any]) -> dict[str, Any]:
    rec_id = data.get("id") or ""
    return {
        "planId": f"VP-{uuid.uuid4().hex[:8].upper()}",
        "workflowId": "wf.purchase.taobao_screenshot",
        "title": f"淘宝截图采购可视化核对 · {rec_id}",
        "requiresFinalConfirm": True,
        "visualOnly": True,
        "provesErpSuccess": False,
        "steps": [
            {
                "stepNo": 1,
                "action": "navigate",
                "label": f"打开淘宝截图采购草稿 {rec_id}",
                "erpRoute": ["List", "Purchase Order"],
                "webSelector": "[data-agent-field='screenshot-header']",
                "value": rec_id,
                "riskLevel": "read",
            },
            {
                "stepNo": 2,
                "action": "await_confirm",
                "label": f"已识别订单号 {data.get('externalOrderNo', '')}（实付 ¥{data.get('paidAmount', '0.00')}），停在审批入库前等待人工确认",
                "erpField": "__submit__",
                "webSelector": "[data-agent-field='screenshot-confirm-bar']",
                "value": "",
                "riskLevel": "confirm_gate",
            },
        ],
    }


def build_open_view_visual_plan(target: dict[str, Any]) -> dict[str, Any]:
    """Read-only navigation visual choreography (never clicks submit or proves ERP write)."""
    doctype = str(target.get("doctype") or "Quotation")
    docname = str(target.get("docname") or "")
    route = list(target.get("erpRoute") or (["Form", doctype, docname] if docname else ["List", doctype]))
    label = f"定位到 {doctype} {docname}".strip()
    return {
        "planId": f"VP-{uuid.uuid4().hex[:8].upper()}",
        "workflowId": "agent.open_erp_view",
        "title": label,
        "requiresFinalConfirm": False,
        "visualOnly": True,
        "provesErpSuccess": False,
        "steps": [
            {
                "stepNo": 1,
                "action": "navigate",
                "label": label,
                "erpRoute": route,
                "value": docname or doctype,
                "riskLevel": "read",
            },
        ],
    }
