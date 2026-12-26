"""Batch B. Business reads and derived, session-scoped tables. No ERP mutations."""

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from operator import eq, ge, gt, le, lt, ne

from ..erp.port import ErpAdapterError
from ..templates.result_export import render_result
from .audit import sanitized
from .permissions import require_tool
from .sessions import forbidden, invalid, now_iso, uid

LABELS = {
    "impaCode": "IMPA码", "shortName": "简名", "taxInclusiveRate": "含税单价",
    "reservedStockQty": "锁仓数量", "unsettledOutQty": "已出库未核算",
    "pendingSoQty": "销售待发货", "coveredDraftOutQty": "锁仓已覆出库草稿",
    "uncoveredDraftOutQty": "净未覆盖出库草稿",
    "unsettledInQty": "已入库未核算", "pendingPoQty": "采购在途", "freeAvailableQty": "仓内自由库存",
    "salesOrderLineId": "原订单行", "ownLockedQty": "本单已锁仓", "unreservedDemandQty": "未锁仓需求",
    "remainingFreeAfterFill": "分配后剩余自由库存",
    "baseNetTotal": "本位币未税净额", "docstatus": "单据状态码", "isReturn": "是否退货", "partnerName": "往来单位名称", "partnerGroup": "往来单位组",
    "itemGroup": "商品组", "paidAmount": "付款额", "amount": "金额", "outstanding": "未结金额", "invoiced": "已开票金额",
    "balanceQty": "结存数量", "inQty": "入库数量", "outQty": "出库数量", "receivedQty": "已收数量", "pendingQty": "待处理数量",
    "rawText": "英文原文", "englishName": "标准英文名", "sourceLocation": "原文位置",
    "rowId": "行号", "sku": "SKU", "productId": "商品编号", "productName": "商品名称",
    "warehouse": "仓库", "uom": "单位", "stockUom": "库存单位", "quantity": "订购数量",
    "actualQty": "现存", "reservedQty": "占用", "inTransitQty": "在途", "actualAvailableQty": "实际可发",
    "projectedAvailableQty": "预计可用", "deliveredQty": "已发数量", "shippedQty": "本次发货量",
    "backorderQty": "欠货数量", "demandQty": "需求数量", "availableQty": "实际可用数量",
    "fulfillableQty": "可发数量", "shortageQty": "缺口数量", "salesOrderId": "销售订单",
    "shipmentId": "发货批次", "packingListRef": "装箱单引用", "trackingNo": "运单号",
    "sourceOrderIds": "原单号", "sourceRowIds": "原始行", "source": "数据来源", "asOf": "查询时点",
    "docType": "单据类型", "docId": "单号", "partnerId": "往来单位", "customerId": "客户",
    "transactionDate": "业务日期", "validTill": "有效期至", "currency": "币种", "grandTotal": "单据合计",
    "status": "状态", "erpStatus": "ERP原生状态", "isCancelled": "已撤销", "isExpired": "已过期",
    "isEffective": "是否有效", "warning": "风险提醒",
    "category": "预警类型", "severity": "程度", "entityId": "对象编号", "lastDetectedAt": "检测时间",
    "carrierName": "承运商", "shippedAt": "发货时间", "basis": "计算依据", "reason": "待核原因",
    "change": "变化", "leftRowId": "原始行号", "rightRowId": "目标行号", "field": "字段",
    "minStockQty": "安全库存", "threshold": "预警阈值", "expectedReshipDate": "预计补发日",
    "before": "原值", "after": "新值", "count": "行数", "companyId": "公司",
}
NUMERIC = {k for k in LABELS if k.endswith("Qty")} | {"remainingFreeAfterFill", "taxInclusiveRate", "quantity", "grandTotal", "baseNetTotal", "count", "amount", "paidAmount", "invoiced", "outstanding"}
SOURCES = {"synthetic": "演练数据", "erpnext": "ERPNext", "assistant_ledger": "助手台账", "merged": "合并核对"}
KINDS = {"query_erp_report": ("analytics", "受控业务报表"), "get_backorders": ("backorders", "欠货明细"), "get_stock": ("stock", "分仓库存"),
         "get_shipments": ("shipments", "发货批次"), "search_documents": ("documents", "授权单据"),
         "list_alerts": ("alerts", "已有预警"), "lookup_tracking": ("tracking", "物流关联")}
