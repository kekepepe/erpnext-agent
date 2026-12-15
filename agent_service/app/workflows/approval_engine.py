"""Three-mode Human-in-the-Loop Approval Engine (Modes 1/2/3) & Human Diff calculator."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

MODE_LABELS = {
    1: "模式 1：纯人工确认",
    2: "模式 2：Agent 给出建议，人工确认",
    3: "模式 3：Agent 辅助决策，人工确认",
}


def _d(val: Any) -> Decimal:
    try:
        return Decimal(str(val or "0"))
    except Exception:
        return Decimal("0")


def _fmt(val: Decimal) -> str:
    return format(val.quantize(Decimal("0.01")), "f")


def compute_human_diff(ai_original: dict[str, Any], current_doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Compute exact field-level differences between AI initial snapshot and human-edited draft."""
    if not ai_original:
        return []

    diffs: list[dict[str, Any]] = []
    header_fields = [
        ("customerId", "客户"),
        ("transactionDate", "报价日期"),
        ("validTill", "报价有效期"),
        ("remarks", "整单备注"),
    ]
    for field, label in header_fields:
        before = str(ai_original.get(field) or "")
        after = str(current_doc.get(field) or "")
        if before != after:
            diffs.append({"scope": "header", "field": field, "label": label, "before": before, "after": after})

    old_lines = ai_original.get("lines") or []
    new_lines = current_doc.get("lines") or []
    max_len = max(len(old_lines), len(new_lines))
    for idx in range(max_len):
        if idx >= len(old_lines):
            nl = new_lines[idx]
            diffs.append(
                {
                    "scope": f"line.{idx + 1}",
                    "field": "lineAdded",
                    "label": f"第 {idx + 1} 行（新增）",
                    "before": "",
                    "after": f"{nl.get('productId')} × {nl.get('quantity')}{nl.get('uom')} @ ¥{nl.get('rate')}",
                }
            )
            continue
        if idx >= len(new_lines):
            ol = old_lines[idx]
            diffs.append(
                {
                    "scope": f"line.{idx + 1}",
                    "field": "lineRemoved",
                    "label": f"第 {idx + 1} 行（删除）",
                    "before": f"{ol.get('productId')} × {ol.get('quantity')}{ol.get('uom')} @ ¥{ol.get('rate')}",
                    "after": "",
                }
            )
            continue
        ol = old_lines[idx]
        nl = new_lines[idx]
        for field, label in (
            ("productId", "商品编号"),
            ("quantity", "数量"),
            ("uom", "单位"),
            ("rate", "单价"),
            ("remark", "备注"),
        ):
            before = str(ol.get(field) or "")
            after = str(nl.get(field) or "")
            if before != after:
                diffs.append(
                    {
                        "scope": f"line.{idx + 1}",
                        "field": field,
                        "label": f"第 {idx + 1} 行{label}",
                        "before": before,
                        "after": after,
                    }
                )
    return diffs


def _calc_margin_pct(lines: list[dict[str, Any]]) -> str:
    total_rev = Decimal("0")
    total_cost = Decimal("0")
    for ln in lines:
        qty = _d(ln.get("quantity"))
        conv = _d(ln.get("conversionFactor") or "1")
        rate = _d(ln.get("rate"))
        cost = _d(ln.get("costPrice"))
        total_rev += qty * rate
        total_cost += qty * conv * cost
    if total_rev <= 0 or total_cost <= 0:
        return "0.0"
    margin = ((total_rev - total_cost) / total_rev) * Decimal("100")
    return format(margin.quantize(Decimal("0.1")), "f")


