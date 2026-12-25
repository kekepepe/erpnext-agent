"""Batch 6 Proactive Alert Engine:
1. Frequently-used / High-sales (ABC) low-stock alerts with exact Decimal ATP calculation
   (`available = stock + onOrder - committed`) & 1-click Agent PO drafting.
2. Urgent / Overdue unhandled order SLA alerts (Quotations, Sales Orders, Purchase Orders,
   Screenshot Purchases, and overdue Backorders) with fingerprint dedup, snooze, and auto-resolve.
"""

from __future__ import annotations

import math
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from ..erp.port import ErpAdapter, ErpAdapterError
from ..storage import AgentStore, utc_now_iso
from .approval_engine import build_approval_analysis, draft_results, finish_draft, start_draft
from .order_flow import _render_order_templates

URGENT_PATTERN = re.compile(r"(加急|紧急|急单|特急|立刻|马上|urgent|asap|rush|expedite)", re.IGNORECASE)


def _to_dec(val: Any, default: str = "0") -> Decimal:
    try:
        return Decimal(str(val if val is not None and str(val).strip() != "" else default))
    except InvalidOperation:
        return Decimal(default)


def _fmt_qty(val: Decimal) -> str:
    norm = val.normalize()
    if norm == norm.to_integral():
        return str(norm.quantize(Decimal("1")))
    text = format(norm, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _parse_iso_dt(val: str | None) -> datetime | None:
    if not val:
        return None
    raw = val.strip()
    if not raw:
        return None
    try:
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _parse_date(val: str | None) -> date | None:
    if not val:
        return None
    raw = val.strip()[:10]
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def _detect_urgency(payload: dict[str, Any], extra_texts: list[str] | None = None) -> bool:
    if str(payload.get("urgency") or "").strip().lower() == "urgent":
        return True
    blobs = [
        str(payload.get("remarks") or ""),
        str(payload.get("externalPoNo") or ""),
        *(extra_texts or []),
    ]
    for ln in payload.get("lines") or []:
        if isinstance(ln, dict):
            blobs.append(str(ln.get("remark") or ""))
            blobs.append(str(ln.get("englishRequirement") or ""))
    joined = " ".join(blobs)
    return bool(URGENT_PATTERN.search(joined))


def _compute_inventory_commitments(store: AgentStore, free_basis=frozenset()) -> tuple[dict[str, Decimal | None], dict[str, Decimal]]:
    """Return (committed_by_product, on_order_by_product) in stock UOM using exact Decimal."""
    # Track per (so_id, product_id) committed qty so SO remaining and backorder pool never double-count
    so_committed_pairs: dict[tuple[str, str], Decimal] = {}
    on_order: dict[str, Decimal] = {}
    # On a free-stock basis a lock has already been subtracted. Only charge its uncovered demand.
    covered = {}
    unknown = set()

    screenshots = store.list_screenshot_purchases(limit=200)
    received_po_ids = {
        s["linkedPoId"]
        for s in screenshots
        if s.get("status") == "received" and s.get("linkedPoId")
    }

    # Open screenshot purchases not yet received count as on-order
    for s in screenshots:
        if s.get("status") in ("draft", "pending_manager_approval"):
            for ln in s.get("lines") or []:
                pid = str(ln.get("productId") or "").strip()
                if not pid:
                    continue
                qty = _to_dec(ln.get("quantity"), "0")
                if qty > 0:
                    on_order[pid] = on_order.get(pid, Decimal("0")) + qty

    orders = store.list_order_records(limit=200)
    for rec in orders:
        oid = rec["erpOrderId"]
        otype = rec["orderType"]
        pkg = store.get_order_approval_package(oid) or {}
        stage = pkg.get("stage") or rec.get("status") or "draft"
        doc = rec.get("payload") or {}
        lines = doc.get("lines") or []

        if otype == "sales_order":
            if stage in ("cancelled", "closed"):
                continue
            for ln in lines:
                pid = str(ln.get("productId") or "").strip()
                if not pid:
                    continue
                conv = _to_dec(ln.get("conversionFactor"), "1")
                if conv <= 0:
                    conv = Decimal("1")
                rem = (_to_dec(ln["remainingQty"]) if ln.get("remainingQty") not in (None, "") else
                       _to_dec(ln.get("quantity")) - _to_dec(ln.get("deliveredQty", ln.get("shippedQty"))))
                rem_stock = max(Decimal("0"), rem * conv)
                if rem_stock > 0:
                    key = (oid, pid)
                    so_committed_pairs[key] = so_committed_pairs.get(key, Decimal(0)) + rem_stock
                    if pid in free_basis:
                        if ln.get("ownLockedQty") in (None, "") and stage != "draft":
                            unknown.add(key)
                        own = max(Decimal(0), _to_dec(ln.get("ownLockedQty")))
                        covered[key] = covered.get(key, Decimal(0)) + min(rem_stock, own)
        elif otype == "purchase_order":
            if oid in received_po_ids or stage in ("cancelled", "closed", "received"):
                continue
            if stage in ("draft", "pending_manager_approval", "confirmed"):
                for ln in lines:
                    pid = str(ln.get("productId") or "").strip()
                    if not pid:
                        continue
                    qty_req = _to_dec(ln.get("stockQtyRequired"), ln.get("quantity") or "0")
                    if qty_req > 0:
                        on_order[pid] = on_order.get(pid, Decimal("0")) + qty_req

    for bo in store.query_backorders(only_open=True):
        pid = str(bo.get("productId") or "").strip()
        so_id = str(bo.get("salesOrderId") or "").strip()
        bo_qty = _to_dec(bo.get("backorderQty"), "0")
        if pid and bo_qty > 0:
            key = (so_id, pid)
            if pid in free_basis and key not in so_committed_pairs:
                if bo.get("ownLockedQty") in (None, ""):
                    unknown.add(key)
                covered[key] = min(bo_qty, max(Decimal(0), _to_dec(bo.get("ownLockedQty"))))
            so_committed_pairs[key] = max(so_committed_pairs.get(key, Decimal("0")), bo_qty)

    committed: dict[str, Decimal | None] = {}
    for key, qty in so_committed_pairs.items():
        pid = key[1]
        committed[pid] = committed.get(pid, Decimal(0)) + qty - covered.get(key, Decimal(0))
    for _, pid in unknown:
        committed[pid] = None

    return committed, on_order


def build_alert_summary(store: AgentStore) -> dict[str, Any]:
    all_alerts = store.list_alerts(status="all", limit=300)
    open_alerts = [a for a in all_alerts if a["status"] == "open"]
    snoozed_alerts = [a for a in all_alerts if a["status"] == "snoozed"]
    resolved_alerts = [a for a in all_alerts if a["status"] == "resolved"]
    wakeups = store.list_wakeup_todos(only_open=True)

    return {
        "openTotal": len(open_alerts),
        "criticalCount": sum(1 for a in open_alerts if a["severity"] == "critical"),
        "lowStockCount": sum(1 for a in open_alerts if a["category"] == "low_stock"),
        "orderSlaCount": sum(1 for a in open_alerts if a["category"] == "order_sla"),
        "backorderOverdueCount": sum(1 for a in open_alerts if a["category"] == "backorder_overdue"),
        "openWakeupCount": len(wakeups),
        "badgeTotal": len(open_alerts) + len(wakeups),
        "snoozedCount": len(snoozed_alerts),
        "resolvedCount": len(resolved_alerts),
    }


def scan_alerts_flow(
    *,
    operator: str,
    role: str,
    erp: ErpAdapter,
    store: AgentStore,
    now_iso: str | None = None,
) -> dict[str, Any]:
    """Run deterministic low-stock (ABC / frequently-used) + urgent/overdue order SLA scan."""
    now_dt = _parse_iso_dt(now_iso) if now_iso else datetime.now(timezone.utc).replace(microsecond=0)
    if now_dt is None:
        now_dt = datetime.now(timezone.utc).replace(microsecond=0)
    eff_now_iso = now_dt.replace(microsecond=0).isoformat()
    today_date = now_dt.date()

    rules = store.get_alert_rules()
    abc_classes = {str(c).upper() for c in (rules.get("abcClasses") or ["A", "B"])}
    include_freq = bool(rules.get("includeFrequentlyUsed", True))
    include_c_min = bool(rules.get("includeCWithMinStock", False))
    safety_days = max(0, int(rules.get("safetyDays", 3)))
    restock_target_days = max(safety_days + 1, int(rules.get("restockTargetDays", 14)))
    urgent_sla_h = max(Decimal("0.25"), _to_dec(rules.get("urgentSlaHours", 2), "2"))
    normal_sla_h = max(Decimal("1"), _to_dec(rules.get("normalSlaHours", 24), "24"))
    pending_sla_h = max(Decimal("0.5"), _to_dec(rules.get("pendingApprovalSlaHours", 8), "8"))
    enable_bo_overdue = bool(rules.get("enableBackorderOverdue", True))

    active_fingerprints: set[str] = set()
    upserted: list[dict[str, Any]] = []

    # 1. Frequently-used / High-sales (ABC) Low-Stock Scan
    options = erp.get_order_options(operator=operator, role=role, order_type="purchase_order")
    products = options.get("products") or []
    suppliers_by_id = {s["id"]: s for s in (options.get("suppliers") or [])}
    free_basis = {p["id"] for p in products if p.get("freeAvailableQty") not in (None, "")}
    committed_map, on_order_map = _compute_inventory_commitments(store, free_basis)

    for prod in products:
        pid = prod["id"]
        abc = str(prod.get("abcClass") or "C").upper()
        is_freq = bool(prod.get("isFrequentlyUsed", False))
        min_stock = _to_dec(prod.get("minStockQty"), "0")
        avg_daily = _to_dec(prod.get("avgDailySales"), "0")
        lead_days = max(1, int(prod.get("leadTimeDays") or 5))

        eligible = (abc in abc_classes) or (include_freq and is_freq) or (include_c_min and min_stock > 0)
        if not eligible:
            continue

        field = "freeAvailableQty" if pid in free_basis else "stockQty"
        if prod.get(field) in (None, "") or committed_map.get(pid, 0) is None:
            # Lack of evidence neither justifies buying nor resolving an existing alert.
            active_fingerprints.add(f"low_stock:{pid}")
            continue
        stock_qty = _to_dec(prod[field])
        stock_label = "自由库存" if pid in free_basis else "现存"
        on_order_qty = on_order_map.get(pid, Decimal("0"))
        committed_qty = committed_map.get(pid, Decimal("0"))
        available_qty = stock_qty + on_order_qty - committed_qty

        dynamic_threshold = avg_daily * Decimal(lead_days + safety_days)
        threshold = max(min_stock, dynamic_threshold)
        if threshold <= 0 or available_qty > threshold:
            continue

        severity = "critical" if (available_qty <= 0 or available_qty < (threshold * Decimal("0.5"))) else "warning"
        target_level = max(
            threshold + avg_daily * Decimal(max(1, restock_target_days - lead_days)),
            threshold * Decimal("1.5"),
            min_stock * Decimal("2"),
        )
        raw_need = max(Decimal("1"), target_level - available_qty)
        suggested_qty = Decimal(str(math.ceil(float(raw_need))))

        pref_sup_id = str(prod.get("preferredSupplier") or "SUP-01")
        if pref_sup_id not in suppliers_by_id and suppliers_by_id:
            pref_sup_id = next(iter(suppliers_by_id.keys()))
        pref_sup_name = suppliers_by_id.get(pref_sup_id, {}).get("label", pref_sup_id)

        days_cover = (
            str((available_qty / avg_daily).quantize(Decimal("0.1")))
            if avg_daily > 0 and available_qty > 0
            else ("0.0" if avg_daily > 0 else "N/A")
        )
        fp = f"low_stock:{pid}"
        active_fingerprints.add(fp)
        tags = []
        if abc in abc_classes:
            tags.append(f"{abc}类热销")
        if is_freq:
            tags.append("常用件")
        tag_str = "/".join(tags) or "重点监控"

        title = f"[{tag_str}低库存] {prod['label']} ({pid})"
        msg = (
            f"可用库存 {_fmt_qty(available_qty)}{prod['uom']}（{stock_label} {_fmt_qty(stock_qty)} + 在途 {_fmt_qty(on_order_qty)} - 已占 {_fmt_qty(committed_qty)}）"
            f"已低于安全阈值 {_fmt_qty(threshold)}{prod['uom']}（日均销 {_fmt_qty(avg_daily)}、货期 {lead_days} 天）。"
            f"建议立即向 {pref_sup_name} 补货 {_fmt_qty(suggested_qty)}{prod['uom']}。"
        )
        alert = store.upsert_alert_by_fingerprint(
            alert_id=f"ALT-{uuid.uuid4().hex[:8].upper()}",
            fingerprint=fp,
            category="low_stock",
            severity=severity,
            title=title,
            message=msg,
            target_role="purchase_clerk",
            entity_type="product",
            entity_id=pid,
            payload={
                "productId": pid,
                "productName": prod["label"],
                "uom": prod["uom"],
                "abcClass": abc,
                "isFrequentlyUsed": is_freq,
                "stockQty": _fmt_qty(stock_qty),
                "stockBasis": field,
                "onOrderQty": _fmt_qty(on_order_qty),
                "committedQty": _fmt_qty(committed_qty),
                "availableQty": _fmt_qty(available_qty),
                "minStockQty": _fmt_qty(min_stock),
                "avgDailySales": _fmt_qty(avg_daily),
                "leadTimeDays": lead_days,
                "safetyDays": safety_days,
                "thresholdQty": _fmt_qty(threshold),
                "daysOfCover": days_cover,
                "suggestedRestockQty": _fmt_qty(suggested_qty),
                "preferredSupplierId": pref_sup_id,
                "preferredSupplierName": pref_sup_name,
                "costPrice": str(prod.get("costPrice") or "0.00"),
            },
            now_iso=eff_now_iso,
        )
        upserted.append(alert)

    # 2. Urgent / Overdue Quotations SLA Scan
    for q in store.list_quotation_records(limit=200):
        qid = q["erpQuotationId"]
        pkg = store.get_approval_package(qid) or {}
        stage = pkg.get("stage") or q.get("status") or "draft"
        if stage in ("confirmed", "cancelled", "closed"):
            continue
        created_dt = _parse_iso_dt(q.get("createdAt")) or now_dt
        elapsed_h = max(Decimal("0"), Decimal(str((now_dt - created_dt).total_seconds() / 3600.0))).quantize(Decimal("0.1"))
        doc = q.get("payload") or {}
        is_urgent = _detect_urgency(doc, [q.get("sourceMessage", "")])
        sla_h = urgent_sla_h if is_urgent else (pending_sla_h if stage == "pending_manager_approval" else normal_sla_h)
        if elapsed_h < sla_h:
            continue

        fp = f"order_sla:quotation:{qid}"
        active_fingerprints.add(fp)
        severity = "critical" if (is_urgent or elapsed_h >= sla_h * Decimal("2")) else "warning"
        stage_cn = "待经理审批" if stage == "pending_manager_approval" else "报价草稿未提交"
        target_role = "sales_manager" if stage == "pending_manager_approval" else "sales_clerk"
        title = f"[{'加急' if is_urgent else '超时'}报价未处理] {qid} · {q['customerName']}"
        msg = (
            f"报价单 {qid}（{stage_cn}，合计 ¥{doc.get('grandTotal', '0.00')}）已等待 {elapsed_h} 小时，"
            f"超出 {'加急' if is_urgent else '常规'} SLA 阈值（{sla_h}h），请尽快核对处理。"
        )
        alert = store.upsert_alert_by_fingerprint(
            alert_id=f"ALT-{uuid.uuid4().hex[:8].upper()}",
            fingerprint=fp,
            category="order_sla",
            severity=severity,
            title=title,
            message=msg,
            target_role=target_role,
            entity_type="quotation",
            entity_id=qid,
            payload={
                "orderId": qid,
                "entityLabel": "报价单",
                "partnerName": q["customerName"],
                "stage": stage,
                "isUrgent": is_urgent,
                "elapsedHours": str(elapsed_h),
                "slaHours": str(sla_h),
                "grandTotal": str(doc.get("grandTotal") or "0.00"),
                "targetTab": "quotation",
            },
            now_iso=eff_now_iso,
        )
        upserted.append(alert)

    # 3. Urgent / Overdue Sales Orders & Purchase Orders SLA Scan
    for rec in store.list_order_records(limit=200):
        oid = rec["erpOrderId"]
        otype = rec["orderType"]
        pkg = store.get_order_approval_package(oid) or {}
        stage = pkg.get("stage") or rec.get("status") or "draft"
        doc = rec.get("payload") or {}
        created_dt = _parse_iso_dt(rec.get("createdAt")) or now_dt
        elapsed_h = max(Decimal("0"), Decimal(str((now_dt - created_dt).total_seconds() / 3600.0))).quantize(Decimal("0.1"))
        is_urgent = _detect_urgency(doc, [rec.get("sourceMessage", "")])
        delivery_date = _parse_date(doc.get("deliveryDate"))
        entity_label = "销售订单" if otype == "sales_order" else "采购订单"

        trigger_reason = ""
        severity = "warning"
        target_role = "sales_clerk" if otype == "sales_order" else "purchase_clerk"
        target_tab = "orders"
        sla_h = urgent_sla_h if is_urgent else (pending_sla_h if stage == "pending_manager_approval" else normal_sla_h)

        if stage in ("draft", "pending_manager_approval"):
            if elapsed_h >= sla_h:
                stage_cn = "待经理复核" if stage == "pending_manager_approval" else "草稿未提交"
                trigger_reason = f"{entity_label}处于「{stage_cn}」已等待 {elapsed_h} 小时（阈值 {sla_h}h）"
                severity = "critical" if (is_urgent or elapsed_h >= sla_h * Decimal("2")) else "warning"
                if stage == "pending_manager_approval":
                    target_role = "sales_manager" if otype == "sales_order" else "purchase_manager"
        elif stage == "confirmed" and otype == "sales_order":
            remaining_total = sum(
                (_to_dec(ln.get("remainingQty"), "0") for ln in (doc.get("lines") or [])),
                Decimal("0"),
            )
            if remaining_total > 0:
                if delivery_date and delivery_date < today_date:
                    overdue_days = (today_date - delivery_date).days
                    trigger_reason = (
                        f"已逾期交期 {overdue_days} 天（交期 {delivery_date.isoformat()}），仍有 {_fmt_qty(remaining_total)} 件未发"
                    )
                    severity = "critical" if (is_urgent or overdue_days >= 2) else "warning"
                    target_role = "warehouse_clerk"
                    target_tab = "fulfillment"
                elif is_urgent and elapsed_h >= urgent_sla_h:
                    trigger_reason = (
                        f"加急销售单已确认 {elapsed_h} 小时仍余 {_fmt_qty(remaining_total)} 件未发（加急阈值 {urgent_sla_h}h）"
                    )
                    severity = "critical"
                    target_role = "warehouse_clerk"
                    target_tab = "fulfillment"

        if not trigger_reason:
            continue

        fp = f"order_sla:{otype}:{oid}"
        active_fingerprints.add(fp)
        prefix = "加急" if is_urgent else "超时/逾期"
        title = f"[{prefix}{entity_label}] {oid} · {rec['partnerName']}"
        msg = f"{title}：{trigger_reason}。请立即跟进处理。"
        alert = store.upsert_alert_by_fingerprint(
            alert_id=f"ALT-{uuid.uuid4().hex[:8].upper()}",
            fingerprint=fp,
            category="order_sla",
            severity=severity,
            title=title,
            message=msg,
            target_role=target_role,
            entity_type=otype,
            entity_id=oid,
            payload={
                "orderId": oid,
                "orderType": otype,
                "entityLabel": entity_label,
                "partnerName": rec["partnerName"],
                "externalPoNo": rec.get("externalPoNo", ""),
                "stage": stage,
                "isUrgent": is_urgent,
                "elapsedHours": str(elapsed_h),
                "slaHours": str(sla_h),
                "deliveryDate": doc.get("deliveryDate", ""),
                "grandTotal": str(doc.get("grandTotal") or "0.00"),
                "targetTab": target_tab,
            },
            now_iso=eff_now_iso,
        )
        upserted.append(alert)

    # 4. Pending Screenshot Purchases SLA Scan
    for sc in store.list_screenshot_purchases(limit=200):
        if sc.get("status") not in ("draft", "pending_manager_approval"):
            continue
        created_dt = _parse_iso_dt(sc.get("createdAt")) or now_dt
        elapsed_h = max(Decimal("0"), Decimal(str((now_dt - created_dt).total_seconds() / 3600.0))).quantize(Decimal("0.1"))
        sla_h = pending_sla_h if sc["status"] == "pending_manager_approval" else normal_sla_h
        if elapsed_h < sla_h:
            continue
        fp = f"order_sla:screenshot_purchase:{sc['id']}"
        active_fingerprints.add(fp)
        title = f"[超时淘宝截图入库] {sc['externalOrderNo']} · {sc.get('shopName') or sc['platform']}"
        msg = (
            f"截图采购单 {sc['id']}（平台单号 {sc['externalOrderNo']}，实付 ¥{sc['paidAmount']}）"
            f"等待处理已达 {elapsed_h} 小时（阈值 {sla_h}h），请及时核对入库。"
        )
        alert = store.upsert_alert_by_fingerprint(
            alert_id=f"ALT-{uuid.uuid4().hex[:8].upper()}",
            fingerprint=fp,
            category="order_sla",
            severity="warning",
            title=title,
            message=msg,
            target_role="purchase_manager" if sc["status"] == "pending_manager_approval" else "purchase_clerk",
            entity_type="screenshot_purchase",
            entity_id=sc["id"],
            payload={
                "recordId": sc["id"],
                "externalOrderNo": sc["externalOrderNo"],
                "entityLabel": "淘宝截图采购单",
                "partnerName": sc.get("shopName") or sc["platform"],
                "stage": sc["status"],
                "isUrgent": False,
                "elapsedHours": str(elapsed_h),
                "slaHours": str(sla_h),
                "targetTab": "screenshot",
            },
            now_iso=eff_now_iso,
        )
        upserted.append(alert)

    # 5. Overdue Backorders Scan
    if enable_bo_overdue:
        for bo in store.query_backorders(only_open=True):
            exp_date = _parse_date(bo.get("expectedReshipDate"))
            if not exp_date or exp_date >= today_date:
                continue
            overdue_days = (today_date - exp_date).days
            fp = f"backorder_overdue:{bo['id']}"
            active_fingerprints.add(fp)
            severity = "critical" if overdue_days >= 3 else "warning"
            title = f"[欠货补发逾期 {overdue_days} 天] {bo['salesOrderId']} · {bo['productName']}"
            msg = (
                f"客户 {bo['customerName']} 的销售单 {bo['salesOrderId']} 尚欠 {bo['productName']} "
                f"{bo['backorderQty']}{bo['uom']}，原定补发日 {exp_date.isoformat()} 已逾期 {overdue_days} 天。"
            )
            alert = store.upsert_alert_by_fingerprint(
                alert_id=f"ALT-{uuid.uuid4().hex[:8].upper()}",
                fingerprint=fp,
                category="backorder_overdue",
                severity=severity,
                title=title,
                message=msg,
                target_role="warehouse_clerk",
                entity_type="backorder",
                entity_id=bo["id"],
                payload={
                    "backorderId": bo["id"],
                    "salesOrderId": bo["salesOrderId"],
                    "customerName": bo["customerName"],
                    "productId": bo["productId"],
                    "productName": bo["productName"],
                    "backorderQty": bo["backorderQty"],
                    "uom": bo["uom"],
                    "expectedReshipDate": bo["expectedReshipDate"],
                    "overdueDays": overdue_days,
                    "status": bo["status"],
                    "targetTab": "fulfillment",
                },
                now_iso=eff_now_iso,
            )
            upserted.append(alert)

    # 6. Auto-resolve alerts whose condition no longer holds
    auto_resolved = store.auto_resolve_absent_alerts(
        active_fingerprints=active_fingerprints,
        categories={"low_stock", "order_sla", "backorder_overdue"},
        now_iso=eff_now_iso,
    )

    store.record_audit(
        operator=operator,
        role=role,
        action="ALERT_SCAN_EXECUTED",
        target_type="AlertEngine",
        target_id="scan",
        status="success",
        detail={
            "scannedAt": eff_now_iso,
            "activeCount": len(active_fingerprints),
            "autoResolvedCount": len(auto_resolved),
        },
    )

    return {
        "scannedAt": eff_now_iso,
        "rules": rules,
        "summary": build_alert_summary(store),
        "activeDetected": len(upserted),
        "autoResolvedCount": len(auto_resolved),
        "alerts": store.list_alerts(status="all", limit=150),
        "wakeupTodos": store.list_wakeup_todos(only_open=True),
    }


def draft_po_from_alert_flow(
    *,
    alert_id: str,
    quantity: str | None,
    supplier_id: str | None,
    approval_mode: int,
    note: str,
    operator: str,
    role: str,
    erp: ErpAdapter,
    store: AgentStore,
    export_dir: Path,
) -> dict[str, Any]:
    """One-click Agent PO drafting directly from a Low-Stock alert, reusing Batch 3 PO governance."""
    alert = store.get_alert(alert_id)
    if not alert:
        raise ErpAdapterError(404, "ALERT_NOT_FOUND", f"未找到预警记录：{alert_id}")
    if alert["category"] != "low_stock":
        raise ErpAdapterError(422, "NOT_LOW_STOCK_ALERT", "仅低库存预警支持一键草拟补货采购单。")

    payload = alert.get("payload") or {}
    pid = str(payload.get("productId") or alert["entityId"])
    eff_qty = str(quantity or payload.get("suggestedRestockQty") or "10").strip()
    eff_supplier = str(supplier_id or payload.get("preferredSupplierId") or "SUP-01").strip()

    options = erp.get_order_options(operator=operator, role=role, order_type="purchase_order")
    valid_suppliers = {s["id"] for s in (options.get("suppliers") or [])}
    if eff_supplier not in valid_suppliers and valid_suppliers:
        eff_supplier = next(iter(valid_suppliers))

    prod = next((p for p in (options.get("products") or []) if p["id"] == pid), None)
    if not prod:
        raise ErpAdapterError(404, "PRODUCT_NOT_FOUND", f"库存主数据中找不到商品：{pid}")

    po_payload = {
        "companyId": options["defaults"]["companyId"],
        "partnerId": eff_supplier,
        "externalPoNo": f"RESTOCK-{alert_id}",
        "transactionDate": options["defaults"]["transactionDate"],
        "deliveryDate": options["defaults"]["deliveryDate"],
        "currency": "CNY",
        "remarks": f"由主动预警 {alert_id} 一键草拟补货采购单（可用库存 {payload.get('availableQty')} <= 阈值 {payload.get('thresholdQty')}）。{note}".strip(),
        "lines": [
            {
                "productId": pid,
                "quantity": eff_qty,
                "uom": prod["uom"],
                "rawText": f"预警补货 {prod['label']}",
                "matchConfidence": 1.0,
                "matchSource": "alert_engine",
                "matchReason": "主动低库存预警一键补货",
                "remark": note or "热销/常用件安全库存补货",
            }
        ],
    }

    erp_doc = erp.create_order_draft(
        operator=operator,
        role=role,
        order_type="purchase_order",
        idempotency_key=f"alert-po-{alert_id}-{uuid.uuid4().hex[:6]}",
        payload=po_payload,
    )
    erp_doc = start_draft(erp_doc, "purchase_order")
    rec_id = f"AO-{uuid.uuid4().hex[:10].upper()}"
    saved = store.save_order_record(
        {
            "id": rec_id,
            "orderType": "purchase_order",
            "erpOrderId": erp_doc["id"],
            "partnerId": erp_doc["partnerId"],
            "partnerName": erp_doc["partnerName"],
            "externalPoNo": erp_doc.get("externalPoNo", ""),
            "currency": erp_doc.get("currency", "CNY"),
            "approvalMode": 1,
            "status": erp_doc["status"],
            "parseMode": "alert_one_click_po",
            "profileId": "",
            "sourceFilename": "",
            "sourceAttachmentPath": "",
            "sourceMessage": po_payload["remarks"],
            "payload": erp_doc,
            "exportXlsxPath": "",
            "exportPdfPath": "",
            "createdBy": operator,
        }
    )
    store.link_alert_action(alert_id, erp_doc["id"])
    store.record_audit(
        operator=operator,
        role=role,
        action="ALERT_DRAFT_PO_CREATED",
        target_type="PurchaseOrder",
        target_id=erp_doc["id"],
        status="success",
        detail={"draftSaveResult": erp_doc["draftSaveResult"], "alertId": alert_id, "productId": pid,
                "quantity": eff_qty, "supplierId": eff_supplier},
    )

    analysis, xlsx_path, pdf_path = finish_draft(
        erp_doc, analyze=build_approval_analysis, render=_render_order_templates, export_dir=export_dir,
        requested_mode=approval_mode, products=[prod],
    )
    saved = store.save_order_record({**saved, "payload": erp_doc, "approvalMode": analysis["approvalMode"],
                                      "exportXlsxPath": xlsx_path, "exportPdfPath": pdf_path})
    policy = store.get_approval_policy()
    pkg = store.save_order_approval_package(
        {
            "orderId": erp_doc["id"],
            "orderType": "purchase_order",
            "approvalMode": analysis["approvalMode"],
            "requireManagerApproval": policy["requireManagerApproval"],
            "stage": "draft",
            "aiOriginal": erp_doc,
            "humanDiff": [],
            "advisory": analysis["advisory"],
            "decisionOptions": analysis["decisionOptions"],
            "selectedOptionId": "",
            "amendmentHistory": [],
        }
    )

    # Re-scan immediately so onOrderQty updates and auto-resolves alert if ATP > threshold
    try:
        scan_res = scan_alerts_flow(operator=operator, role=role, erp=erp, store=store)
    except Exception:
        scan_res = {"summary": build_alert_summary(store), "warning": "预警刷新暂不可用，请稍后重新扫描。"}
    updated_alert = store.get_alert(alert_id)

    return {
        **draft_results(erp_doc, pkg),
        "alert": updated_alert,
        "purchaseOrder": {
            "erpOrderId": erp_doc["id"],
            "partnerId": erp_doc["partnerId"],
            "partnerName": erp_doc["partnerName"],
            "grandTotal": erp_doc["grandTotal"],
            "status": erp_doc["status"],
            "approvalMode": analysis["approvalMode"],
            "exportXlsxUrl": f"/api/v1/orders/{erp_doc['id']}/export.xlsx",
            "exportPdfUrl": f"/api/v1/orders/{erp_doc['id']}/export.pdf",
        },
        "summary": scan_res["summary"],
        "message": (
            f"已为低库存预警 {alert_id} 一键草拟采购单 {erp_doc['id']}"
            f"（向 {erp_doc['partnerName']} 采购 {prod['label']} {eff_qty}{prod['uom']}，合计 ¥{erp_doc['grandTotal']}）。"
            + ("在途补货已满足安全阈值，预警已自动解除！" if (updated_alert and updated_alert["status"] == "resolved") else "")
            + scan_res.get("warning", "")
        ),
    }


def snooze_alert_flow(
    *,
    alert_id: str,
    hours: int,
    reason: str,
    operator: str,
    role: str,
    store: AgentStore,
) -> dict[str, Any]:
    existing = store.get_alert(alert_id)
    if not existing:
        raise ErpAdapterError(404, "ALERT_NOT_FOUND", f"未找到预警记录：{alert_id}")
    clamped_hours = max(1, min(720, int(hours or 24)))
    until_dt = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(hours=clamped_hours)
    updated = store.snooze_alert(
        alert_id,
        snoozed_until=until_dt.isoformat(),
        reason=reason.strip() or f"暂缓 {clamped_hours} 小时",
        operator=operator,
    )
    store.record_audit(
        operator=operator,
        role=role,
        action="ALERT_SNOOZED",
        target_type="Alert",
        target_id=alert_id,
        status="success",
        detail={"hours": clamped_hours, "snoozedUntil": until_dt.isoformat(), "reason": reason},
    )
    return {"alert": updated, "summary": build_alert_summary(store)}


def resolve_alert_flow(
    *,
    alert_id: str,
    reason: str,
    operator: str,
    role: str,
    store: AgentStore,
) -> dict[str, Any]:
    existing = store.get_alert(alert_id)
    if not existing:
        raise ErpAdapterError(404, "ALERT_NOT_FOUND", f"未找到预警记录：{alert_id}")
    updated = store.resolve_alert(alert_id, reason=reason.strip() or "人工确认已处理", operator=operator)
    store.record_audit(
        operator=operator,
        role=role,
        action="ALERT_RESOLVED",
        target_type="Alert",
        target_id=alert_id,
        status="success",
        detail={"reason": reason},
    )
    return {"alert": updated, "summary": build_alert_summary(store)}