STOCK = {"ownLockedQty", "unreservedDemandQty", "remainingFreeAfterFill",
         "reservedStockQty", "unsettledOutQty", "pendingSoQty", "coveredDraftOutQty",
         "uncoveredDraftOutQty", "unsettledInQty", "pendingPoQty", "freeAvailableQty",
         "actualQty", "reservedQty", "actualAvailableQty", "inTransitQty", "projectedAvailableQty",
         "availableQty", "fulfillableQty", "shortageQty"}
OPS = {"gt": gt, "gte": ge, "lt": lt, "lte": le, "eq": eq, "ne": ne}


def hidden_columns(blocked):
    from .tools_a import PRIVATE

    denied = set(blocked) | PRIVATE | {"valuation_rate", "incoming_rate", "purchase_rate", "mobile_no", "email_id"}
    if set(blocked) & {"taxInclusiveRate", "salesPrice", "purchasePrice", "rate", "amount", "unitPrice", "grandTotal", "baseNetTotal"}:
        denied.update({"taxInclusiveRate", "grandTotal", "baseNetTotal", "amount", "outstanding", "invoiced", "paidAmount"})
    if set(blocked) & {"customerId", "partnerId", "supplierId"}:
        denied.update({"customerId", "partnerId", "supplierId", "partnerName"})
    if denied & {"stockQty", "actualQty", "balanceQty"}:
        denied.update({"balanceQty", "inQty", "outQty"})
    if denied & {"uom", "stockUom"}:
        denied.update({"uom", "stockUom"})
    if denied & {"sku", "productId"}:
        denied.update({"sku", "productId"})
    if denied & (STOCK | {"stockQty"}):
        denied.update(STOCK)
        denied.add("amount")
    if denied & {"quantity", "demandQty", "deliveredQty", "backorderQty"}:
        denied.update({"unreservedDemandQty", "remainingFreeAfterFill", "quantity", "demandQty", "deliveredQty", "backorderQty", "fulfillableQty", "shortageQty"})
    if denied & {"salesOrderId", "sourceOrderIds", "docId"}:
        denied.update({"salesOrderLineId", "salesOrderId", "sourceOrderIds", "docId", "sourceRowIds"})
    return denied


def project_result(data, permissions):
    hidden = hidden_columns(permissions["blockedFields"])
    if "rows" in hidden or (data.get("kind") == "shortage" and "shortageQty" in hidden):
        forbidden()
    if data.get("kind") == "comparison":
        # before/after values have field-dependent meaning.
        if any(r.get("field") in hidden for r in data["rows"]):
            forbidden()
    # Arbitrary derived columns cannot be re-projected after an input becomes restricted.
    if hidden.intersection(data.get("analysisInputs", [])):
        forbidden()
    result = sanitized(data, hidden)
    if hidden & {"warehouse", "customerId", "partnerId"}:
        result["coverage"] = f'已按当前授权范围过滤，共 {len(data["rows"])} 行'
    if hidden & {"rowId", "sourceRowIds"}:
        forbidden()
    result["columns"] = [col for col in result["columns"] if col.get("key") not in hidden and
                         col.get("key") not in (None, "[已脱敏]")]
    if not permissions["summary"]["canExport"] or len(result["columns"]) != len(data["columns"]):
        result["exports"] = []
    return result


def decimal(value):
    try:
        n = Decimal(str(value))
        if n.is_finite() and abs(n.adjusted()) <= 30:
            return n
    except (ValueError, InvalidOperation):
        pass
    invalid("数值无效或单位不一致。")


def fmt(n):
    return format(n.normalize(), "f")


def table(kind, title, rows, source, coverage, *, as_of=None, complete=True, warnings=(), **extra):
    if source not in SOURCES:
        invalid("数据来源无法确认。")
    stamp = as_of or now_iso()
    public = []
    for i, row in enumerate(rows, 1):
        item = {k: v for k, v in row.items() if k in LABELS or kind == "sandbox_analysis"}
        item["rowId"] = item.get("rowId") or f"row_{i}"
        item.setdefault("source", source)
        item.setdefault("asOf", stamp)
        public.append(item)
    keys = {k for row in public for k in row} or {"rowId"}
    columns = [{"key": k, "label": label, "align": "right" if k in NUMERIC else "left"}
               for k, label in LABELS.items() if k in keys]
    if kind == "sandbox_analysis":
        columns = [{"key": k, "label": LABELS.get(k, k), "align": "left"}
                   for k in dict.fromkeys(k for row in public for k in row)] or columns
    summary = {"totalRows": len(rows)}
    if kind == "shortage":
        summary.update(fulfillableCount=sum(decimal(r["fulfillableQty"]) > 0 for r in rows),
                       shortageCount=sum(decimal(r["shortageQty"]) > 0 for r in rows),
                       pendingCount=len(extra.get("pendingRows", [])))
    return {"kind": kind, "title": title, "source": source, "sourceLabel": SOURCES[source], "coverage": coverage,
            "asOf": stamp, "complete": complete, "warnings": list(warnings), "columns": columns, "rows": public,
            "summary": summary, "rowCount": len(rows), "exports": [], **extra}


