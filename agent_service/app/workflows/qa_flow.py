"""Tier-R Conversational Operational Q&A Engine: zero-hallucination answers for historical unshipped backorders, multi-parcel tracking lookup, and conversational parcel binding."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from ..erp.port import ErpAdapter
from ..storage import AgentStore
from .fulfillment_flow import add_parcels_flow, lookup_tracking_flow

FULL_DATE_RE = re.compile(r"\b(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\b")
CN_MONTH_DAY_RE = re.compile(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[号日]?")
DASH_MONTH_DAY_RE = re.compile(r"(?<!\d)(\d{1,2})-(\d{1,2})(?!\d)")
SO_ID_RE = re.compile(r"\b(SAL-ORD-[A-Za-z0-9\-]+)\b", re.IGNORECASE)
TRACKING_RE = re.compile(r"\b((?:SF|ZTO|YT|YTO|STO|YD|JD|DB|KY|EMS)[A-Za-z0-9]{4,24}|[A-Z]{2}\d{6,20})\b", re.IGNORECASE)

CARRIER_KEYWORDS = [
    ("顺丰", "顺丰速运"),
    ("sf", "顺丰速运"),
    ("德邦", "德邦快递"),
    ("中通", "中通快递"),
    ("圆通", "圆通速递"),
    ("申通", "申通快递"),
    ("韵达", "韵达快递"),
    ("跨越", "跨越速运"),
    ("京东", "京东物流"),
    ("安能", "安能物流"),
    ("货拉拉", "货拉拉"),
    ("自送", "公司自送"),
]

BACKORDER_STATUS_CN = {
    "waiting_restock": "缺货待采（准备后续补货再发）",
    "po_in_transit": "采购在途（到货后补发）",
    "ready_to_reship": "已到货待补发",
    "fulfilled": "已全部补发完毕",
    "closed_cancelled": "客户取消余量（不再补发）",
}


def _extract_date_filters(question: str) -> tuple[str | None, str | None]:
    q = question or ""
    m_full = FULL_DATE_RE.search(q)
    if m_full:
        y, mo, d = int(m_full.group(1)), int(m_full.group(2)), int(m_full.group(3))
        return f"{y:04d}-{mo:02d}-{d:02d}", None
    if "今天" in q or "今日" in q:
        return date.today().isoformat(), None
    if "昨天" in q or "昨日" in q:
        return (date.today() - timedelta(days=1)).isoformat(), None
    m_cn = CN_MONTH_DAY_RE.search(q)
    if m_cn:
        mo, d = int(m_cn.group(1)), int(m_cn.group(2))
        return None, f"{mo:02d}-{d:02d}"
    m_dash = DASH_MONTH_DAY_RE.search(q)
    if m_dash:
        mo, d = int(m_dash.group(1)), int(m_dash.group(2))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return None, f"{mo:02d}-{d:02d}"
    return None, None


def _extract_customer_filter(question: str, customers: list[dict[str, Any]]) -> str | None:
    low = (question or "").lower()
    for cust in customers:
        tokens = [cust["id"], cust["label"], *(cust.get("aliases") or [])]
        if any(tok and tok.lower() in low for tok in tokens):
            return cust["id"]
    return None


def _detect_carrier(text: str) -> str:
    low = (text or "").lower()
    for kw, name in CARRIER_KEYWORDS:
        if kw in low:
            return name
    return "顺丰速运"


def answer_operational_question(
    *,
    question: str,
    operator: str,
    role: str,
    erp: ErpAdapter,
    store: AgentStore,
) -> dict[str, Any]:
    """Answer operational queries deterministically from Tier-R backorder, shipment, parcel, and after-sales tables."""
    q = (question or "").strip()
    opts = erp.get_order_options(operator=operator, role=role, order_type="sales_order")
    customers = opts.get("customers") or []

    so_m = SO_ID_RE.search(q)
    so_id = so_m.group(1).upper() if so_m else None
    tracking_tokens = TRACKING_RE.findall(q)
    order_date, month_day = _extract_date_filters(q)
    customer_id = _extract_customer_filter(q, customers)

    # 1. Conversational quick parcel binding: "给 SAL-ORD-xxx 绑定/录入顺丰单号 SF1001、SF1002"
    if so_id and tracking_tokens and any(k in q for k in ("绑定", "录入", "补录", "添加", "登记")):
        carrier = _detect_carrier(q)
        created = add_parcels_flow(
            sales_order_id=so_id,
            shipment_id="",
            parcels=[{"carrierName": carrier, "trackingNo": t} for t in tracking_tokens],
            operator=operator,
            role=role,
            store=store,
        )
        nums = "、".join(c["trackingNo"] for c in created)
        return {
            "intent": "bind_parcels",
            "toolUsed": "add_order_parcels",
            "filters": {"salesOrderId": so_id, "carrier": carrier},
            "records": created,
            "answer": f"已为销售单 `{so_id}` 成功登记 {len(created)} 个【{carrier}】快递单号：{nums}（仅存系统物流台账，不会印在销售订单模板上）。",
        }

    # 2. Tracking reverse lookup (when user asks about a tracking number)
    if tracking_tokens and any(k in q for k in ("快递", "单号", "物流", "哪单", "谁的", "查")):
        results = []
        lines: list[str] = []
        for tok in tracking_tokens:
            res = lookup_tracking_flow(tracking_no=tok, store=store)
            for item in res["matches"]:
                results.append(item)
                so_info = item.get("salesOrder") or {}
                pcl = item["parcel"]
                lines.append(
                    f"- 快递单号 `{pcl['trackingNo']}`（{pcl['carrierName']}，包裹 {pcl['parcelSeq']}）→ 对应销售单 `{pcl['salesOrderId']}`"
                    f"（客户：{so_info.get('customerName', '-')}，下单日：{so_info.get('orderDate', '-')}，发货日：{pcl['shippedAt']}）"
                    + (f"，内装：{pcl['packedItemsSummary']}" if pcl.get("packedItemsSummary") else "")
                )
        if not results:
            return {
                "intent": "tracking_lookup",
                "toolUsed": "lookup_tracking",
                "filters": {"trackingNumbers": tracking_tokens},
                "records": [],
                "answer": f"未在物流台账中找到快递单号 {', '.join(tracking_tokens)} 的关联记录。",
            }
        return {
            "intent": "tracking_lookup",
            "toolUsed": "lookup_tracking",
            "filters": {"trackingNumbers": tracking_tokens},
            "records": results,
            "answer": f"已通过快递单号反查到 {len(results)} 条匹配记录：\n" + "\n".join(lines),
        }

    # 3. Order courier list query ("某笔单发了几个快递 / 快递号是多少")
    if any(k in q for k in ("快递", "物流", "包裹", "单号")) and not any(k in q for k in ("没发", "未发", "欠货", "补发", "缺货")):
        target_so = so_id
        if not target_so:
            all_orders = store.list_order_records(order_type="sales_order", limit=50)
            for o in all_orders:
                od = o["payload"].get("transactionDate", "")
                date_ok = (not order_date or od == order_date) and (not month_day or od.endswith(f"-{month_day}"))
                cust_ok = not customer_id or o["partnerId"] == customer_id
                if date_ok and cust_ok:
                    target_so = o["erpOrderId"]
                    break
        parcels = store.list_parcels(sales_order_id=target_so) if target_so else store.list_parcels()
        if not parcels:
            return {
                "intent": "order_parcels",
                "toolUsed": "list_parcels",
                "filters": {"salesOrderId": target_so, "customerId": customer_id, "orderDate": order_date or month_day},
                "records": [],
                "answer": f"销售单 `{target_so or '指定条件'}` 目前尚未录入快递单号记录。",
            }
        bullet_lines = [
            f"- `{p['salesOrderId']}` | {p['carrierName']} `{p['trackingNo']}`（包裹 {p['parcelSeq']}，发货日 {p['shippedAt']}）"
            + (f" — {p['packedItemsSummary']}" if p.get("packedItemsSummary") else "")
            for p in parcels
        ]
        return {
            "intent": "order_parcels",
            "toolUsed": "list_parcels",
            "filters": {"salesOrderId": target_so},
            "records": parcels,
            "answer": f"共查到 {len(parcels)} 条关联快递记录：\n" + "\n".join(bullet_lines),
        }

    # 4. Primary Batch 4 Q&A: Unshipped / Backordered items ("几月几号哪一笔里面有什么物品当时是没发货的，准备后续再发的")
    wants_only_open = any(k in q for k in ("后续", "再发", "待补", "准备", "还没发", "欠货")) or not any(
        k in q for k in ("全部历史", "已取消")
    )
    records = store.query_backorders(
        sales_order_id=so_id,
        customer_id=customer_id,
        order_date=order_date,
        month_day=month_day,
        only_open=wants_only_open,
    )
    # If open query returned nothing on a specific date/order, also check closed/fulfilled backorders to give a truthful explanation
    closed_note = ""
    if not records and (order_date or month_day or so_id):
        all_for_filter = store.query_backorders(
            sales_order_id=so_id,
            customer_id=customer_id,
            order_date=order_date,
            month_day=month_day,
            only_open=False,
        )
        if all_for_filter:
            records = all_for_filter
            closed_note = "（注：该筛选条件下已无待补发欠货，以下为历史已结案/已取消记录）"

    after_sales = store.list_after_sales_records(sales_order_id=so_id) if so_id else []

    if not records:
        filter_desc = "、".join(
            p
            for p in [
                f"日期 {order_date or month_day}" if (order_date or month_day) else "",
                f"客户 {customer_id}" if customer_id else "",
                f"单号 {so_id}" if so_id else "",
            ]
            if p
        )
        return {
            "intent": "query_backorders",
            "toolUsed": "query_backorders",
            "filters": {"salesOrderId": so_id, "customerId": customer_id, "orderDate": order_date, "monthDay": month_day},
            "records": [],
            "afterSales": after_sales,
            "answer": f"按条件（{filter_desc or '全部未结欠货'}）核查欠货补发台账，目前没有尚未发货待补发的商品记录。",
        }

    lines = []
    for bo in records:
        st_cn = BACKORDER_STATUS_CN.get(bo["status"], bo["status"])
        en_part = f" / {bo['englishName']}" if bo.get("englishName") else ""
        lines.append(
            f"- 销售单 `{bo['salesOrderId']}`（下单日 {bo['orderDate']}，客户：{bo['customerName']}）：\n"
            f"  商品：**{bo['productName']}{en_part}**（`{bo['productId']}`）｜下单 {bo['orderedQty']}{bo['uom']}，已发 {bo['shippedQty']}{bo['uom']}，"
            f"**未发待补 {bo['backorderQty']}{bo['uom']}**｜状态：{st_cn}｜预计补发日：{bo['expectedReshipDate'] or '待定'}｜原因：{bo['shortageReason']}"
        )

    header = f"共查到 **{len(records)}** 条欠货/未发台账记录{closed_note}："
    if after_sales:
        header += f"（另查到 {len(after_sales)} 条售后补损/退货记录，已与欠货严格区分）"

    return {
        "intent": "query_backorders",
        "toolUsed": "query_backorders",
        "filters": {
            "salesOrderId": so_id,
            "customerId": customer_id,
            "orderDate": order_date,
            "monthDay": month_day,
            "onlyOpen": wants_only_open,
        },
        "records": records,
        "afterSales": after_sales,
        "answer": header + "\n" + "\n".join(lines),
    }
