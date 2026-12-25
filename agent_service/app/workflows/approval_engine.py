"""Three-mode Human-in-the-Loop Approval Engine (Modes 1/2/3) & Human Diff calculator."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from typing import Any

MODE_LABELS = {
    1: "模式 1：纯人工确认",
    2: "模式 2：Agent 给出建议，人工确认",
    3: "模式 3：Agent 辅助决策，人工确认",
}


def _d(val: Any) -> Decimal:
    try:
        number = Decimal(str(val or "0"))
        return number if number.is_finite() else Decimal(0)
    except InvalidOperation:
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


def _calc_margin_pct(lines: list[dict[str, Any]]) -> str | None:
    if any(_d(ln.get("costPrice")) <= 0 or _d(ln.get("quantity")) <= 0 or not _known(ln.get("rate"))
           or ln.get("uomWarning") or _d(ln.get("conversionFactor", 1)) <= 0 for ln in lines):
        return None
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
        return None
    margin = ((total_rev - total_cost) / total_rev) * Decimal("100")
    return format(margin.quantize(Decimal("0.1")), "f")


def _normalize_line(ln, idx):
    try:
        line_no = int(ln.get("lineNo") or idx)
    except (ValueError, TypeError, OverflowError):
        line_no = idx
    return {**ln, "lineNo": line_no if line_no > 0 else idx, "productId": ln.get("productId") or "",
            "quantity": ln.get("quantity"), "uom": ln.get("uom") or "", "rate": ln.get("rate")}


def _known(value):
    try:
        return Decimal(str(value)).is_finite()
    except InvalidOperation:
        return False


def _valid_delivery(value, transaction):
    try:
        delivery = date.fromisoformat(str(value))
        return not transaction or delivery >= date.fromisoformat(str(transaction))
    except ValueError:
        return False


def _purchase_reference(line):
    return next((_d(line.get(key)) for key in ("referencePurchaseRate", "purchaseReferenceRate",
                 "lastPurchaseRate", "purchasePrice") if _d(line.get(key)) > 0), Decimal(0))


def build_approval_analysis(
    quotation: dict[str, Any],
    *,
    requested_mode: int | None = None,
    unmatched_count: int = 0,
    doc_type: str | None = None,
) -> dict[str, Any]:
    doc_type = doc_type or quotation.get("orderType") or ("quotation" if "customerId" in quotation else "sales_order")
    purchase = doc_type == "purchase_order"
    lines = [_normalize_line(ln, i) for i, ln in enumerate(quotation.get("lines") or [], 1)]
    grand_total = _d(quotation.get("grandTotal"))
    margin_pct = None if purchase else _calc_margin_pct(lines)
    checks, missing = [], []

    def check(code, level, title, affected=(), detail=""):
        names = "、".join(f"第{ln.get('lineNo')}行({ln.get('productId')})" for ln in affected)
        checks.append(dict(code=code, level=level, title=title, detail=names or detail or title))
        if code.endswith("_PENDING"):
            missing.append(title)

    incomplete = [ln for ln in lines if not ln.get("productId") or not ln.get("uom")
                  or _d(ln.get("quantity")) <= 0 or not _known(ln.get("rate"))]
    if incomplete or not lines:
        check("LINE_PENDING", "warn", "商品、单位、数量或单价待核实", incomplete)
    uom_warn = [ln for ln in lines if ln.get("uomWarning") or _d(ln.get("conversionFactor", 1)) <= 0]
    if uom_warn:
        check("UOM_WARNING", "danger", "存在未配置换算率的计量单位", uom_warn)
    review = [ln for ln in lines if ln.get("needsReview")]
    if review or unmatched_count:
        check("SKU_REVIEW", "warn", "存在低置信度或未建档商品",
              detail=f"{len(review)} 行待复核，{unmatched_count} 行未建档。")

    below, shortage = [], []
    if purchase:
        no_ref = [ln for ln in lines if not _purchase_reference(ln)]
        no_price = [ln for ln in lines if _d(ln.get("rate")) <= 0]
        high_price = [ln for ln in lines if ln.get("aboveCostWarning") or (
            _purchase_reference(ln) and _d(ln.get("rate")) > _purchase_reference(ln) * _d(ln.get("conversionFactor", 1)))]
        late = [ln for ln in lines if not _valid_delivery(ln.get("deliveryDate") or quotation.get("deliveryDate"),
                                                          quotation.get("transactionDate"))]
        if no_ref or not lines:
            check("PURCHASE_PRICE_PENDING", "warn", "采购参考价待核实", no_ref)
        if no_price:
            check("PURCHASE_RATE_PENDING", "warn", "采购单价待核实", no_price)
        if high_price:
            check("PURCHASE_PRICE_REVIEW", "warn", "采购单价偏高，请复核", high_price)
        if lines and not (no_ref or no_price or high_price):
            check("PURCHASE_PRICE_OK", "ok", "采购单价未超过参考价")
        if late or not lines:
            check("PURCHASE_DELIVERY_PENDING", "warn", "采购交期待核实", late)
        else:
            check("PURCHASE_DELIVERY_OK", "ok", "采购交期已填写且不早于单据日期")
    else:
        no_floor, no_stock = [], []
        for ln in lines:
            conv = _d(ln.get("conversionFactor", 1))
            floor = _d(ln.get("minimumSaleRate"))
            if floor <= 0 and ln.get("minSaleChecked") is not True:
                no_floor.append(ln)
            if ln.get("belowMinimumSale") or (floor > 0 and _known(ln.get("rate")) and _d(ln.get("rate")) < floor * conv):
                below.append(ln)
            known_stock = _known(ln.get("stockQty"))
            if not known_stock and ln.get("stockChecked") is not True:
                no_stock.append(ln)
            if ln.get("stockShortage") or (known_stock and _d(ln.get("stockQty")) < _d(ln.get("quantity")) * conv):
                shortage.append(ln)
        if below:
            check("BELOW_MIN_SALE", "danger", "存在低于最低售价红线的明细", below)
        if no_floor or not lines:
            check("MIN_SALE_PENDING", "warn", "最低售价红线待核实", no_floor)
        elif not below and not incomplete and not uom_warn:
            check("MIN_SALE_OK", "ok", "全部商品符合最低售价红线")
        if shortage:
            check("STOCK_SHORTAGE", "warn", "部分商品当前现货不足", shortage)
        if no_stock or not lines:
            check("STOCK_PENDING", "warn", "库存现货充足性待核实", no_stock)
        elif not shortage and not incomplete and not uom_warn:
            check("STOCK_OK", "ok", "库存可覆盖需求")
        if margin_pct is None:
            no_cost = [ln for ln in lines if _d(ln.get("costPrice")) <= 0]
            title = "成本依据缺失，毛利率待核实" if no_cost or not lines else "毛利率计算依据待核实"
            check("MARGIN_PENDING", "warn", title, no_cost)

    if any(c["level"] == "danger" for c in checks):
        rec, label = "REJECT", "建议退回修正后再批"
        summary = "请先修正高风险明细：" + "、".join(c["title"] for c in checks if c["level"] == "danger")
    elif missing:
        rec, label = "PENDING_VERIFICATION", "关键依据不足，待人工核实"
        summary = label
    elif any(c["level"] == "warn" for c in checks):
        rec, label = "REVIEW", "建议重点复核"
        summary = "请复核：" + "、".join(c["title"] for c in checks if c["level"] == "warn")
    else:
        rec, label = "APPROVE", "建议通过"
        summary = ("采购单价、数量和交期检查通过，请人工确认。" if purchase else
                   f"商品单价不低于底价，库存可覆盖需求，预估毛利率 {margin_pct}%，请人工确认。")
    if missing:
        summary += "。" + "、".join(missing) + "。"

    if requested_mode in (1, 2, 3):
        mode, reason = requested_mode, f"由操作员指定为{MODE_LABELS[requested_mode]}"
    elif missing or grand_total > Decimal("50000"):
        mode, reason = 1, "关键依据不足，转人工核实" if missing else "整单金额超过 ¥50,000，转人工确认"
    elif rec != "APPROVE":
        mode, reason = 3, "存在风险项，需人工复核方案"
    else:
        mode, reason = 2, "必要依据齐全，提供建议供人工确认"

    evidence = dict(missingEvidence=missing, pendingVerification=bool(missing))
    advisory = dict(recommendation=rec, recommendationLabel=label, estimatedMarginPct=margin_pct,
                    routingReason=reason, summary=summary, checks=checks, **evidence)
    options = [] if purchase else _sales_options(lines, grand_total, below, shortage, rec, bool(missing))
    return dict(approvalMode=mode, approvalModeLabel=MODE_LABELS[mode], routingReason=reason,
                advisory=advisory, decisionOptions=options, **evidence)


def _sales_options(lines, grand_total, below, shortage, recommendation, pending):
    options = []
    protected = all(_d(ln.get("minimumSaleRate")) > 0 for ln in lines) and bool(lines)

    def add(key, title, tag, simulated, impact, risk, recommended):
        total = grand_total if key == "opt_current" else sum(
            ((_d(ln.get("quantity")) * _d(ln.get("rate"))).quantize(Decimal(".01")) for ln in simulated), Decimal(0))
        keys = ("lineNo", "productId", "quantity", "uom", "rate", "priceSource", "remark")
        options.append(dict(id=key, title=title, tag=tag, grandTotal=_fmt(total),
                            estimatedMarginPct=_calc_margin_pct(simulated), deliveryImpact=impact,
                            riskNote=risk, recommended=recommended and not pending,
                            lineOverrides=[{k: ln.get(k, "") for k in keys} for ln in simulated]))

    add("opt_current", "方案 A：维持基准报价与数量", "标准基准", lines,
        "存在缺货行需安排补货" if shortage else "交期请人工确认",
        "仍有破底价行需特批" if below else "请核对风险检查结果", recommendation == "APPROVE")

    def floor_rate(ln):
        return (_d(ln.get("minimumSaleRate")) * _d(ln.get("conversionFactor", 1))).quantize(
            Decimal(".01"), rounding=ROUND_CEILING)

    discounted = []
    for ln in lines:
        rate = (_d(ln.get("rate")) * Decimal(".95")).quantize(Decimal(".01"))
        discounted.append({**ln, "rate": _fmt(max(rate, floor_rate(ln))), "priceSource": "方案 B：95 折试算"})
    add("opt_safe_discount", "方案 B：95 折试算", "保单让利", discounted, "与当前交期一致",
        "各行折后价已按最低售价调整" if protected else "部分商品缺少底价依据，未启用底价钳位保护，请人工核对", False)
    if below and protected:
        fixed = [{**ln, "rate": _fmt(max(_d(ln.get("rate")), floor_rate(ln))),
                  "priceSource": "方案 C：回调至最低售价红线"} for ln in lines]
        add("opt_floor_fix", "方案 C：回调破底价行至最低售价红线", "回调底价", fixed,
            "交期请人工确认", f"已调整 {len(below)} 行破底价单价", not shortage)
    elif shortage and not below:
        capped = []
        for ln in lines:
            if ln not in shortage:
                capped.append(ln)
                continue
            conv = _d(ln.get("conversionFactor", 1))
            cap = _d(ln.get("stockQty")) // conv if conv > 0 else Decimal(0)
            if cap <= 0:
                break  # No positive quantity can be promised for this line.
            capped.append({**ln, "quantity": format(min(cap, _d(ln.get("quantity"))), "f"),
                           "remark": "按当前现货量先报，余量待补货"})
        else:
            add("opt_instock_cap", "方案 C：缺货行按现货量先报", "现货优先", capped,
                "缺货余量转后续补发", "请核对补货交期", True)
    return options


def start_draft(doc, doc_type):
    """The adapter returns the saved ERP document, including its assigned identifier."""
    doc = doc.copy()
    doc.setdefault("status", "draft")
    # ERP may omit a display name. The receipt must still fit the local record's non-null fields.
    if doc_type == "quotation":
        doc["customerName"] = doc.get("customerName") or doc["customerId"]
    else:
        doc["partnerName"] = doc.get("partnerName") or doc["partnerId"]
        doc.setdefault("orderType", doc_type)
    doc["draftSaveResult"] = dict(saved=True, erpDocId=doc["id"], docType=doc_type, status=doc["status"],
                                  readBackVerified=True, message=f"ERP 草稿已保存（单号：{doc['id']}）")
    doc["lines"] = [_normalize_line(ln, i) for i, ln in enumerate(doc.get("lines") or [], 1)]
    doc["approvalMode"] = 1  # Fail closed until analysis has completed.
    return doc


def _analysis_copy(doc, products, quotes, matches):
    """Only reuse ERP evidence for matching products and units. Never trust client-supplied risk fields."""
    catalog = {p["id"]: p for p in products}
    lines = []
    for i, saved in enumerate(doc["lines"]):
        line = saved.copy()
        pid, unit = line.get("productId"), line.get("uom")
        product = catalog.get(pid, {})
        quote = quotes.get((pid, unit), {})
        if i < len(matches) and matches[i].get("productId") == pid and matches[i].get("needsReview"):
            line["needsReview"] = True
        if quote:
            for field in ("conversionFactor", "stockUom", "uomWarning"):
                if quote.get(field):
                    line.setdefault(field, quote[field])
        if product.get("uom") == unit or _d(line.get("conversionFactor")) > 0:
            # Native pricing returns minimumSale as a check object. The synthetic adapter calls it minimumSaleCheck.
            check = quote.get("minimumSaleCheck") or quote.get("minimumSale")
            evidence = {**product, **quote, **(check if isinstance(check, dict) else {})}
            for field in ("costPrice", "minimumSaleRate", "referencePurchaseRate", "purchaseReferenceRate",
                          "lastPurchaseRate", "purchasePrice"):
                value = evidence.get(field)
                if field == "minimumSaleRate" and _d(value) <= 0:
                    value = product.get("minimumSaleRate") or product.get("minimumSale")
                if _d(value) > 0 and _d(line.get(field)) <= 0:
                    line[field] = value
            # An all-warehouse total cannot certify a particular warehouse.
            wh = line.get("warehouseId")
            if not wh or wh == evidence.get("warehouseId"):
                stock = evidence.get("freeAvailableQty")
                if stock is None:
                    stock = evidence.get("stockQty")
                if _known(stock) and not _known(line.get("stockQty")):
                    line["stockQty"] = stock
        lines.append(line)
    return {**doc, "lines": lines}


def finish_draft(doc, *, analyze, render, export_dir, requested_mode, unmatched_count=0,
                 products=(), quotes=None, matches=()):
    """Run only after recording the saved draft and its audit event. Each secondary step can fail independently."""
    try:
        snapshot = _analysis_copy(doc, products, quotes or {}, matches)
        analysis = analyze(snapshot, doc_type=doc["draftSaveResult"]["docType"],
                           requested_mode=requested_mode, unmatched_count=unmatched_count)
        pending = analysis["pendingVerification"]
        result = dict(status="pending_verification" if pending else "completed", pendingVerification=pending,
                      missingEvidence=analysis["missingEvidence"], errorCode=None, message=analysis["advisory"]["summary"])
    except Exception:
        message = "AI 审批分析暂不可用，请人工核对单据；ERP 草稿已成功保存，请勿重复创建。"
        result = dict(status="failed", pendingVerification=True, missingEvidence=["审批分析"],
                      errorCode="ANALYSIS_FAILED", message=message)
        advisory = dict(recommendation="PENDING_VERIFICATION", recommendationLabel="关键依据不足，待人工核实",
                        estimatedMarginPct=None, summary=message, routingReason=message, pendingVerification=True,
                        missingEvidence=result["missingEvidence"],
                        checks=[dict(code="ANALYSIS_PENDING", level="warn", title="审批分析待核实", detail=message)])
        analysis = dict(approvalMode=1, approvalModeLabel=MODE_LABELS[1], routingReason=message,
                        advisory=advisory, decisionOptions=[], missingEvidence=result["missingEvidence"],
                        pendingVerification=True)
    doc["approvalMode"] = analysis["approvalMode"]
    doc["aiAnalysisResult"] = result
    try:
        xlsx, pdf = render(doc, export_dir)
    except Exception:
        xlsx = pdf = ""
        result["exportErrorCode"] = "EXPORT_FAILED"
        result["message"] += " 导出模板暂不可用，请勿重复创建草稿。"
    return analysis, str(xlsx), str(pdf)


def draft_results(doc, pkg):
    if not doc.get("draftSaveResult") or doc.get("status") != "draft":
        return {}
    # Keep local paths, internal snapshots and any cost evidence out of the extra response fields.
    package = {k: pkg.get(k) for k in ("approvalMode", "stage", "requireManagerApproval", "advisory", "decisionOptions")}
    result = dict(doc.get("aiAnalysisResult") or {})
    if not result:
        result = dict(status="pending_verification", pendingVerification=True,
                      missingEvidence=["审批分析"], message="草稿已保存，审批分析待核实。")
    if result.get("status") in ("completed", "pending_verification"):
        result["analysis"] = package
    return dict(draftSaveResult=doc["draftSaveResult"], aiAnalysisResult=result, approvalPackage=package)