def calculate_shortage(demand, stock, warehouse=""):
    """Sum each authorized order line once. A Bin is a snapshot, never an incremental receipt."""
    if demand["kind"] != "backorders" or stock["kind"] != "stock":
        invalid("缺口核算需要欠货明细与库存快照。")
    bins, groups = defaultdict(list), defaultdict(list)
    for row in stock["rows"]:
        bins[(row.get("sku"), row.get("warehouse"))].append(row)
    for row in demand["rows"]:
        groups[(row.get("sku"), warehouse or row.get("warehouse"))].append(row)
    rows, pending = [], []
    for i, ((sku, wh), lines) in enumerate(groups.items(), 1):
        entries = bins[sku, wh]
        item = {"rowId": f"row_{i}", "sku": sku, "productId": sku, "warehouse": wh,
                "productName": lines[0].get("productName"), "uom": lines[0].get("uom"),
                "sourceOrderIds": list(dict.fromkeys(r.get("salesOrderId") for r in lines)),
                "sourceRowIds": [r["rowId"] for r in lines]}
        if any((demand["source"] == "erpnext" or r.get("source") == "erpnext" or "ownLockedQty" in r)
               and r.get("ownLockedQty") in (None, "") for r in lines):
            pending.append({**item, "reason": "本单锁仓归属待核实，未估算缺口"})
            continue
        snapshot = entries[0] if len(entries) == 1 else {}
        pool = snapshot.get("freeAvailableQty")
        if pool is None:
            pool = snapshot.get("actualAvailableQty")
        if (not sku or not wh or pool in (None, "")
                or not snapshot.get("stockUom") or len(set(item["sourceRowIds"])) != len(lines)
                or any(r.get("uom") != snapshot["stockUom"] or r.get("demandQty") is None for r in lines)):
            pending.append({**item, "reason": "库存、原单行或单位待核实"})
            continue
        # A reservation may cover only its own line in its original warehouse.
        need = own = Decimal(0)
        for line in lines:
            qty = decimal(line["demandQty"])
            locked = decimal(line.get("ownLockedQty", 0)) if wh == line.get("warehouse") else Decimal(0)
            need += qty
            own += min(qty, max(Decimal(0), locked))
        # Allocate the single Bin snapshot once, after capping each line's credit.
        unreserved = need - own
        free = max(Decimal(0), decimal(pool))
        free_fill = min(unreserved, free)
        fill = own + free_fill
        rows.append({**item, "demandQty": fmt(need), "ownLockedQty": fmt(own),
                     "unreservedDemandQty": fmt(unreserved), "freeAvailableQty": fmt(free),
                     "availableQty": fmt(own + free), "fulfillableQty": fmt(fill),
                     "shortageQty": fmt(need - fill), "remainingFreeAfterFill": fmt(free - free_fill)})
    warnings = list(demand["warnings"]) + list(stock["warnings"])
    if pending:
        warnings.append(f"有 {len(pending)} 组锁仓归属、库存或单位未知，未估算缺口。")
    scope = f'{demand["coverage"]} · 核对仓库 {warehouse or "按原单分仓"} · 按商品汇总，先用本单锁仓，再分配仓内自由库存，不含在途'
    source = demand["source"] if stock["source"] == demand["source"] else "merged"
    return table("shortage", "欠货与库存缺口核对", rows, source, scope, as_of=stock["asOf"],
                 pendingRows=pending, warnings=warnings, complete=not pending and stock["complete"] and demand["complete"],
                 references=[demand["resultRef"], stock["resultRef"]])


def fields_of(data, fields):
    if not set(fields).issubset(c["key"] for c in data["columns"]):
        invalid("字段未授权或不在本次结果中。")


def _typed(key, x):
    if key in NUMERIC:
        return decimal(x)
    if isinstance(x, (str, int, float, bool)):
        return str(x)
    invalid("该列不支持此操作。")


