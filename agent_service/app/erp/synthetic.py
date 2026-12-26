"""Synthetic L3 ERP adapter for offline/disposable local execution with the exact L3 contract."""

from __future__ import annotations

import hashlib
from copy import deepcopy
from functools import wraps
from threading import RLock
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from ..agent.registry import DOC_ROLES, FULFILLMENT, PURCHASE, SALES
from ..auth import actor_roles, get_current_actor_context
from .erpnext import _annotate_quotation_status, _parse_bool
from .port import ErpAdapter, ErpAdapterError, enforce_current_policy

ROLE_ALIASES = {
    "sales_clerk": "R1销售经办",
    "sales_manager": "R1销售经理",
    "purchase_clerk": "R1采购经办",
    "purchase_manager": "R1采购经理",
    "warehouse_clerk": "R1库存经办",
    "director": "R1业务负责人",
    "system_manager": "System Manager",
}
ALLOWED_QUOTATION_CREATOR_ROLES = {"R1销售经办", "R1销售经理", "System Manager"}
ALLOWED_QUOTATION_APPROVER_ROLES = {"R1销售经理", "R1业务负责人", "System Manager"}
ALLOWED_PO_CREATOR_ROLES = {"R1采购经办", "R1采购经理", "System Manager"}
ALLOWED_PO_APPROVER_ROLES = {"R1采购经理", "R1业务负责人", "System Manager"}

UOM_SYNONYMS = {
    "pcs": "件",
    "pc": "件",
    "piece": "件",
    "pieces": "件",
    "ea": "件",
    "个": "件",
    "件": "件",
    "box": "盒",
    "boxes": "盒",
    "盒": "盒",
    "ctn": "箱",
    "carton": "箱",
    "cartons": "箱",
    "箱": "箱",
    "set": "套",
    "sets": "套",
    "套": "套",
    "把": "把",
    "支": "支",
    "根": "支",
    "包": "包",
    "pack": "包",
}


def _require_role(operator, role, allowed=None):
    if not operator or operator == "Guest":
        raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录。")
    roles = actor_roles(role)
    if not roles or (allowed is not None and not roles.intersection(allowed)):
        raise ErpAdapterError(403, "FORBIDDEN", "当前岗位无权访问此业务。")
    return roles


def normalize_role(role: str) -> str:
    raw = (role or "").strip()
    return ROLE_ALIASES.get(raw, raw)


def normalize_uom_label(uom: str | None) -> str:
    raw = (uom or "").strip()
    if not raw:
        return ""
    return UOM_SYNONYMS.get(raw.lower(), raw)


def _fmt_dec(val: Decimal) -> str:
    q = val.quantize(Decimal("0.01"))
    return format(q, "f")