def build_approval_analysis(
    quotation: dict[str, Any],
    *,
    requested_mode: int | None = None,
    unmatched_count: int = 0,
) -> dict[str, Any]:
    """Deterministically evaluate risk checks, recommend mode, Mode 2 advisory, and Mode 3 multi-options."""
    lines = quotation.get("lines") or []
    grand_total = _d(quotation.get("grandTotal"))
    below_min_lines = [ln for ln in lines if ln.get("belowMinimumSale")]
    shortage_lines = [ln for ln in lines if ln.get("stockShortage")]
    review_lines = [ln for ln in lines if ln.get("needsReview")]
    uom_warn_lines = [ln for ln in lines if ln.get("uomWarning")]

    # Auto-route approval mode when not forced
    if requested_mode in (1, 2, 3):
        mode = int(requested_mode)
        routing_reason = f"由操作员指定为{MODE_LABELS[mode]}"
    else:
        if below_min_lines or shortage_lines or review_lines or uom_warn_lines or unmatched_count > 0:
            mode = 3
            routing_reason = "检测到价格底线/库存缺口/低置信匹配等权衡风险，自动路由至模式 3（Agent 辅助决策）"
        elif grand_total > Decimal("50000"):
            mode = 1
            routing_reason = "整单金额超过 ¥50,000 高额红线，自动路由至模式 1（纯人工确认）"
        else:
            mode = 2
            routing_reason = "常规老客户报价且库存与底价均健康，自动路由至模式 2（Agent 给出建议）"

    margin_pct = _calc_margin_pct(lines)

    # Objective + rule checks (used in Mode 2 & Mode 3; Mode 1 only surfaces objective facts without recommendation)
    checks: list[dict[str, str]] = []
    if below_min_lines:
        names = "、".join(f"第{ln['lineNo']}行({ln['productId']})" for ln in below_min_lines)
        checks.append(
            {
                "code": "BELOW_MIN_SALE",
                "level": "danger",
                "title": "存在低于最低售价红线的明细",
                "detail": f"{names} 折算库存单价低于参考最低售价，须经授权或调回底价。",
            }
        )
    else:
        checks.append(
            {
                "code": "MIN_SALE_OK",
                "level": "ok",
                "title": "全部商品符合最低售价红线",
                "detail": f"共 {len(lines)} 行商品均不低于最低售价，预估整单毛利率约 {margin_pct}%。",
            }
        )

    if shortage_lines:
        names = "、".join(
            f"第{ln['lineNo']}行需{ln.get('stockQtyRequired', ln['quantity'])}{ln.get('stockUom', ln['uom'])}/现存{ln.get('stockQty', '0')}"
            for ln in shortage_lines
        )
        checks.append(
            {
                "code": "STOCK_SHORTAGE",
                "level": "warn",
                "title": "部分商品当前现货不足",
                "detail": f"{names}，建议备注交期或采用现货优先/分批交付方案。",
            }
        )
    else:
        checks.append(
            {
                "code": "STOCK_OK",
                "level": "ok",
                "title": "全部商品现货充足",
                "detail": "当前可用库存均可覆盖本次报价需求数量。",
            }
        )

    if uom_warn_lines:
        checks.append(
            {
                "code": "UOM_WARNING",
                "level": "danger",
                "title": "存在未配置换算率的计量单位",
                "detail": "；".join(ln["uomWarning"] for ln in uom_warn_lines),
            }
        )

    if review_lines or unmatched_count > 0:
        checks.append(
            {
                "code": "SKU_REVIEW",
                "level": "warn",
                "title": "存在低置信度或未建档商品",
                "detail": f"{len(review_lines)} 行待核对候选匹配，{unmatched_count} 行未建档，人工确认后将自动沉淀至别名库。",
            }
        )

    # Mode 2 Advisory
    if below_min_lines or uom_warn_lines:
        rec_code = "REJECT"
        rec_label = "建议退回修正后再批"
        summary = "存在破最低售价红线或未配置单位换算率的高风险项，建议先调整单价/单位或走模式 3 套用合规方案。"
    elif shortage_lines or review_lines or unmatched_count > 0:
        rec_code = "REVIEW"
        rec_label = "建议重点复核后通过"
        summary = f"预估毛利率 {margin_pct}%，但存在库存缺口或待复核匹配行，请核对交期与商品规格后确认。"
    else:
        rec_code = "APPROVE"
        rec_label = "建议通过"
        summary = f"客户命中 {quotation.get('priceList', '默认档位')}，全部商品现货充足且高于最低售价红线，预估毛利率 {margin_pct}%，建议直接确认发出。"

    advisory = {
        "recommendation": rec_code,
        "recommendationLabel": rec_label,
        "estimatedMarginPct": margin_pct,
        "routingReason": routing_reason,
        "summary": summary,
        "checks": checks,
    }

    # Mode 3 Multi-Option Decision Matrix (exact Decimal arithmetic)
    decision_options: list[dict[str, Any]] = []

    # Option A: Keep baseline draft as-is (Standard / Baseline)
    decision_options.append(
        {
            "id": "opt_current",
            "title": "方案 A：维持基准报价与数量",
            "tag": "标准基准",
            "grandTotal": _fmt(grand_total),
            "estimatedMarginPct": margin_pct,
            "deliveryImpact": "存在缺货行需安排补货" if shortage_lines else "现货齐全，当日可发",
            "riskNote": "仍有破底价行需特批" if below_min_lines else "符合常规价格政策",
            "recommended": not below_min_lines and not shortage_lines,
            "lineOverrides": [
                {
                    "lineNo": ln["lineNo"],
                    "productId": ln["productId"],
                    "quantity": ln["quantity"],
                    "uom": ln["uom"],
                    "rate": ln["rate"],
                    "priceSource": ln.get("priceSource", ""),
                    "remark": ln.get("remark", ""),
                }
                for ln in lines
            ],
        }
    )

    # Option B: Safe discount 95% (clamped >= minimumSaleRate * conversionFactor)
    opt_b_lines = []
    opt_b_total = Decimal("0.00")
    opt_b_sim = []
    for ln in lines:
        qty = _d(ln["quantity"])
        conv = _d(ln.get("conversionFactor") or "1")
        min_unit = (_d(ln.get("minimumSaleRate")) * conv).quantize(Decimal("0.01"))
        disc_rate = (_d(ln["rate"]) * Decimal("0.95")).quantize(Decimal("0.01"))
        safe_rate = max(disc_rate, min_unit) if min_unit > 0 else disc_rate
        opt_b_total += (qty * safe_rate).quantize(Decimal("0.01"))
        opt_b_lines.append(
            {
                "lineNo": ln["lineNo"],
                "productId": ln["productId"],
                "quantity": ln["quantity"],
                "uom": ln["uom"],
                "rate": _fmt(safe_rate),
                "priceSource": "方案 B：95折保成交价（守底价）",
                "remark": ln.get("remark", ""),
            }
        )
        opt_b_sim.append({**ln, "rate": _fmt(safe_rate)})
    opt_b_margin = _calc_margin_pct(opt_b_sim)
    decision_options.append(
        {
            "id": "opt_safe_discount",
            "title": "方案 B：95 折保成交（严格守住底价红线）",
            "tag": "保单让利",
            "grandTotal": _fmt(opt_b_total),
            "estimatedMarginPct": opt_b_margin,
            "deliveryImpact": "与当前交期一致",
            "riskNote": "所有行均自动钳位不低于最低售价，零破价风险",
            "recommended": False,
            "lineOverrides": opt_b_lines,
        }
    )

    # Option C: Risk mitigation (Floor fix OR In-stock delivery cap)
    if below_min_lines:
        opt_c_lines = []
        opt_c_total = Decimal("0.00")
        opt_c_sim = []
        for ln in lines:
            qty = _d(ln["quantity"])
            conv = _d(ln.get("conversionFactor") or "1")
            min_unit = (_d(ln.get("minimumSaleRate")) * conv).quantize(Decimal("0.01"))
            fixed_rate = max(_d(ln["rate"]), min_unit)
            opt_c_total += (qty * fixed_rate).quantize(Decimal("0.01"))
            opt_c_lines.append(
                {
                    "lineNo": ln["lineNo"],
                    "productId": ln["productId"],
                    "quantity": ln["quantity"],
                    "uom": ln["uom"],
                    "rate": _fmt(fixed_rate),
                    "priceSource": "方案 C：回调至最低售价红线",
                    "remark": ln.get("remark", ""),
                }
            )
            opt_c_sim.append({**ln, "rate": _fmt(fixed_rate)})
        decision_options.append(
            {
                "id": "opt_floor_fix",
                "title": "方案 C：回调破底价行至最低售价红线",
                "tag": "推荐合规",
                "grandTotal": _fmt(opt_c_total),
                "estimatedMarginPct": _calc_margin_pct(opt_c_sim),
                "deliveryImpact": "消除特批阻塞，可按常规流程放行",
                "riskNote": f"自动修正 {len(below_min_lines)} 行破底价单价至最低参考价",
                "recommended": True,
                "lineOverrides": opt_c_lines,
            }
        )
    elif shortage_lines:
        opt_c_lines = []
        opt_c_total = Decimal("0.00")
        opt_c_sim = []
        for ln in lines:
            conv = _d(ln.get("conversionFactor") or "1")
            avail_stock = _d(ln.get("stockQty"))
            max_uom_qty = int(avail_stock // conv) if conv > 0 else int(avail_stock)
            cur_qty = _d(ln["quantity"])
            capped_qty = Decimal(str(max(1, max_uom_qty))) if (ln.get("stockShortage") and max_uom_qty >= 1) else cur_qty
            rate = _d(ln["rate"])
            opt_c_total += (capped_qty * rate).quantize(Decimal("0.01"))
            qty_str = str(int(capped_qty)) if capped_qty == capped_qty.to_integral() else format(capped_qty.normalize(), "f")
            opt_c_lines.append(
                {
                    "lineNo": ln["lineNo"],
                    "productId": ln["productId"],
                    "quantity": qty_str,
                    "uom": ln["uom"],
                    "rate": ln["rate"],
                    "remark": "按当前现货量先报，余量待补货" if ln.get("stockShortage") else ln.get("remark", ""),
                }
            )
            opt_c_sim.append({**ln, "quantity": qty_str})
        decision_options.append(
            {
                "id": "opt_instock_cap",
                "title": "方案 C：缺货行按现货量先报（当日可发）",
                "tag": "推荐保交期",
                "grandTotal": _fmt(opt_c_total),
                "estimatedMarginPct": _calc_margin_pct(opt_c_sim),
                "deliveryImpact": "100% 现货可当日发出，缺货余量转后续补发",
                "riskNote": f"已将 {len(shortage_lines)} 行缺货商品缩减至现货可发上限",
                "recommended": True,
                "lineOverrides": opt_c_lines,
            }
        )

    return {
        "approvalMode": mode,
        "approvalModeLabel": MODE_LABELS[mode],
        "routingReason": routing_reason,
        "advisory": advisory,
        "decisionOptions": decision_options,
    }