def filter_rows(data, params):
    conditions = list(params.get("filters", []))
    if params.get("field"):
        conditions.append({"field": params["field"], "op": params["op"], "value": params.get("value")})
    rows, scope = list(data["rows"]), data["coverage"]
    for condition in conditions:
        key, op, value = (condition[k] for k in ("field", "op", "value"))
        fields_of(data, [key])
        if value is None or isinstance(value, list) != (op == "in") or (op == "contains" and key in NUMERIC):
            invalid("筛选条件类型不正确。")
        operand = [_typed(key, v) for v in value] if op == "in" else _typed(key, value)

        def matches(row):
            if row.get(key) is None:
                return False
            v = _typed(key, row[key])
            if op == "in":
                return v in operand
            if op == "contains":
                return operand in v
            return OPS[op](v, operand)

        rows = list(filter(matches, rows))
        scope += f" · {LABELS.get(key, key)} {op} {value}"
    sort = params.get("sortBy")
    if sort:
        fields_of(data, [sort])
        known = [r for r in rows if r.get(sort) is not None]
        rows = sorted(known, key=lambda r: _typed(sort, r[sort]), reverse=params["sortDir"] == "desc") + [
            r for r in rows if r.get(sort) is None]
    result = table(data["kind"], data["title"], rows, data["source"], scope + f" · 筛选后 {len(rows)} 行",
                   as_of=data["asOf"], warnings=data["warnings"], complete=data["complete"],
                   references=[data["resultRef"]], pendingRows=data.get("pendingRows", []))
    result["columns"] = data["columns"]
    for key in ("docstatusBasis", "analysisInputs", "inputSources"):
        if key in data:
            result[key] = data[key]
    return result


def summarize_rows(data, params):
    keys = list(dict.fromkeys(params["groupBy"] + [k for k in ("currency", "uom", "stockUom")
                                               if any(k in r for r in data["rows"])]))
    metrics = params["metrics"]
    fields_of(data, keys + metrics)
    if (set(metrics) & {"grandTotal", "baseNetTotal", "amount", "paidAmount", "outstanding", "invoiced"} and "currency" not in keys
            or any(m.endswith("Qty") or m == "quantity" for m in metrics)
            and not {"uom", "stockUom"}.intersection(keys)):
        invalid("缺少币种或计量单位，不允许混合汇总。")
    if not metrics or not set(metrics).issubset(NUMERIC) or set(keys).intersection(metrics):
        invalid("请选择有权限的数值列进行汇总。")
    groups = defaultdict(list)
    for row in data["rows"]:
        if any(row.get(k) is None or isinstance(row[k], list) for k in keys + metrics):
            invalid("分组、单位或数值不完整，无法安全汇总。")
        groups[tuple(row[k] for k in keys)].append(row)
    rows = []
    for key, lines in groups.items():
        rows.append({**dict(zip(keys, key)), **{m: fmt(sum(decimal(r[m]) for r in lines)) for m in metrics},
                     "count": len(lines), "sourceRowIds": [r["rowId"] for r in lines]})
    result = table("summary", "分组汇总", rows, data["source"], data["coverage"], complete=data["complete"],
                   warnings=data["warnings"], references=[data["resultRef"]])
    result["totals"] = result["rows"]
    return result


def compare_rows(left, right, keys):
    if not keys:
        invalid("请选择匹配键。")
    indexes = []
    for data in (left, right):
        fields_of(data, keys)
        index = defaultdict(list)
        for row in data["rows"]:
            key = tuple(_typed(k, row[k]) if row.get(k) is not None else None for k in keys)
            index[key].append(row)
        indexes.append(index)
    added, removed, changes, unmatched = [], [], [], []
    for key in dict.fromkeys([*indexes[0], *indexes[1]]):
        a, b = [index.get(key, []) for index in indexes]
        if None in key or len(a) > 1 or len(b) > 1:
            unmatched.extend([{**r, "leftRowId": r["rowId"], "change": "原表待核"} for r in a])
            unmatched.extend([{**r, "rightRowId": r["rowId"], "change": "新表待核"} for r in b])
        elif not a:
            added.append({**b[0], "change": "新增", "rightRowId": b[0]["rowId"]})
        elif not b:
            removed.append({**a[0], "change": "移除", "leftRowId": a[0]["rowId"]})
        else:
            for field in sorted((a[0].keys() | b[0].keys()) - {"rowId", "asOf", "source"}):
                if a[0].get(field) != b[0].get(field):
                    changes.append({**dict(zip(keys, key)), "leftRowId": a[0]["rowId"], "rightRowId": b[0]["rowId"],
                                    "change": "修改", "field": field, "before": a[0].get(field), "after": b[0].get(field)})
    return table("comparison", "明细对比", added + removed + changes + unmatched, "merged",
                 left["coverage"] + " / " + right["coverage"], added=added, removed=removed, modified=changes,
                 unmatchedRows=unmatched, references=[left["resultRef"], right["resultRef"]],
                 complete=left["complete"] and right["complete"] and not unmatched,
                 warnings=["存在重复键或缺少匹配键，请核对。"] if unmatched else [])