def _fmt_qty(val: Decimal) -> str:
    norm = val.normalize()
    if norm == norm.to_integral():
        return str(norm.quantize(Decimal("1")))
    text = format(norm, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _canonical_digest(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _check_quotation_usable(doc: dict[str, Any]) -> None:
    state = _annotate_quotation_status(dict(doc))
    if state["isCancelled"]:
        raise ErpAdapterError(409, "QUOTATION_CANCELLED", "该报价单已撤销，不可提交或确认。")
    if state["isExpired"] or state["erpStatus"] == "Lost":
        raise ErpAdapterError(409, "QUOTATION_EXPIRED", "该报价单已过期或失效，请重新核价。")


def _require_draft_scope(doc):
    actor = get_current_actor_context() or {}
    scopes = (actor.get("_permissions") or actor).get("scopes") or {}
    if scopes.get("companies") is not None and doc.get("companyId") not in scopes["companies"]:
        raise ErpAdapterError(403, "FORBIDDEN", "公司超出授权。")
    warehouses = scopes.get("warehouses")
    if warehouses is not None and any((r.get("warehouseId") or r.get("warehouse")) not in warehouses
                                      for r in doc.get("lines", [])):
        raise ErpAdapterError(403, "FORBIDDEN", "仓库超出授权。")


def _draft_write(fn):
    @wraps(fn)
    def guarded(self, **kw):
        with self._draft_lock:
            payload = kw["payload"]
            company = payload.get("companyId") or self.default_company_id
            if company != self.default_company_id:
                raise ErpAdapterError(403, "FORBIDDEN", "公司超出授权。")
            if any(key in payload for key in ("submit", "docstatus", "workflow_state")):
                raise ErpAdapterError(422, "INVALID_REQUEST", "只允许保存草稿。")
            _require_draft_scope({**payload, "companyId": company})
            target = self._orders.get(kw.get("order_id")) or self._quotations.get(kw.get("quotation_id"))
            if target:
                _require_draft_scope(target)
            return deepcopy(fn(self, **kw))
    return guarded


class SyntheticErpAdapter(ErpAdapter):
    """In-memory synthetic ERP adapter mirroring ERPNext v16 + hardware_erp pricing, UOM & approval guards."""

    mode_name = "synthetic"

    def __init__(self, extra_products: list[dict[str, Any]] | None = None) -> None:
        self._draft_lock = RLock()
        self._companies = [
            {"id": "R1合成五金贸易有限公司", "label": "R1合成五金贸易有限公司"},
        ]
        self._customers = [
            {
                "id": "CUST-A",
                "label": "客户A（华东精密机电）",
                "aliases": ["客户A", "客户a", "A客户", "Customer A", "华东精密"],
                "priceList": "预设售价2档",
                "tierLabel": "二级客户（预设售价2档）",
                "customerGroup": "二级签约客户",
                "currency": "CNY",
            },
            {
                "id": "CUST-B",
                "label": "客户B（北方工具贸易）",
                "aliases": ["客户B", "客户b", "B客户", "Customer B", "北方工具"],
                "priceList": "预设售价1档",
                "tierLabel": "一级大客户（预设售价1档）",
                "customerGroup": "一级核心客户",
                "currency": "CNY",
            },
            {
                "id": "CUST-C",
                "label": "客户C（零售散客）",
                "aliases": ["客户C", "客户c", "零售客户", "Customer C"],
                "priceList": "零售价",
                "tierLabel": "零售客户（零售价）",
                "customerGroup": "普通客户",
                "currency": "CNY",
            },
        ]
        self._products: list[dict[str, Any]] = [
            {
                "id": "HW-BOLT-M8X30",
                "label": "304不锈钢内六角螺栓 M8×30",
                "englishName": "304 Stainless Hex Socket Cap Bolt M8x30",
                "specification": "M8×30",
                "model": "DIN912-M8-30",
                "uom": "件",
                "uomConversions": {"件": "1", "盒": "50", "箱": "500"},
                "minimumSale": "0.65",
                "costPrice": "0.52",
                "stockQty": "1200",
                "abcClass": "A",
                "isFrequentlyUsed": True,
                "minStockQty": "300",
                "avgDailySales": "80",
                "leadTimeDays": 5,
                "preferredSupplier": "SUP-01",
                "keywords": ["内六角螺栓", "不锈钢螺栓", "螺栓", "M8*30", "M8x30", "M8×30", "DIN912", "bolt"],
                "prices": {
                    "零售价": "1.20",
                    "预设售价1档": "0.80",
                    "预设售价2档": "0.90",
                    "预设售价3档": "1.00",
                    "预设售价4档": "1.08",
                    "预设售价5档": "1.15",
                },
                "partyPrices": {},
            },
            {
                "id": "HW-NUT-M8",
                "label": "304不锈钢六角螺母 M8",
                "englishName": "304 Stainless Hex Nut M8",
                "specification": "M8",
                "model": "DIN934-M8",
                "uom": "件",
                "uomConversions": {"件": "1", "盒": "100", "箱": "1000"},
                "minimumSale": "0.22",
                "costPrice": "0.17",
                "stockQty": "3500",
                "abcClass": "A",
                "isFrequentlyUsed": True,
                "minStockQty": "500",
                "avgDailySales": "150",
                "leadTimeDays": 5,
                "preferredSupplier": "SUP-01",
                "keywords": ["六角螺母", "不锈钢螺母", "螺母", "M8螺母", "DIN934", "nut"],
                "prices": {
                    "零售价": "0.45",
                    "预设售价1档": "0.28",
                    "预设售价2档": "0.32",
                    "预设售价3档": "0.36",
                    "预设售价4档": "0.40",
                    "预设售价5档": "0.42",
                },
                "partyPrices": {},
            },
            {
                "id": "HW-WRENCH-14",
                "label": "铬钒钢棘轮梅花扳手 14mm",
                "englishName": "Cr-V Ratchet Combination Wrench 14mm",
                "specification": "14mm",
                "model": "CRV-RW-14",
                "uom": "把",
                "uomConversions": {"把": "1", "套": "5", "箱": "20"},
                "minimumSale": "22.00",
                "costPrice": "18.00",
                "stockQty": "85",
                "abcClass": "A",
                "isFrequentlyUsed": True,
                "minStockQty": "60",
                "avgDailySales": "15",
                "leadTimeDays": 7,
                "preferredSupplier": "SUP-02",
                "keywords": ["梅花扳手", "棘轮扳手", "扳手", "14mm", "CRV-RW-14", "wrench"],
                "prices": {
                    "零售价": "38.00",
                    "预设售价1档": "26.00",
                    "预设售价2档": "29.00",
                    "预设售价3档": "32.00",
                    "预设售价4档": "35.00",
                    "预设售价5档": "36.50",
                },
                "partyPrices": {"CUST-A": "27.50"},
            },
            {
                "id": "HW-DRILL-6MM",
                "label": "含钴麻花钻头 6.0mm",
                "englishName": "M35 Cobalt Twist Drill Bit 6.0mm",
                "specification": "6.0mm",
                "model": "M35-DB-60",
                "uom": "支",
                "uomConversions": {"支": "1", "盒": "10", "箱": "100"},
                "minimumSale": "6.50",
                "costPrice": "5.10",
                "stockQty": "240",
                "abcClass": "B",
                "isFrequentlyUsed": True,
                "minStockQty": "100",
                "avgDailySales": "20",
                "leadTimeDays": 6,
                "preferredSupplier": "SUP-02",
                "keywords": ["麻花钻头", "含钴钻头", "钻头", "6mm", "6.0mm", "M35", "drill"],
                "prices": {
                    "零售价": "12.00",
                    "预设售价1档": "8.20",
                    "预设售价2档": "9.00",
                    "预设售价3档": "9.80",
                    "预设售价4档": "10.50",
                    "预设售价5档": "11.20",
                },
                "partyPrices": {},
            },
        ]
        if extra_products:
            existing_ids = {p["id"] for p in self._products}
            for item in extra_products:
                if item.get("id") and item["id"] not in existing_ids:
                    self._products.append(item)
                    existing_ids.add(item["id"])

        self._suppliers = [
            {
                "id": "SUP-01",
                "label": "温州恒固紧固件厂",
                "aliases": ["恒固", "温州恒固", "紧固件厂", "SUP-01"],
                "leadDays": 5,
                "currency": "CNY",
            },
            {
                "id": "SUP-02",
                "label": "江苏精工工具制造厂",
                "aliases": ["精工工具", "江苏精工", "工具厂", "SUP-02"],
                "leadDays": 7,
                "currency": "CNY",
            },
            {
                "id": "SUP-TAOBAO",
                "label": "淘宝/1688零星采购总户",
                "aliases": ["淘宝", "1688", "零星采购", "Taobao"],
                "leadDays": 3,
                "currency": "CNY",
            },
        ]
        self._quotations: dict[str, dict[str, Any]] = {}
        self._orders: dict[str, dict[str, Any]] = {}
        self._idempotency: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}
        self._seq = 0
        self._order_seq = 0

    @property
    def default_company_id(self):
        return self._companies[0]["id"]

    def _visible_warehouses(self, tool, operator, role, filters, roles=None):
        _require_role(operator, role, roles)
        enforce_current_policy(tool, company=filters.get("companyId"))
        actor = get_current_actor_context() or {}
        scopes = (actor.get("_permissions") or actor).get("scopes") or {}
        if (filters.get("companyId", self.default_company_id) != self.default_company_id or
                scopes.get("companies") is not None and self.default_company_id not in scopes["companies"]):
            raise ErpAdapterError(403, "FORBIDDEN", "公司超出授权。")
        visible = {"一号仓", "二号仓"}
        if scopes.get("warehouses") is not None:
            visible.intersection_update(scopes["warehouses"])
        if filters.get("warehouses"):
            visible.intersection_update(filters["warehouses"])
        return visible

    @staticmethod
    def _snapshot(rows, label):
        return {"rows": rows, "source": "synthetic", "asOf": datetime.now(timezone.utc).isoformat(),
                "coverage": f"演练{label}授权范围内 {len(rows)} 行", "complete": True}

    def get_stock(self, *, operator, role, **filters):
        visible = self._visible_warehouses("get_stock", operator, role, filters)
        rows = []
        # First warehouse (on hand, reserved, inbound). The second holds the rest of the legacy total.
        bins = {"HW-BOLT-M8X30": (80, 10, 40), "HW-NUT-M8": (120, 20, 30),
                "HW-WRENCH-14": (30, 5, 10), "HW-DRILL-6MM": (100, 10, 15)}
        rates = {"HW-BOLT-M8X30": "1.13", "HW-NUT-M8": "0.57", "HW-WRENCH-14": "11.30", "HW-DRILL-6MM": "5.65"}
        for p in self._products:
            sku = p["id"]
            if filters.get("skus") and sku not in filters["skus"]:
                continue
            total = Decimal(str(p["stockQty"])) if p.get("stockQty") is not None else None
            first, reserved, incoming = bins.get(sku, (None, None, None))
            for wh in sorted(visible):
                qty = held = transit = available = projected = None
                if first is not None and total is not None:
                    qty = min(total, Decimal(first)) if wh == "一号仓" else max(Decimal(0), total - first)
                    held, transit = (reserved, incoming) if wh == "一号仓" else (2, 5)
                    available = qty - held
                    projected = available + transit
                price = rates.get(sku)
                amount = ((qty * Decimal(price)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
                          if qty is not None and price is not None else None)
                values = dict(actualQty=qty, reservedQty=held, inTransitQty=transit,
                              taxInclusiveRate=price, amount=amount, reservedStockQty=held,
                              unsettledOutQty=0 if qty is not None else None,
                              pendingSoQty=0 if qty is not None else None,
                              unsettledInQty=0 if qty is not None else None,
                              pendingPoQty=transit,
                              coveredDraftOutQty=0 if qty is not None else None,
                              uncoveredDraftOutQty=0 if qty is not None else None,
                              freeAvailableQty=max(0, available) if available is not None else None,
                              actualAvailableQty=available, projectedAvailableQty=projected)
                rows.append({"sku": sku, "productId": sku, "productName": p["label"], "warehouse": wh,
                             "impaCode": "DEMO-" + sku, "shortName": p["label"].split()[0],
                             "stockUom": p["uom"], "companyId": self.default_company_id,
                             "basis": "实际可发为现存减占用，预计可用另加在途",
                             **{k: str(v) if v is not None else None for k, v in values.items()}})
        return self._snapshot(rows, "分仓库存")

    def _demo_lines(self, tool, operator, role, filters):
        visible = self._visible_warehouses(tool, operator, role, filters, FULFILLMENT)
        products = {p["id"]: p for p in self._products}
        fixtures = [
            ("SO-A-001", "HW-BOLT-M8X30", "一号仓", 60, 10),
            ("SO-A-002", "HW-BOLT-M8X30", "一号仓", 35, 5),
            ("SO-A-003", "HW-NUT-M8", "一号仓", 150, 25),
            ("SO-A-004", "HW-DRILL-6MM", "一号仓", 20, 0),
            ("SO-A-005", "HW-WRENCH-14", "二号仓", 30, 0),
        ]
        for order, sku, wh, qty, sent in fixtures:
            day = "2026-12-20"
            if (wh not in visible or filters.get("customerId") not in ("", None, "CUST-A")
                    or filters.get("salesOrderId") not in ("", None, order)
                    or filters.get("dateFrom", "") > day or (filters.get("dateTo") or day) < day):
                continue
            p = products[sku]
            yield {"rowId": order + "-1", "salesOrderId": order, "sku": sku, "productId": sku,
                   "productName": p["label"], "warehouse": wh, "uom": p["uom"], "stockUom": p["uom"],
                   "customerId": "CUST-A", "companyId": self.default_company_id, "transactionDate": day,
                   "quantity": str(qty), "deliveredQty": str(sent), "demandQty": str(qty - sent),
                   "backorderQty": str(qty - sent)}

    def get_backorders(self, *, operator, role, **filters):
        rows = list(self._demo_lines("get_backorders", operator, role, filters))
        for row in rows:
            row.update(salesOrderLineId=row["rowId"], ownLockedQty="0", unreservedDemandQty=row["demandQty"])
        return self._snapshot(rows, "欠货")

    def get_shipments(self, *, operator, role, **filters):
        rows = []
        for row in self._demo_lines("get_shipments", operator, role, filters):
            if row["deliveredQty"] == "0":
                continue
            order = row["salesOrderId"]
            rows.append({**row, "shipmentId": "DN-" + order, "shippedQty": row["deliveredQty"],
                         "packingListRef": "PACK-" + order, "trackingNo": "DEMO-" + order})
        return self._snapshot(rows, "发货批次")

    def query_analytics(self, *, operator, role, payload):
        reports = {"Stock Balance": "Bin", "Stock Ledger": "Bin", "Sales Analytics": "Sales Order",
                   "Purchase Analytics": "Purchase Order", "Accounts Receivable": "Sales Invoice",
                   "Accounts Payable": "Purchase Invoice", "Sales Order Analysis": "Sales Order",
                   "Purchase Order Analysis": "Purchase Order"}
        mode = payload.get("mode", "doctype")
        report = payload.get("reportName", "") if mode == "report" else ""
        dt = reports.get(report) if mode == "report" else payload.get("doctype")
        masters = {"Item", "Bin", "Customer", "Supplier"}
        allowed = {"Quotation": SALES, "Sales Order": SALES, "Delivery Note": FULFILLMENT,
                   "Sales Invoice": SALES, "Purchase Order": PURCHASE, "Purchase Receipt": PURCHASE,
                   "Purchase Invoice": PURCHASE, "Payment Entry": SALES & PURCHASE, "Customer": SALES,
                   "Supplier": PURCHASE, "Bin": None, "Item": None}
        if mode not in ("report", "doctype") or dt not in allowed:
            raise ErpAdapterError(403, "FORBIDDEN", "未授权的单据或报表。")
        visible = self._visible_warehouses("query_erp_report", operator, role, payload, allowed[dt])
        wh = payload.get("warehouse")
        if not visible or (wh and wh not in visible):
            raise ErpAdapterError(403, "FORBIDDEN", "仓库超出授权。")
        if wh:
            visible = {wh}
        limit = payload.get("limit", 100)
        basis = str(payload.get("docstatus", "submitted"))
        basis = {"submitted": "1", "draft": "0"}.get(basis, basis)
        start, end = payload.get("dateFrom"), payload.get("dateTo")
        try:
            if start:
                date.fromisoformat(start)
            if end:
                date.fromisoformat(end)
            if start and end and start > end or type(limit) is not int or limit < 1 or basis not in ("0", "1", "2", "all"):
                raise ValueError
        except (TypeError, ValueError):
            raise ErpAdapterError(422, "INVALID_INPUT", "日期、单据状态或行数无效。") from None
        limit = min(limit, 500)
        returns = payload.get("isReturn", None if payload.get("includeReturns", True) else False)
        if report and (basis != "1" or returns is not None):
            raise ErpAdapterError(422, "INVALID_INPUT", "原生报表沿用原生口径。")
        rows = []
        if dt == "Bin":
            rows = self.get_stock(operator=operator, role=role, warehouses=sorted(visible))["rows"]
        elif dt == "Item":
            rows = [{"sku": r["id"], "productName": r["label"], "stockUom": r["uom"]} for r in self._products]
        elif dt in ("Customer", "Supplier"):
            rows = [{"docId": r["id"], "partnerName": r["label"]}
                    for r in (self._customers if dt == "Customer" else self._suppliers)
                    if not payload.get("partnerId") or r["id"] == payload["partnerId"]]
        else:
            with self._draft_lock:
                docs = deepcopy(list((self._quotations if dt == "Quotation" else self._orders).values()))
            for doc in docs:
                if (doc.get("orderType", "quotation") != dt.lower().replace(" ", "_")
                        or doc.get("companyId") != self.default_company_id):
                    continue
                if visible != {"一号仓", "二号仓"} and (not doc.get("lines") or any(
                        (r.get("warehouse") or r.get("warehouseId")) not in visible for r in doc["lines"])):
                    continue
                party = doc.get("partnerId") or doc.get("customerId")
                day = doc.get("transactionDate") or doc.get("postingDate") or ""
                state = int(doc.get("docstatus", 0))
                is_return = bool(doc.get("isReturn", doc.get("is_return", False)))
                if (basis not in ("all", str(state)) or returns is not None and is_return != returns
                        or start and day < start or end and day > end
                        or payload.get("partnerId") and payload["partnerId"] != party
                        or payload.get("status") and payload["status"] != doc.get("status")):
                    continue
                row = {"docId": doc["id"], "docstatus": state, "partnerId": party,
                       "transactionDate": day, "isReturn": is_return,
                       **{k: doc.get(k) for k in ("companyId", "currency", "grandTotal", "status")}}
                if dt == "Quotation":
                    row["validTill"] = doc.get("validTill") or ""
                    row["erpStatus"] = doc.get("erpStatus") or ""
                    for flag_k in ("isCancelled", "isExpired", "isEffective"):
                        if flag_k in doc:
                            row[flag_k] = doc[flag_k]
                    _annotate_quotation_status(row)
                rows.append(row)
        basis = "native" if report else "master" if dt in masters else basis
        coverage = f"演练 {report or dt} · docstatus={basis} · 授权范围 {min(len(rows), limit)} 行"
        if report:
            coverage += " · 合成库存快照" if dt == "Bin" else " · 合成单据明细，按单据合计列示"
        return {**self._snapshot(rows[:limit], dt), "mode": mode, "doctype": dt, "reportName": report,
                "docstatusBasis": basis, "coverage": coverage + ("（已截断）" if len(rows) > limit else ""),
                "complete": len(rows) <= limit}

    def search_documents(self, *, operator, role, **filters):
        kind = filters["docType"]
        allowed = PURCHASE if kind == "purchase_order" else SALES
        visible = self._visible_warehouses("search_documents", operator, role, filters, allowed)
        source = self._quotations if kind == "quotation" else self._orders
        include_cancelled = _parse_bool(filters.get("includeCancelled")) or str(filters.get("status") or "").strip().lower() == "cancelled"
        docs = []
        for doc in source.values():
            if doc.get("orderType", "quotation") != kind or doc.get("companyId") != self.default_company_id:
                continue
            if visible != {"一号仓", "二号仓"} and (not doc.get("lines") or any(
                    line.get("warehouse", line.get("warehouseId")) not in visible for line in doc["lines"])):
                continue
            partner = doc.get("partnerId") or doc.get("customerId")
            day = doc.get("transactionDate", "")
            if kind == "quotation":
                doc = _annotate_quotation_status(dict(doc))
            raw_status = str(doc.get("status") or "").strip()
            lower_raw = raw_status.lower()
            raw_erp = str(doc.get("erpStatus") or "").strip()
            if doc.get("docstatus") is not None:
                ds = int(doc["docstatus"])
            elif lower_raw == "cancelled" or raw_erp == "Cancelled" or _parse_bool(doc.get("isCancelled")):
                ds = 2
            elif lower_raw in ("submitted", "open", "ordered"):
                ds = 1
            else:
                ds = 0
            is_cancelled = ds == 2 or lower_raw == "cancelled" or raw_erp == "Cancelled" or _parse_bool(doc.get("isCancelled"))
            eff_ds = 2 if is_cancelled else ds
            norm_status = "cancelled" if eff_ds == 2 else ("submitted" if eff_ds == 1 else "draft")
            if not include_cancelled and is_cancelled:
                continue
            req_status = filters.get("status")
            if req_status not in (None, ""):
                req_str = str(req_status).strip()
                req_lower = req_str.lower()
                if req_lower in ("draft", "submitted", "cancelled"):
                    if norm_status != req_lower:
                        continue
                else:
                    if is_cancelled or (raw_status != req_str and raw_erp != req_str):
                        continue
            if (filters.get("partnerId") not in (None, "", partner)
                    or filters.get("dateFrom", "") > day or (filters.get("dateTo") or day) < day):
                continue
            entry = {
                "docId": doc["id"],
                "docType": kind,
                "partnerId": partner,
                "docstatus": eff_ds,
                "status": norm_status,
                "erpStatus": raw_erp,
                **{k: doc.get(k) for k in ("transactionDate", "currency", "grandTotal", "companyId")},
            }
            if kind == "quotation":
                entry["validTill"] = doc.get("validTill") or ""
                if "isCancelled" in doc:
                    entry["isCancelled"] = doc["isCancelled"]
                if "isExpired" in doc:
                    entry["isExpired"] = doc["isExpired"]
                if "isEffective" in doc:
                    entry["isEffective"] = doc["isEffective"]
                _annotate_quotation_status(entry)
            docs.append(entry)
        docs.sort(key=lambda d: d["docId"])
        page, size = filters.get("page", 1), min(filters.get("pageSize", 20), 100)
        offset = (page - 1) * size
        data = self._snapshot(docs, "单据")
        data.pop("rows")
        return {**data, "items": docs[offset:offset + size], "total": len(docs), "page": page, "pageSize": size,
                "hasMore": offset + size < len(docs), "complete": page == 1 and len(docs) <= size,
                "coverage": f"授权单据共 {len(docs)} 份，第 {page} 页，每页 {size} 份"}

    def lookup_draft_receipt(self, *, operator, role, doc_type, idempotency_key):
        slot = (operator if doc_type == "quotation" else f"{doc_type}:{operator}", idempotency_key)
        with self._draft_lock:
            saved = self._idempotency.get(slot)
            return {"id": saved[1]["id"]} if saved else None

    def agent_catalog(self, *, operator, role):
        """Expose only item identities and authorized partner references."""
        data = self._product_options(operator, role)
        data["suppliers"] = list(self._suppliers) if actor_roles(role).intersection(PURCHASE) else []
        return data

    def health(self) -> dict[str, Any]:
        return {
            "mode": self.mode_name,
            "connected": True,
            "note": "本地合成 L3 适配器运行中（与 ERPNext Business API v1 契约同构）",
        }

    def _resolve_uom(self, product: dict[str, Any], requested_uom: str | None) -> tuple[str, Decimal, str | None]:
        stock_uom = product["uom"]
        conv_map: dict[str, str] = product.get("uomConversions") or {stock_uom: "1"}
        if not requested_uom:
            return stock_uom, Decimal("1"), None
        norm = normalize_uom_label(requested_uom)
        if norm in conv_map:
            return norm, Decimal(str(conv_map[norm])), None
        return (
            norm,
            Decimal("1"),
            f"商品 {product['id']} 未配置单位「{requested_uom}」的换算率（库存基本单位为「{stock_uom}」），暂按 1:1 估算，请人工核对换算关系！",
        )

    def get_quotation_options(self, *, operator: str, role: str) -> dict[str, Any]:
        _require_role(operator, role, SALES)
        enforce_current_policy("resolve_price", fields=("priceList", "minimumSale"))
        return self._product_options(operator, role)

    def get_inventory_options(self, *, operator: str, role: str) -> dict[str, Any]:
        enforce_current_policy("get_stock")
        return {"products": self._product_options(operator, role)["products"]}

    def _product_options(self, operator, role):
        roles = _require_role(operator, role)
        result = {
            "companies": list(self._companies),
            "customers": [
                {
                    "id": c["id"],
                    "label": c["label"],
                    "aliases": c["aliases"],
                    "priceList": c["priceList"],
                    "tierLabel": c["tierLabel"],
                    "customerGroup": c["customerGroup"],
                }
                for c in self._customers
            ],
            "products": [
                {
                    "id": p["id"],
                    "label": p["label"],
                    "englishName": p["englishName"],
                    "specification": p["specification"],
                    "model": p["model"],
                    "uom": p["uom"],
                    "uomConversions": p.get("uomConversions", {p["uom"]: "1"}),
                    "minimumSale": p["minimumSale"],
                    "costPrice": p.get("costPrice", "0.00"),
                    "stockQty": p["stockQty"],
                    "abcClass": p.get("abcClass", "C"),
                    "isFrequentlyUsed": bool(p.get("isFrequentlyUsed", False)),
                    "minStockQty": str(p.get("minStockQty", "0")),
                    "avgDailySales": str(p.get("avgDailySales", "0")),
                    "leadTimeDays": int(p.get("leadTimeDays", 5)),
                    "preferredSupplier": p.get("preferredSupplier", "SUP-01"),
                    "keywords": p["keywords"],
                }
                for p in self._products
            ],
            "defaults": {
                "companyId": self._companies[0]["id"],
                "transactionDate": date.today().isoformat(),
                "validTill": (date.today() + timedelta(days=15)).isoformat(),
            },
        }

        if not roles.intersection(SALES):
            result["customers"] = []
        actor = get_current_actor_context() or {}
        blocked = set(actor.get("_blockedFields", []))
        permissions = actor.get("_permissions")
        if permissions and (permissions["scopes"]["warehouses"] is not None or not any(
            t["toolId"] == "get_stock" and t["permitted"] for t in permissions["tools"]
        )):
            blocked.update(("stockQty", "minStockQty", "avgDailySales"))
        for product in result["products"]:
            if not roles.intersection(PURCHASE):
                product.pop("costPrice", None)
                product.pop("preferredSupplier", None)
            if not roles.intersection(SALES):
                product.pop("minimumSale", None)
            for key in blocked:
                product.pop(key, None)
        return result

    def resolve_price_quote(
        self,
        *,
        operator: str,
        role: str,
        company_id: str,
        customer_id: str,
        product_id: str,
        quantity: str,
        posting_date: str,
        uom: str | None = None,
        proposed_rate: str | None = None,
    ) -> dict[str, Any]:
        _require_role(operator, role, SALES)
        enforce_current_policy("resolve_price", fields=("salesPrice", "priceList", "rate"), company=company_id)
        customer = next((c for c in self._customers if c["id"] == customer_id), None)
        if not customer:
            raise ErpAdapterError(422, "CUSTOMER_NOT_FOUND", f"未找到客户：{customer_id}")
        product = next((p for p in self._products if p["id"] == product_id), None)
        if not product:
            raise ErpAdapterError(422, "PRODUCT_NOT_FOUND", f"未找到商品：{product_id}")

        eff_uom, conv_factor, uom_warning = self._resolve_uom(product, uom)

        candidates: list[dict[str, Any]] = []
        party_rate = product.get("partyPrices", {}).get(customer_id)
        if party_rate is not None:
            unit_rate = (Decimal(str(party_rate)) * conv_factor).quantize(Decimal("0.01"))
            candidates.append(
                {
                    "source": "party_price",
                    "sourceLabel": f"客户专价（{customer['label']}）",
                    "stockUomRate": _fmt_dec(Decimal(str(party_rate))),
                    "rate": _fmt_dec(unit_rate),
                    "priceList": customer["priceList"],
                }
            )
        tier_rate = product.get("prices", {}).get(customer["priceList"])
        if tier_rate is not None:
            unit_rate = (Decimal(str(tier_rate)) * conv_factor).quantize(Decimal("0.01"))
            candidates.append(
                {
                    "source": "tier_price",
                    "sourceLabel": f"客户等级档位价（{customer['priceList']}）",
                    "stockUomRate": _fmt_dec(Decimal(str(tier_rate))),
                    "rate": _fmt_dec(unit_rate),
                    "priceList": customer["priceList"],
                }
            )
        retail_rate = product.get("prices", {}).get("零售价")
        if retail_rate is not None and customer["priceList"] != "零售价":
            unit_rate = (Decimal(str(retail_rate)) * conv_factor).quantize(Decimal("0.01"))
            candidates.append(
                {
                    "source": "item_default",
                    "sourceLabel": "默认零售价",
                    "stockUomRate": _fmt_dec(Decimal(str(retail_rate))),
                    "rate": _fmt_dec(unit_rate),
                    "priceList": "零售价",
                }
            )

        selected = candidates[0] if candidates else {
            "source": "none",
            "sourceLabel": "无匹配价格",
            "stockUomRate": "0.00",
            "rate": "0.00",
            "priceList": customer["priceList"],
        }

        check_rate = Decimal(str(proposed_rate)) if proposed_rate is not None else Decimal(str(selected["rate"]))
        stock_uom_rate = (check_rate / conv_factor).quantize(Decimal("0.0001")) if conv_factor > 0 else check_rate
        min_dec = Decimal(str(product["minimumSale"]))
        below_min = min_dec > 0 and stock_uom_rate < min_dec
        return {
            "productId": product["id"],
            "customerId": customer["id"],
            "priceList": customer["priceList"],
            "uom": eff_uom,
            "stockUom": product["uom"],
            "conversionFactor": _fmt_qty(conv_factor),
            "uomWarning": uom_warning,
            "selected": selected,
            "candidates": candidates,
            "minimumSaleCheck": {
                "belowMinimumSale": below_min,
                "minimumSaleRate": _fmt_dec(min_dec),
                "stockUomRate": _fmt_dec(stock_uom_rate),
                "warning": (
                    f"单价折算为库存单位（{_fmt_dec(stock_uom_rate)}/{product['uom']}）低于最低售价参考 {_fmt_dec(min_dec)}/{product['uom']}"
                    if below_min
                    else None
                ),
            },
        }

    def _build_lines(self, customer: dict[str, Any], raw_lines: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], Decimal]:
        lines: list[dict[str, Any]] = []
        grand_total = Decimal("0.00")
        for idx, item in enumerate(raw_lines):
            product = next((p for p in self._products if p["id"] == item.get("productId")), None)
            if not product:
                raise ErpAdapterError(422, "VALIDATION_ERROR", f"第 {idx + 1} 行商品不存在：{item.get('productId')}")
            try:
                qty_dec = Decimal(str(item["quantity"]))
                rate_dec = Decimal(str(item["rate"]))
            except (InvalidOperation, KeyError, TypeError):
                raise ErpAdapterError(422, "VALIDATION_ERROR", f"第 {idx + 1} 行数量或单价格式无效。") from None
            if qty_dec <= 0 or rate_dec < 0:
                raise ErpAdapterError(422, "VALIDATION_ERROR", f"第 {idx + 1} 行数量须大于 0 且单价不能为负。")

            eff_uom, conv_factor, uom_warning = self._resolve_uom(product, item.get("uom"))
            stock_qty_needed = qty_dec * conv_factor
            stock_available = Decimal(str(product["stockQty"]))
            stock_uom_rate = (rate_dec / conv_factor) if conv_factor > 0 else rate_dec
            min_dec = Decimal(str(product["minimumSale"]))
            cost_dec = Decimal(str(product.get("costPrice", "0")))

            amount_dec = (qty_dec * rate_dec).quantize(Decimal("0.01"))
            grand_total += amount_dec

            lines.append(
                {
                    "lineNo": idx + 1, "warehouseId": item.get("warehouseId"),
                    "productId": product["id"],
                    "productName": product["label"],
                    "englishName": product["englishName"],
                    "specification": product["specification"],
                    "model": product["model"],
                    "uom": eff_uom,
                    "stockUom": product["uom"],
                    "conversionFactor": _fmt_qty(conv_factor),
                    "stockQtyRequired": _fmt_qty(stock_qty_needed),
                    "uomWarning": uom_warning or "",
                    "quantity": _fmt_qty(qty_dec),
                    "rate": _fmt_dec(rate_dec),
                    "stockUomRate": _fmt_dec(stock_uom_rate),
                    "amount": _fmt_dec(amount_dec),
                    "priceSource": item.get("priceSource", "") or f"客户等级档位价（{customer['priceList']}）",
                    "minimumSaleRate": product["minimumSale"],
                    "costPrice": _fmt_dec(cost_dec),
                    "belowMinimumSale": min_dec > 0 and stock_uom_rate < min_dec,
                    "stockQty": product["stockQty"],
                    "stockShortage": stock_qty_needed > stock_available,
                    "rawText": item.get("rawText", ""),
                    "matchConfidence": item.get("matchConfidence", 1.0),
                    "matchSource": item.get("matchSource", "manual"),
                    "matchReason": item.get("matchReason", ""),
                    "matchCandidates": item.get("matchCandidates", []),
                    "needsReview": bool(item.get("needsReview", False)),
                    "remark": item.get("remark", ""),
                }
            )
        return lines, grand_total

    @_draft_write
    def create_quotation_draft(
        self,
        *,
        operator: str,
        role: str,
        idempotency_key: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        _require_role(operator, role)
        enforce_current_policy("create_draft", fields=("grandTotal", "rate"), company=payload.get("companyId"))
        canonical_role = normalize_role(role)
        if not actor_roles(role).intersection(ALLOWED_QUOTATION_CREATOR_ROLES):
            raise ErpAdapterError(403, "FORBIDDEN", f"角色 {canonical_role} 无权创建报价单草稿。")
        if not idempotency_key:
            raise ErpAdapterError(400, "INVALID_IDEMPOTENCY_KEY", "缺少幂等标识 Idempotency-Key。")

        digest = _canonical_digest(payload)
        idem_slot = (operator, idempotency_key)
        if idem_slot in self._idempotency:
            prev_digest, prev_doc = self._idempotency[idem_slot]
            if prev_digest != digest:
                raise ErpAdapterError(409, "IDEMPOTENCY_CONFLICT", "相同幂等键被用于不同的报价单内容。")
            return dict(prev_doc)

        customer = next((c for c in self._customers if c["id"] == payload.get("customerId")), None)
        if not customer:
            raise ErpAdapterError(422, "VALIDATION_ERROR", "请选择有效客户。")

        raw_lines = payload.get("lines") or []
        if not raw_lines:
            raise ErpAdapterError(422, "VALIDATION_ERROR", "至少需要一行报价商品。")

        lines, grand_total = self._build_lines(customer, raw_lines)

        self._seq += 1
        tx_date = payload.get("transactionDate") or date.today().isoformat()
        valid_till = payload.get("validTill") or (date.today() + timedelta(days=15)).isoformat()
        qid = f"SAL-QTN-{tx_date.replace('-', '')}-{self._seq:04d}"
        doc = {
            "id": qid,
            "revision": 1, "version": 1, "docstatus": 0,
            "companyId": payload.get("companyId") or self._companies[0]["id"],
            "customerId": customer["id"],
            "customerName": customer["label"],
            "tierLabel": customer["tierLabel"],
            "priceList": customer["priceList"],
            "transactionDate": tx_date,
            "validTill": valid_till,
            "currency": payload.get("currency") or customer["currency"],
            "remarks": payload.get("remarks") or "",
            "grandTotal": _fmt_dec(grand_total),
            "status": "draft",
            "createdBy": operator,
            "submittedBy": "",
            "confirmedBy": "",
            "confirmNote": "",
            "rejectReason": "",
            "lines": lines,
        }
        self._quotations[qid] = doc
        self._idempotency[idem_slot] = (digest, deepcopy(doc))
        return dict(doc)

    @_draft_write
    def update_quotation_draft(
        self,
        *,
        operator: str,
        role: str,
        quotation_id: str,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        _require_role(operator, role)
        enforce_current_policy("update_draft", fields=("grandTotal", "rate"), company=payload.get("companyId"))
        canonical_role = normalize_role(role)
        if not actor_roles(role).intersection(ALLOWED_QUOTATION_CREATOR_ROLES):
            raise ErpAdapterError(403, "FORBIDDEN", f"角色 {canonical_role} 无权编辑报价草稿。")
        doc = self._quotations.get(quotation_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到报价单：{quotation_id}")
        slot = ("update:quotation:" + operator + ":" + quotation_id, idempotency_key)
        digest = _canonical_digest(payload)
        if idempotency_key and slot in self._idempotency:
            previous, saved = self._idempotency[slot]
            if digest != previous:
                raise ErpAdapterError(409, "IDEMPOTENCY_CONFLICT", "相同标识不得用于不同内容。")
            return saved
        if doc["status"] != "draft" or doc.get("docstatus", 0) != 0:
            raise ErpAdapterError(409, "DRAFT_NOT_EDITABLE" if idempotency_key else "DRAFT_LOCKED", "报价单已提交审批或已确认，禁止直接修改；如需修改请先由经理退回草稿。")

        expected_rev = payload.get("revision", payload.get("version"))
        if (idempotency_key or expected_rev is not None) and str(expected_rev) != str(doc.get("revision", 1)):
            raise ErpAdapterError(409, "STALE_REVISION", "报价草稿已被更新，请刷新最新版本后重试。")

        customer_id = payload.get("customerId") or doc["customerId"]
        customer = next((c for c in self._customers if c["id"] == customer_id), None)
        if not customer:
            raise ErpAdapterError(422, "VALIDATION_ERROR", f"客户不存在：{customer_id}")

        raw_lines = payload.get("lines")
        if not isinstance(raw_lines, list) or not raw_lines:
            raise ErpAdapterError(422, "VALIDATION_ERROR", "至少需要一行报价商品。")

        lines, grand_total = self._build_lines(customer, raw_lines)
        doc["customerId"] = customer["id"]
        doc["customerName"] = customer["label"]
        doc["tierLabel"] = customer["tierLabel"]
        doc["priceList"] = customer["priceList"]
        doc["transactionDate"] = payload.get("transactionDate") or doc["transactionDate"]
        doc["validTill"] = payload.get("validTill") if payload.get("validTill") is not None else doc["validTill"]
        doc["remarks"] = payload.get("remarks") if payload.get("remarks") is not None else doc.get("remarks", "")
        doc["lines"] = lines
        doc["grandTotal"] = _fmt_dec(grand_total)
        doc["revision"] = int(doc.get("revision", 1)) + 1
        doc["version"] = doc["revision"]
        if idempotency_key:
            self._idempotency[slot] = (digest, deepcopy(doc))
        return dict(doc)

    def get_quotation(self, *, operator: str, role: str, quotation_id: str) -> dict[str, Any]:
        _require_role(operator, role, SALES)
        enforce_current_policy("read_document")
        doc = self._quotations.get(quotation_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到报价单：{quotation_id}")
        _require_draft_scope(doc)
        return _annotate_quotation_status(deepcopy(doc))

    def submit_quotation_for_manager(
        self,
        *,
        operator: str,
        role: str,
        quotation_id: str,
        submit_note: str = "",
    ) -> dict[str, Any]:
        _require_role(operator, role)
        canonical_role = normalize_role(role)
        if not actor_roles(role).intersection(ALLOWED_QUOTATION_CREATOR_ROLES):
            raise ErpAdapterError(403, "FORBIDDEN", f"角色 {canonical_role} 无权提交报价单。")
        doc = self._quotations.get(quotation_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到报价单：{quotation_id}")
        _check_quotation_usable(doc)
        if doc["status"] != "draft":
            raise ErpAdapterError(409, "INVALID_TRANSITION", f"当前状态为 {doc['status']}，仅草稿可提交经理审批。")

        doc["status"] = "pending_manager"
        doc["submittedBy"] = operator
        doc["rejectReason"] = ""
        if submit_note:
            doc["remarks"] = (f"{doc.get('remarks', '')}\n经办提交说明：{submit_note}").strip()
        return dict(doc)

    def reject_quotation_to_draft(
        self,
        *,
        operator: str,
        role: str,
        quotation_id: str,
        reason: str = "",
    ) -> dict[str, Any]:
        _require_role(operator, role)
        canonical_role = normalize_role(role)
        if not actor_roles(role).intersection(ALLOWED_QUOTATION_APPROVER_ROLES):
            raise ErpAdapterError(403, "FORBIDDEN", f"角色 {canonical_role} 无权退回审批单。")
        doc = self._quotations.get(quotation_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到报价单：{quotation_id}")
        if doc["status"] != "pending_manager":
            raise ErpAdapterError(409, "INVALID_TRANSITION", "仅「待经理复核」状态的报价单可退回草稿。")
        if operator == doc.get("submittedBy") or operator == doc.get("createdBy"):
            raise ErpAdapterError(403, "SELF_APPROVAL_BLOCKED", "制单/提交人不可替代经理执行退回或审批动作。")

        doc["status"] = "draft"
        doc["rejectReason"] = reason.strip() or "经理退回，请核对后重新提交。"
        return dict(doc)

    def confirm_quotation(
        self,
        *,
        operator: str,
        role: str,
        quotation_id: str,
        require_manager_approval: bool = True,
        confirm_note: str = "",
    ) -> dict[str, Any]:
        _require_role(operator, role)
        doc = self._quotations.get(quotation_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到报价单：{quotation_id}")
        _check_quotation_usable(doc)
        if doc["status"] == "confirmed":
            raise ErpAdapterError(409, "ALREADY_CONFIRMED", "该报价单已确认，无法重复提交。")

        canonical_role = normalize_role(role)
        if require_manager_approval:
            if not actor_roles(role).intersection(ALLOWED_QUOTATION_APPROVER_ROLES):
                raise ErpAdapterError(403, "FORBIDDEN", f"角色 {canonical_role} 无权审批确认报价单，请由销售经理或负责人确认。")
            if operator == doc["createdBy"] or (doc.get("submittedBy") and operator == doc["submittedBy"]):
                raise ErpAdapterError(403, "SELF_APPROVAL_BLOCKED", "创建人/提交人不得审批确认自己的报价单（审批守卫拦截）。")
        else:
            if not actor_roles(role).intersection((ALLOWED_QUOTATION_CREATOR_ROLES | ALLOWED_QUOTATION_APPROVER_ROLES)):
                raise ErpAdapterError(403, "FORBIDDEN", f"角色 {canonical_role} 无权确认报价单。")

        doc["status"] = "confirmed"
        doc["docstatus"] = 1
        doc.setdefault("erpStatus", "Open")
        doc["confirmedBy"] = operator
        doc["confirmNote"] = confirm_note
        return dict(doc)

    def create_quick_product(
        self,
        *,
        operator: str,
        role: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        _require_role(operator, role)
        canonical_role = normalize_role(role)
        if not actor_roles(role).intersection(ALLOWED_QUOTATION_CREATOR_ROLES):
            raise ErpAdapterError(403, "FORBIDDEN", f"角色 {canonical_role} 无权快捷新建商品。")

        code = (payload.get("id") or "").strip().upper()
        label = (payload.get("label") or "").strip()
        if not code or not label:
            raise ErpAdapterError(422, "VALIDATION_ERROR", "商品编号与中文品名均为必填。")
        if any(p["id"] == code for p in self._products):
            raise ErpAdapterError(409, "PRODUCT_EXISTS", f"商品编号 {code} 已存在。")

        base_uom = normalize_uom_label(payload.get("uom") or "件") or "件"
        try:
            retail = Decimal(str(payload.get("retailPrice") or payload.get("tier2Price") or "10.00"))
            tier2 = Decimal(str(payload.get("tier2Price") or retail))
            min_sale = Decimal(str(payload.get("minimumSale") or (tier2 * Decimal("0.80"))))
            cost = Decimal(str(payload.get("costPrice") or (min_sale * Decimal("0.80"))))
            stock = Decimal(str(payload.get("stockQty") or "100"))
        except InvalidOperation:
            raise ErpAdapterError(422, "VALIDATION_ERROR", "价格或库存数值格式无效。") from None

        uom_conv = {base_uom: "1"}
        if payload.get("boxFactor"):
            try:
                bf = Decimal(str(payload["boxFactor"]))
                if bf > 1:
                    uom_conv["盒"] = _fmt_qty(bf)
            except InvalidOperation:
                pass

        product = {
            "id": code,
            "label": label,
            "englishName": (payload.get("englishName") or "").strip(),
            "specification": (payload.get("specification") or "").strip(),
            "model": (payload.get("model") or "").strip(),
            "uom": base_uom,
            "uomConversions": uom_conv,
            "minimumSale": _fmt_dec(min_sale),
            "costPrice": _fmt_dec(cost),
            "stockQty": _fmt_qty(stock),
            "abcClass": str(payload.get("abcClass") or "C").strip().upper() or "C",
            "isFrequentlyUsed": bool(payload.get("isFrequentlyUsed", False)),
            "minStockQty": str(payload.get("minStockQty") or "0"),
            "avgDailySales": str(payload.get("avgDailySales") or "0"),
            "leadTimeDays": int(payload.get("leadTimeDays") or 5),
            "preferredSupplier": str(payload.get("preferredSupplier") or "SUP-01").strip() or "SUP-01",
            "keywords": [
                k
                for k in [
                    code,
                    label,
                    (payload.get("englishName") or "").strip(),
                    (payload.get("specification") or "").strip(),
                    (payload.get("model") or "").strip(),
                ]
                if k
            ],
            "prices": {
                "零售价": _fmt_dec(retail),
                "预设售价1档": _fmt_dec((tier2 * Decimal("0.92")).quantize(Decimal("0.01"))),
                "预设售价2档": _fmt_dec(tier2),
                "预设售价3档": _fmt_dec((tier2 * Decimal("1.08")).quantize(Decimal("0.01"))),
                "预设售价4档": _fmt_dec((tier2 * Decimal("1.15")).quantize(Decimal("0.01"))),
                "预设售价5档": _fmt_dec(retail),
            },
            "partyPrices": {},
        }
        self._products.append(product)
        return dict(product)

    # --- Batch 3: Sales Orders & Purchase Orders ---

    def _order_roles(self, order_type: str) -> tuple[set[str], set[str]]:
        if order_type == "purchase_order":
            return ALLOWED_PO_CREATOR_ROLES, ALLOWED_PO_APPROVER_ROLES
        return ALLOWED_QUOTATION_CREATOR_ROLES, ALLOWED_QUOTATION_APPROVER_ROLES

    def get_order_options(self, *, operator: str, role: str, order_type: str) -> dict[str, Any]:
        _require_role(operator, role)
        if order_type not in ("sales_order", "purchase_order"):
            raise ErpAdapterError(400, "INVALID_ORDER_TYPE", "order_type 必须为 sales_order 或 purchase_order。")
        base = self._product_options(operator, role)
        actor = get_current_actor_context() or {}
        visible = ((actor.get("_permissions") or actor).get("scopes") or {}).get("warehouses")
        suppliers = list(self._suppliers) if actor_roles(role).intersection(PURCHASE) else []
        partners = base["customers"] if order_type == "sales_order" else suppliers
        return {
            "orderType": order_type,
            "companies": base["companies"],
            "partners": partners,
            "warehouses": [{"id": w, "label": w, "companyId": self.default_company_id}
                           for w in ("一号仓", "二号仓") if visible is None or w in visible],
            "customers": base["customers"],
            "suppliers": suppliers,
            "products": base["products"],
            "defaults": {
                "companyId": base["defaults"]["companyId"],
                "transactionDate": date.today().isoformat(),
                "deliveryDate": (date.today() + timedelta(days=7)).isoformat(),
            },
        }

    def _build_order_lines(
        self,
        order_type: str,
        partner: dict[str, Any],
        raw_lines: list[dict[str, Any]],
        existing_shipped: dict[str, Decimal] | None = None,
    ) -> tuple[list[dict[str, Any]], Decimal]:
        lines: list[dict[str, Any]] = []
        grand_total = Decimal("0.00")
        shipped_map = existing_shipped or {}
        for idx, item in enumerate(raw_lines):
            product = next((p for p in self._products if p["id"] == item.get("productId")), None)
            if not product:
                raise ErpAdapterError(422, "VALIDATION_ERROR", f"第 {idx + 1} 行商品不存在：{item.get('productId')}")
            try:
                qty_dec = Decimal(str(item["quantity"]))
            except (InvalidOperation, KeyError, TypeError):
                raise ErpAdapterError(422, "VALIDATION_ERROR", f"第 {idx + 1} 行数量格式无效。") from None
            if qty_dec <= 0:
                raise ErpAdapterError(422, "VALIDATION_ERROR", f"第 {idx + 1} 行数量须大于 0。")

            eff_uom, conv_factor, uom_warning = self._resolve_uom(product, item.get("uom"))
            if item.get("rate") is not None and str(item.get("rate")).strip() != "":
                try:
                    rate_dec = Decimal(str(item["rate"]))
                except InvalidOperation:
                    raise ErpAdapterError(422, "VALIDATION_ERROR", f"第 {idx + 1} 行单价格式无效。") from None
                price_source = item.get("priceSource") or ("客户来单原价" if order_type == "sales_order" else "采购协议/手工单价")
            else:
                if order_type == "sales_order":
                    pq = self.resolve_price_quote(
                        operator="system",
                        role="System Manager",
                        company_id=self._companies[0]["id"],
                        customer_id=partner["id"],
                        product_id=product["id"],
                        quantity=str(item["quantity"]),
                        posting_date=date.today().isoformat(),
                        uom=eff_uom,
                    )
                    rate_dec = Decimal(str(pq["selected"]["rate"]))
                    price_source = pq["selected"]["sourceLabel"]
                else:
                    cost_base = Decimal(str(product.get("costPrice") or "1.00"))
                    rate_dec = (cost_base * conv_factor).quantize(Decimal("0.01"))
                    price_source = "参考采购成本价"

            if rate_dec < 0:
                raise ErpAdapterError(422, "VALIDATION_ERROR", f"第 {idx + 1} 行单价不能为负。")

            stock_qty_needed = qty_dec * conv_factor
            stock_available = Decimal(str(product["stockQty"]))
            stock_uom_rate = (rate_dec / conv_factor) if conv_factor > 0 else rate_dec
            min_dec = Decimal(str(product["minimumSale"]))
            cost_dec = Decimal(str(product.get("costPrice", "0")))
            amount_dec = (qty_dec * rate_dec).quantize(Decimal("0.01"))
            grand_total += amount_dec

            en_name = (product.get("englishName") or "").strip()
            bilingual = f"{product['label']} / {en_name}" if en_name else product["label"]
            shipped_val = Decimal(str(item.get("shippedQty") or shipped_map.get(product["id"], Decimal("0"))))
            above_cost = order_type == "purchase_order" and cost_dec > 0 and stock_uom_rate > (cost_dec * Decimal("1.10"))

            lines.append(
                {
                    "lineNo": idx + 1, "warehouseId": item.get("warehouseId"),
                    "productId": product["id"],
                    "productName": product["label"],
                    "englishName": en_name,
                    "bilingualName": bilingual,
                    "specification": product["specification"],
                    "model": product["model"],
                    "uom": eff_uom,
                    "stockUom": product["uom"],
                    "conversionFactor": _fmt_qty(conv_factor),
                    "stockQtyRequired": _fmt_qty(stock_qty_needed),
                    "uomWarning": uom_warning or "",
                    "quantity": _fmt_qty(qty_dec),
                    "shippedQty": _fmt_qty(shipped_val), "deliveredQty": _fmt_qty(shipped_val),
                    "remainingQty": _fmt_qty(max(Decimal("0"), qty_dec - shipped_val)),
                    "rate": _fmt_dec(rate_dec),
                    "stockUomRate": _fmt_dec(stock_uom_rate),
                    "amount": _fmt_dec(amount_dec),
                    "priceSource": price_source,
                    "minimumSaleRate": product["minimumSale"],
                    "costPrice": _fmt_dec(cost_dec),
                    "belowMinimumSale": order_type == "sales_order" and min_dec > 0 and stock_uom_rate < min_dec,
                    "aboveCostWarning": above_cost,
                    "stockQty": product["stockQty"],
                    "stockShortage": order_type == "sales_order" and stock_qty_needed > stock_available,
                    "rawText": item.get("rawText", ""),
                    "englishRequirement": item.get("englishRequirement", ""),
                    "matchConfidence": item.get("matchConfidence", 1.0),
                    "matchSource": item.get("matchSource", "manual"),
                    "matchReason": item.get("matchReason", ""),
                    "matchCandidates": item.get("matchCandidates", []),
                    "needsReview": bool(item.get("needsReview", False)),
                    "remark": item.get("remark", ""),
                }
            )
        return lines, grand_total

    @_draft_write
    def create_order_draft(
        self,
        *,
        operator: str,
        role: str,
        order_type: str,
        idempotency_key: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        _require_role(operator, role)
        enforce_current_policy("create_draft", fields=("grandTotal", "rate"), company=payload.get("companyId"))
        if order_type not in ("sales_order", "purchase_order"):
            raise ErpAdapterError(400, "INVALID_ORDER_TYPE", "order_type 必须为 sales_order 或 purchase_order。")
        creator_roles, _ = self._order_roles(order_type)
        canonical_role = normalize_role(role)
        if not actor_roles(role).intersection(creator_roles):
            raise ErpAdapterError(403, "FORBIDDEN", f"角色 {canonical_role} 无权创建此类订单草稿。")
        if not idempotency_key:
            raise ErpAdapterError(400, "INVALID_IDEMPOTENCY_KEY", "缺少幂等标识 Idempotency-Key。")

        digest = _canonical_digest({"orderType": order_type, **payload})
        idem_slot = (f"{order_type}:{operator}", idempotency_key)
        if idem_slot in self._idempotency:
            prev_digest, prev_doc = self._idempotency[idem_slot]
            if prev_digest != digest:
                raise ErpAdapterError(409, "IDEMPOTENCY_CONFLICT", "相同幂等键被用于不同的订单内容。")
            return dict(prev_doc)

        partner_list = self._customers if order_type == "sales_order" else self._suppliers
        partner = next((p for p in partner_list if p["id"] == payload.get("partnerId")), None)
        if not partner:
            raise ErpAdapterError(422, "VALIDATION_ERROR", "请选择有效的客户或供应商。")
        raw_lines = payload.get("lines") or []
        if not raw_lines:
            raise ErpAdapterError(422, "VALIDATION_ERROR", "至少需要一行商品明细。")

        lines, grand_total = self._build_order_lines(order_type, partner, [{**r, "shippedQty": "0"} for r in raw_lines])
        self._order_seq += 1
        tx_date = payload.get("transactionDate") or date.today().isoformat()
        delivery_date = payload.get("deliveryDate") or (date.today() + timedelta(days=7)).isoformat()
        prefix = "SAL-ORD" if order_type == "sales_order" else "PUR-ORD"
        oid = f"{prefix}-{tx_date.replace('-', '')}-{self._order_seq:04d}"

        doc = {
            "id": oid,
            "orderType": order_type,
            "revision": 1, "version": 1, "docstatus": 0,
            "companyId": payload.get("companyId") or self._companies[0]["id"],
            "partnerId": partner["id"],
            "partnerName": partner["label"],
            "priceList": partner.get("priceList", "参考采购价"),
            "externalPoNo": payload.get("externalPoNo") or "",
            "transactionDate": tx_date,
            "deliveryDate": delivery_date,
            "currency": payload.get("currency") or partner.get("currency", "CNY"),
            "urgency": payload.get("urgency") or "normal",
            "remarks": payload.get("remarks") or "",
            "grandTotal": _fmt_dec(grand_total),
            "status": "draft",
            "createdBy": operator,
            "submittedBy": "",
            "confirmedBy": "",
            "confirmNote": "",
            "rejectReason": "",
            "lines": lines,
        }
        self._orders[oid] = doc
        self._idempotency[idem_slot] = (digest, deepcopy(doc))
        return dict(doc)

    @_draft_write
    def update_order_draft(
        self,
        *,
        operator: str,
        role: str,
        order_id: str,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        _require_role(operator, role)
        enforce_current_policy("update_draft", fields=("grandTotal", "rate"), company=payload.get("companyId"))
        doc = self._orders.get(order_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到订单：{order_id}")
        creator_roles, _ = self._order_roles(doc["orderType"])
        canonical_role = normalize_role(role)
        if not actor_roles(role).intersection(creator_roles):
            raise ErpAdapterError(403, "FORBIDDEN", f"角色 {canonical_role} 无权编辑该订单。")
        slot = ("update:order:" + operator + ":" + order_id, idempotency_key)
        digest = _canonical_digest(payload)
        if idempotency_key and slot in self._idempotency:
            previous, saved = self._idempotency[slot]
            if digest != previous:
                raise ErpAdapterError(409, "IDEMPOTENCY_CONFLICT", "相同标识不得用于不同内容。")
            return saved
        if doc["status"] != "draft" or doc.get("docstatus", 0) != 0:
            raise ErpAdapterError(409, "DRAFT_NOT_EDITABLE" if idempotency_key else "DRAFT_LOCKED", "订单已提交审批或已确认，禁止直接编辑；如需修改请先退回或使用客户改单 Diff。")

        expected_rev = payload.get("revision", payload.get("version"))
        if (idempotency_key or expected_rev is not None) and str(expected_rev) != str(doc.get("revision", 1)):
            raise ErpAdapterError(409, "STALE_REVISION", "订单草稿已被更新，请刷新最新版本后重试。")

        partner_list = self._customers if doc["orderType"] == "sales_order" else self._suppliers
        partner_id = payload.get("partnerId") or doc["partnerId"]
        partner = next((p for p in partner_list if p["id"] == partner_id), None)
        if not partner:
            raise ErpAdapterError(422, "VALIDATION_ERROR", f"往来单位不存在：{partner_id}")

        raw_lines = payload.get("lines")
        for i, old in enumerate(doc["lines"]):
            shipped = max(Decimal(str(old.get(k) or 0)) for k in ("shippedQty", "deliveredQty"))
            if not shipped:
                continue
            new = raw_lines[i] if raw_lines and i < len(raw_lines) else {}
            if (new.get("productId") != old["productId"] or new.get("uom", old["uom"]) != old["uom"]
                    or Decimal(str(new.get("quantity", 0))) < shipped):
                raise ErpAdapterError(422, "AMENDMENT_SHIPPED_LOCKED", "已发货明细不可移除或减少到已发量以下。")
        if not isinstance(raw_lines, list) or not raw_lines:
            raise ErpAdapterError(422, "VALIDATION_ERROR", "至少需要一行商品明细。")

        safe_lines = [{**row, "shippedQty": max(Decimal(str(doc["lines"][i].get(k) or 0))
                       for k in ("shippedQty", "deliveredQty")) if i < len(doc["lines"]) else 0}
                      for i, row in enumerate(raw_lines)]
        lines, grand_total = self._build_order_lines(doc["orderType"], partner, safe_lines)
        doc["partnerId"] = partner["id"]
        doc["partnerName"] = partner["label"]
        doc["priceList"] = partner.get("priceList", doc.get("priceList", ""))
        if payload.get("externalPoNo") is not None:
            doc["externalPoNo"] = payload["externalPoNo"]
        if payload.get("transactionDate"):
            doc["transactionDate"] = payload["transactionDate"]
        if payload.get("deliveryDate") is not None:
            doc["deliveryDate"] = payload["deliveryDate"]
        if payload.get("urgency"):
            doc["urgency"] = payload["urgency"]
        if payload.get("remarks") is not None:
            doc["remarks"] = payload["remarks"]
        doc["lines"] = lines
        doc["grandTotal"] = _fmt_dec(grand_total)
        doc["revision"] = int(doc.get("revision", 1)) + 1
        doc["version"] = doc["revision"]
        if idempotency_key:
            self._idempotency[slot] = (digest, deepcopy(doc))
        return dict(doc)

    def get_order(self, *, operator: str, role: str, order_id: str) -> dict[str, Any]:
        _require_role(operator, role)
        doc = self._orders.get(order_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到订单：{order_id}")
        _require_role(operator, role, DOC_ROLES[doc["orderType"]])
        enforce_current_policy("read_document")
        _require_draft_scope(doc)
        return deepcopy(doc)

    def submit_order_for_manager(
        self,
        *,
        operator: str,
        role: str,
        order_id: str,
        submit_note: str = "",
    ) -> dict[str, Any]:
        _require_role(operator, role)
        doc = self._orders.get(order_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到订单：{order_id}")
        creator_roles, _ = self._order_roles(doc["orderType"])
        if not actor_roles(role).intersection(creator_roles):
            raise ErpAdapterError(403, "FORBIDDEN", "当前身份无权提交该订单。")
        if doc["status"] != "draft":
            raise ErpAdapterError(409, "INVALID_TRANSITION", f"当前状态为 {doc['status']}，仅草稿可提交经理审核。")
        doc["status"] = "pending_manager"
        doc["submittedBy"] = operator
        doc["rejectReason"] = ""
        if submit_note:
            doc["remarks"] = (f"{doc.get('remarks', '')}\n经办提交说明：{submit_note}").strip()
        return dict(doc)

    def reject_order_to_draft(
        self,
        *,
        operator: str,
        role: str,
        order_id: str,
        reason: str = "",
    ) -> dict[str, Any]:
        _require_role(operator, role)
        doc = self._orders.get(order_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到订单：{order_id}")
        _, approver_roles = self._order_roles(doc["orderType"])
        if not actor_roles(role).intersection(approver_roles):
            raise ErpAdapterError(403, "FORBIDDEN", "当前身份无权退回订单。")
        if doc["status"] != "pending_manager":
            raise ErpAdapterError(409, "INVALID_TRANSITION", "仅「待经理复核」状态的订单可退回草稿。")
        if operator == doc.get("submittedBy") or operator == doc.get("createdBy"):
            raise ErpAdapterError(403, "SELF_APPROVAL_BLOCKED", "制单/提交人不可替代经理退回或审批自己的订单。")
        doc["status"] = "draft"
        doc["rejectReason"] = reason.strip() or "经理退回修改。"
        return dict(doc)

    def confirm_order(
        self,
        *,
        operator: str,
        role: str,
        order_id: str,
        require_manager_approval: bool = True,
        confirm_note: str = "",
    ) -> dict[str, Any]:
        _require_role(operator, role)
        doc = self._orders.get(order_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到订单：{order_id}")
        if doc["status"] == "confirmed":
            raise ErpAdapterError(409, "ALREADY_CONFIRMED", "该订单已确认，不可重复确认。")

        creator_roles, approver_roles = self._order_roles(doc["orderType"])
        canonical_role = normalize_role(role)
        if require_manager_approval:
            if not actor_roles(role).intersection(approver_roles):
                raise ErpAdapterError(403, "FORBIDDEN", f"角色 {canonical_role} 无权审批确认该订单。")
            if operator == doc["createdBy"] or (doc.get("submittedBy") and operator == doc["submittedBy"]):
                raise ErpAdapterError(403, "SELF_APPROVAL_BLOCKED", "创建人/提交人不得审批确认自己的订单。")
        else:
            if not actor_roles(role).intersection((creator_roles | approver_roles)):
                raise ErpAdapterError(403, "FORBIDDEN", f"角色 {canonical_role} 无权确认该订单。")

        doc["status"] = "confirmed"
        doc["confirmedBy"] = operator
        doc["confirmNote"] = confirm_note
        return dict(doc)

    def set_order_line_shipped_qty(
        self,
        *,
        operator: str,
        role: str,
        order_id: str,
        shipped_by_product: dict[str, str],
    ) -> dict[str, Any]:
        _require_role(operator, role, DOC_ROLES["sales_order"])
        doc = self._orders.get(order_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到订单：{order_id}")
        for ln in doc["lines"]:
            pid = ln["productId"]
            if pid in shipped_by_product:
                shipped = Decimal(str(shipped_by_product[pid]))
                qty = Decimal(str(ln["quantity"]))
                if shipped < 0 or shipped > qty:
                    raise ErpAdapterError(422, "INVALID_SHIPPED_QTY", f"商品 {pid} 已发数量不能小于 0 或大于下单数量 {qty}。")
                ln["shippedQty"] = _fmt_qty(shipped)
                ln["remainingQty"] = _fmt_qty(qty - shipped)
        return dict(doc)

    def adjust_product_stock(self, product_id: str, delta_stock_qty: Decimal) -> str:
        """Adjust in-memory synthetic stock balance (negative on shipment, positive on restock receipt)."""
        prod = next((p for p in self._products if p["id"] == product_id), None)
        if not prod:
            raise ErpAdapterError(404, "PRODUCT_NOT_FOUND", f"未找到商品：{product_id}")
        cur = Decimal(str(prod.get("stockQty") or "0"))
        nxt = max(Decimal("0"), cur + delta_stock_qty)
        prod["stockQty"] = _fmt_qty(nxt)
        return prod["stockQty"]

    def apply_order_amendment(
        self,
        *,
        operator: str,
        role: str,
        order_id: str,
        new_lines: list[dict[str, Any]],
        reason: str = "",
    ) -> dict[str, Any]:
        _require_role(operator, role)
        doc = self._orders.get(order_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到订单：{order_id}")
        creator_roles, approver_roles = self._order_roles(doc["orderType"])
        if not actor_roles(role).intersection((creator_roles | approver_roles)):
            raise ErpAdapterError(403, "FORBIDDEN", "当前身份无权执行客户改单。")

        old_by_pid = {ln["productId"]: ln for ln in doc["lines"]}
        new_by_pid = {ln["productId"]: ln for ln in new_lines}
        violations: list[str] = []

        for pid, old_ln in old_by_pid.items():
            shipped = Decimal(str(old_ln.get("shippedQty") or "0"))
            if pid not in new_by_pid:
                if shipped > 0:
                    violations.append(f"商品 {pid} 已发货 {old_ln['shippedQty']}{old_ln['uom']}，禁止在改单中删除！")
            else:
                new_qty = Decimal(str(new_by_pid[pid]["quantity"]))
                if new_qty < shipped:
                    violations.append(
                        f"商品 {pid} 新数量（{new_qty}）小于已发货数量（{shipped}），已触发已发量锁定拦截！"
                    )

        if violations:
            raise ErpAdapterError(422, "AMENDMENT_SHIPPED_LOCKED", "；".join(violations))

        partner_list = self._customers if doc["orderType"] == "sales_order" else self._suppliers
        partner = next((p for p in partner_list if p["id"] == doc["partnerId"]), None)
        assert partner is not None
        shipped_map = {pid: Decimal(str(ln.get("shippedQty") or "0")) for pid, ln in old_by_pid.items()}
        rebuilt, grand_total = self._build_order_lines(doc["orderType"], partner, new_lines, existing_shipped=shipped_map)
        doc["lines"] = rebuilt
        doc["grandTotal"] = _fmt_dec(grand_total)
        doc["revision"] = int(doc.get("revision", 1)) + 1
        if reason:
            doc["remarks"] = (f"{doc.get('remarks', '')}\n[改单留痕 v{doc['revision']}] {reason}").strip()
        return dict(doc)