def _read_ledger(box, name, args, warehouses):
    from ..auth import ROLE_NAMES

    store = box.repo.store
    if name == "get_backorders":
        rows = []
        for item in store.query_backorders(sales_order_id=args.get("salesOrderId"),
                                           customer_id=args.get("customerId"), only_open=True):
            if (args.get("customerId") and item["customerId"] != args["customerId"]
                    or args.get("dateFrom", "") > item["orderDate"]
                    or (args.get("dateTo") or item["orderDate"]) < item["orderDate"]):
                continue
            order = store.get_order_record(item["salesOrderId"])
            if not order or order["orderType"] != "sales_order":
                continue
            doc = order["payload"]
            if doc.get("companyId") != box.session["companyId"]:
                continue
            locations = {r.get("warehouse") or r.get("warehouseId") for r in doc.get("lines", [])
                         if r.get("productId") == item["productId"]}
            wh = next(iter(locations)) if len(locations) == 1 else None
            if warehouses is not None and wh not in warehouses:
                continue
            rows.append({**item, "rowId": item["id"], "sku": item["productId"], "warehouse": wh,
                         "transactionDate": item["orderDate"], "quantity": item["orderedQty"],
                         "deliveredQty": item["shippedQty"], "demandQty": item["backorderQty"]})
        return rows
    if name == "list_alerts":
        rows = []
        for alert in store.list_alerts(category=args["category"], status=args["status"], limit=-1):
            scope = alert["payload"]
            target = ROLE_NAMES.get(alert["targetRole"], alert["targetRole"])
            if not box.repo.actor["isAdmin"] and target not in box.repo.actor["canonicalRoles"]:
                continue
            if (scope.get("companyId", box.repo.erp.default_company_id) != box.session["companyId"]
                    or warehouses is not None and scope.get("warehouse") not in warehouses):
                continue
            rows.append({**{k: alert[k] for k in ("category", "status", "severity", "entityId", "lastDetectedAt")},
                         **{k: scope[k] for k in ("minStockQty", "availableQty", "threshold", "uom",
                                                  "expectedReshipDate", "warehouse") if k in scope},
                         "reason": {"low_stock": "库存低于阈值", "backorder_overdue": "欠货超期",
                                    "order_sla": "单据超期"}.get(alert["category"], "已登记预警"),
                         "rowId": str(alert["id"])})
        return rows
    rows = []
    for order in store.list_order_records(order_type="sales_order", limit=-1):
        oid, payload = order["erpOrderId"], order["payload"]
        if (args.get("salesOrderId") and oid != args["salesOrderId"] or
                args.get("customerId") and order["partnerId"] != args["customerId"] or
                payload.get("companyId") != box.session["companyId"]):
            continue
        parcels = store.list_parcels(sales_order_id=oid)
        if name == "lookup_tracking" and warehouses is None:
            rows.extend({k: p[k] for k in ("carrierName", "trackingNo", "salesOrderId", "shipmentId", "shippedAt")}
                        for p in parcels if not p["shipmentId"] and
                        (not args.get("trackingNo") or args["trackingNo"] == p["trackingNo"]))
        for batch in store.list_shipments(sales_order_id=oid):
            linked = [p for p in parcels if p["shipmentId"] == batch["id"]]
            if warehouses is not None and (not batch["items"] or any(
                    r.get("warehouse") not in warehouses for r in batch["items"])):
                continue
            if name == "lookup_tracking":
                rows.extend({k: p[k] for k in ("carrierName", "trackingNo", "salesOrderId", "shipmentId", "shippedAt")}
                            for p in linked if not args.get("trackingNo") or args["trackingNo"] == p["trackingNo"])
            else:
                for r in batch["items"]:
                    rows.append({"salesOrderId": oid, "shipmentId": batch["id"], "sku": r.get("productId"),
                                 "productName": r.get("productName"), "uom": r.get("uom"),
                                 "warehouse": r.get("warehouse"), "shippedQty": r.get("shipQty", r.get("quantity")),
                                 "packingListRef": batch["id"] if batch.get("packingListXlsxPath") else None,
                                 "trackingNo": [p["trackingNo"] for p in linked]})
    return rows


def _parse_bool(val):
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    if isinstance(val, str):
        s = val.strip().lower()
        if s in ("true", "1", "yes", "on"):
            return True
        if s in ("false", "0", "no", "off", ""):
            return False
    return False


def _annotate_quotation_rows(rows):
    has_cancelled = False
    has_expired = False
    has_lost = False
    for row in rows:
        raw_status = str(row.get("status") or "").strip()
        lower_status = raw_status.lower()
        raw_erp = str(row.get("erpStatus") or "").strip()
        if row.get("docstatus") is not None:
            ds = int(row["docstatus"])
        elif lower_status == "cancelled" or raw_erp == "Cancelled" or _parse_bool(row.get("isCancelled")):
            ds = 2
        elif lower_status in ("submitted", "open", "ordered"):
            ds = 1
        else:
            ds = 0
        cancelled = _parse_bool(row.get("isCancelled")) or ds == 2 or lower_status == "cancelled" or raw_erp == "Cancelled"
        valid_till = str(row.get("validTill") or "").strip()
        expired = _parse_bool(row.get("isExpired")) or raw_erp == "Expired" or lower_status == "expired"
        if not expired and valid_till:
            try:
                expired = date.fromisoformat(valid_till[:10]) < date.today()
            except ValueError:
                pass
        lost = raw_erp == "Lost" or lower_status == "lost"
        row["docstatus"] = 2 if cancelled else ds
        row["isCancelled"] = cancelled
        row["isExpired"] = expired
        if cancelled:
            row["status"] = "cancelled"
            row["isEffective"] = False
            row["warning"] = row.get("warning") or "该报价单已撤销，不可作为有效报价引用"
            has_cancelled = True
        elif expired:
            row["isEffective"] = False
            row["warning"] = row.get("warning") or "该报价单已过期，请重新核价"
            has_expired = True
        elif lost:
            row["isEffective"] = False
            row["warning"] = row.get("warning") or "该报价单已失单失效，不可作为有效报价引用"
            has_lost = True
        else:
            row["isEffective"] = bool(ds == 1 and raw_erp not in ("Lost", "Expired", "Cancelled"))
    extra_warnings = []
    if has_cancelled:
        extra_warnings.append("包含已撤销报价单，不可作为有效报价引用。")
    if has_expired:
        extra_warnings.append("包含已过期报价单，请重新核价。")
    if has_lost:
        extra_warnings.append("包含已失单失效报价单，不可作为有效报价引用。")
    return extra_warnings


def _read(box, name, params, perms):
    repo = box.repo
    erp = repo.erp
    live = repo.actor["authMode"] == "erpnext_session"
    if live != (erp.mode_name == "erpnext"):
        raise ErpAdapterError(503, "LIVE_UNAVAILABLE", "当前实站数据源不可用，未使用演练数据。")
    kind, title = KINDS[name]
    limit = perms["scopes"]["warehouses"]
    requested = params.get("warehouses", [])
    if requested and any("," in value or not value.strip() for value in requested):
        invalid("仓库名称无效。")
    if limit is not None:
        visible = sorted(set(limit).intersection(requested)) if requested else limit
        if not visible:
            forbidden()
    else:
        visible = requested or None
    if name == "query_erp_report":
        if params["warehouse"] and visible is not None and params["warehouse"] not in visible:
            forbidden()
        payload = {**params, "companyId": box.session["companyId"]}
        if visible is not None:
            payload["warehouses"] = visible
        result = erp.query_analytics(**repo.kw, payload=payload)
        if result.get("source") != erp.mode_name:
            raise ErpAdapterError(503, "LIVE_UNAVAILABLE", "报表数据来源无法核实。")
        rows = result["rows"]
        if any(r.get("companyId", payload["companyId"]) != payload["companyId"] or
               visible is not None and r.get("warehouse") and r["warehouse"] not in visible for r in rows):
            forbidden()
        complete = result["complete"] and len(rows) <= params["limit"]
        q_warnings = []
        if result["doctype"] == "Quotation":
            q_warnings = _annotate_quotation_rows(rows[:params["limit"]])
        if not complete:
            q_warnings.insert(0, "仅返回授权范围内部分记录，不能作为完整合计。")
        return table(kind, title, rows[:params["limit"]], result["source"], result["coverage"],
                     as_of=result["asOf"], complete=complete, docstatusBasis=result["docstatusBasis"],
                     mode=result["mode"], doctype=result["doctype"], reportName=result.get("reportName", ""),
                     warnings=q_warnings)
    if name in ("list_alerts", "lookup_tracking"):
        if live:
            raise ErpAdapterError(503, "LIVE_UNAVAILABLE", "当前实站未接通可验证归属的物流或预警台账。")
        if name == "lookup_tracking" and not (params["trackingNo"] or params["salesOrderId"]):
            invalid("请提供运单号或订单号。")
        rows = _read_ledger(box, name, params, visible)
        source = "assistant_ledger"
        if name == "lookup_tracking" and not rows and (params["trackingNo"].startswith("DEMO-") or
                                                       params["salesOrderId"].startswith("SO-A-")):
            require_tool(perms, "get_shipments")
            batches = erp.get_shipments(**repo.kw, salesOrderId=params["salesOrderId"], warehouses=visible)
            rows = [r for r in batches["rows"] if not params["trackingNo"] or r.get("trackingNo") == params["trackingNo"]]
            source = "synthetic"
        return table(kind, title, rows, source, f"仅已有记录 {len(rows)} 行，未触发扫描或物流更新")
    filters = {**params, "companyId": box.session["companyId"]}
    if "includeCancelled" in filters:
        filters["includeCancelled"] = _parse_bool(filters["includeCancelled"])
    if visible:
        filters["warehouses"] = visible
    snapshot = getattr(erp, name)(**repo.kw, **filters)
    if snapshot.get("status") == "unavailable":
        raise ErpAdapterError(503, "LIVE_UNAVAILABLE", title + "数据源不可用。")
    rows = snapshot["items" if name == "search_documents" else "rows"]
    rows = [r for r in rows if r.get("companyId", filters["companyId"]) == filters["companyId"]
            and (name == "search_documents" or visible is None or r.get("warehouse") in visible)]
    source, scope = snapshot["source"], snapshot["coverage"]
    if name in ("get_shipments", "get_backorders") and not live:
        ledger = _read_ledger(box, name, params, visible)
        if name == "get_backorders":
            native_orders = {r["salesOrderId"] for r in rows}
            ledger = [r for r in ledger if r["salesOrderId"] not in native_orders]
        if ledger:
            source = "merged" if rows else "assistant_ledger"
            rows = [{**r, "source": "synthetic"} for r in rows] + [{**r, "source": "assistant_ledger"} for r in ledger]
            scope += f" · 助手台账 {len(ledger)} 行"
    if params.get("customerId"):
        scope = params["customerId"] + " · " + scope
    if visible:
        scope += " · " + "、".join(visible)
    extra = {k: snapshot[k] for k in ("total", "page", "pageSize", "hasMore") if k in snapshot}
    warnings = list(snapshot.get("warnings", []))
    if name == "search_documents" and params.get("docType") == "quotation":
        warnings.extend(_annotate_quotation_rows(rows))
    if name == "get_stock" and (not rows or any(r.get("freeAvailableQty") is None and r.get("actualAvailableQty") is None for r in rows)
            or set(params["skus"]) - {r.get("sku") for r in rows}):
        warnings.append("部分库存快照缺失或实际可发未知，不按零估算。")
    return table(kind, title, rows, source, scope, as_of=snapshot["asOf"], complete=snapshot["complete"] and not warnings,
                 warnings=warnings, **extra)


def export_file(box, data, params):
    repo = box.repo
    perms = repo.permissions(fresh=True)
    require_tool(perms, "export_file")
    if not perms["summary"]["canExport"] or not data["columns"]:
        forbidden()
    fields = params["fields"]
    fields_of(data, fields)
    columns = [col for col in data["columns"] if not fields or col["key"] in fields]
    if data["kind"] == "shortage" and params["format"] == "pdf" and not fields:
        # SKU is also productId. The page header already shows the source and snapshot time.
        columns = [col for col in columns if col["key"] not in {"productId", "source", "asOf"}]
    export_id, ext = uid("exp"), params["format"]
    meta = {"exportId": export_id, "filename": f'{data["title"]}.{ext}', "format": ext,
            "downloadUrl": "/api/v2/agent/exports/" + export_id, "rowCount": len(data["rows"]),
            "coverage": data["coverage"], "source": data["source"], "asOf": data["asOf"],
            "resultRef": data["resultRef"]}
    repo.export_dir.mkdir(parents=True, exist_ok=True)
    path = repo.export_dir / f"{export_id}.{ext}"
    try:
        render_result(path, data, columns)
        repo.get(box.sid, fresh=True)
        require_tool(repo.permissions(), "export_file")
        scope = {**meta, "sessionId": box.sid, "ownerOperator": repo.owner,
                 "fields": [col["key"] for col in columns], "policyVersion": perms["policyVersion"]}
        repo.store.register_export(path.name, repo.owner, repo.actor["canonicalRoles"], [data["kind"]], scope)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return meta


def _sandbox(box, params, perms):
    from .sandbox_calc import analyze

    refs = params["resultRefs"]
    if len(set(refs)) != len(refs):
        invalid("请勿重复引用同一结果。")
    inputs = [project_result(box.repo.structured_result(box.sid, ref), perms) for ref in refs]
    try:
        output = analyze(params["code"], {d["resultRef"]: d["rows"] for d in inputs})
    except ValueError as exc:
        invalid(str(exc))
    title = re.sub(r'[/\\:*?"<>|\x00-\x1f]', "", output["title"] or params["title"])[:64] or "内存数据分析"
    sources = [{k: d[k] for k in ("resultRef", "source", "asOf", "coverage", "complete")} for d in inputs]
    warnings = list(dict.fromkeys(w for d in inputs for w in d["warnings"]))
    if any(not d["complete"] and not d["warnings"] for d in inputs):
        warnings.append("输入数据仅覆盖部分记录，请核对范围。")
    scope = " / ".join(f'{d["sourceLabel"]} {d["asOf"]} {d["coverage"][:300]}' for d in inputs)
    for row in output["rows"]:
        for key in ("rowId", "source", "asOf"):
            row.pop(key, None)
    data = table("sandbox_analysis", title, output["rows"], "merged", scope, references=refs,
                 inputSources=sources, warnings=warnings, complete=all(d["complete"] for d in inputs),
                 analysisInputs=sorted({c["key"] for d in inputs for c in d["columns"]} |
                                       {k for d in inputs for k in d.get("analysisInputs", [])}))
    data["summary"] = {**output["summary"], **data["summary"]}
    return data


def invoke_b(box, name, params):
    perms = box.repo.permissions()
    hidden = hidden_columns(perms["blockedFields"])

    def read(key):
        return box.repo.structured_result(box.sid, params[key])

    if name in KINDS:
        try:
            data = _read(box, name, params, perms)
        except ErpAdapterError as exc:
            if exc.status_code < 500 and exc.status_code not in (404, 405):
                raise
            source = "erpnext" if box.repo.actor["authMode"] == "erpnext_session" else "synthetic"
            return {"status": "unavailable", "resultRef": None, "source": source, "asOf": now_iso(),
                    "scope": {"sessionId": box.sid}, "complete": False, "warnings": ["数据源未返回有效记录。"],
                    "nextActions": ["稍后重试"], "data": {}, "summary": KINDS[name][1] + "数据源不可用。"}
    elif name == "run_analysis_sandbox":
        data = _sandbox(box, params, perms)
    elif name == "calculate_shortage":
        if "shortageQty" in hidden:
            forbidden()
        data = calculate_shortage(read("demandRef"), read("stockRef"), params["warehouse"])
    elif name == "filter_rows":
        data = filter_rows(read("resultRef"), params)
    elif name == "summarize_rows":
        data = summarize_rows(read("resultRef"), params)
    elif name == "compare_rows":
        data = compare_rows(read("leftRef"), read("rightRef"), params["keys"])
    else:
        original = read("resultRef")
        meta = export_file(box, original, params)
        box.working_result = {**original, "exports": [*original["exports"], meta]}
        box.exports.append(meta)
        return {"status": "ok", "resultRef": original["resultRef"], "source": original["source"],
                "scope": {"sessionId": box.sid}, "coverage": original["coverage"], "asOf": original["asOf"],
                "complete": original["complete"], "warnings": original["warnings"], "nextActions": [],
                "data": meta, "artifacts": [meta], "summary": f'已导出 {meta["rowCount"]} 行授权明细'}
    ref = uid("res")
    data = project_result({**data, "resultRef": ref}, perms)
    status = "partial" if not data["complete"] else ("ok" if data["rows"] else "empty")
    result = {"status": status, "resultRef": ref, "source": data["source"], "asOf": data["asOf"],
              "scope": {"sessionId": box.sid, "companyId": box.session["companyId"]}, "coverage": data["coverage"],
              "complete": data["complete"], "warnings": data["warnings"], "nextActions": [], "data": data,
              "summary": f'{data["title"]}，共 {data["rowCount"]} 行'}
    box.repo.result(box.sid, box.rid, name, result)
    box.refs[ref] = result
    box.working_result = data
    return result
