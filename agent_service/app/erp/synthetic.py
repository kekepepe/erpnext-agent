"""Synthetic L3 ERP adapter for offline/disposable local execution with the exact L3 contract."""

from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from .port import ErpAdapter, ErpAdapterError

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
ALLOWED_PO_CREATOR_ROLES = {"R1采购经办", "R1采购经理", "R1销售经办", "System Manager"}
ALLOWED_PO_APPROVER_ROLES = {"R1采购经理", "R1销售经理", "R1业务负责人", "System Manager"}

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


class SyntheticErpAdapter(ErpAdapter):
    """In-memory synthetic ERP adapter mirroring ERPNext v16 + hardware_erp pricing, UOM & approval guards."""

    mode_name = "synthetic"

    def __init__(self, extra_products: list[dict[str, Any]] | None = None) -> None:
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
        if not operator or operator == "Guest":
            raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录。")
        return {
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
        if not operator or operator == "Guest":
            raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录。")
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
                    "lineNo": idx + 1,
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

    def create_quotation_draft(
        self,
        *,
        operator: str,
        role: str,
        idempotency_key: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        if not operator or operator == "Guest":
            raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录。")
        canonical_role = normalize_role(role)
        if canonical_role not in ALLOWED_QUOTATION_CREATOR_ROLES:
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
            "revision": 1,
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
        self._idempotency[idem_slot] = (digest, doc)
        return dict(doc)

    def update_quotation_draft(
        self,
        *,
        operator: str,
        role: str,
        quotation_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        if not operator or operator == "Guest":
            raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录。")
        canonical_role = normalize_role(role)
        if canonical_role not in ALLOWED_QUOTATION_CREATOR_ROLES:
            raise ErpAdapterError(403, "FORBIDDEN", f"角色 {canonical_role} 无权编辑报价草稿。")
        doc = self._quotations.get(quotation_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到报价单：{quotation_id}")
        if doc["status"] != "draft":
            raise ErpAdapterError(409, "DRAFT_LOCKED", "报价单已提交审批或已确认，禁止直接修改；如需修改请先由经理退回草稿。")

        expected_rev = payload.get("revision")
        if expected_rev is not None and int(expected_rev) != int(doc.get("revision", 1)):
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
        return dict(doc)

    def get_quotation(self, *, operator: str, role: str, quotation_id: str) -> dict[str, Any]:
        if not operator or operator == "Guest":
            raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录。")
        doc = self._quotations.get(quotation_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到报价单：{quotation_id}")
        return dict(doc)

    def submit_quotation_for_manager(
        self,
        *,
        operator: str,
        role: str,
        quotation_id: str,
        submit_note: str = "",
    ) -> dict[str, Any]:
        if not operator or operator == "Guest":
            raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录。")
        canonical_role = normalize_role(role)
        if canonical_role not in ALLOWED_QUOTATION_CREATOR_ROLES:
            raise ErpAdapterError(403, "FORBIDDEN", f"角色 {canonical_role} 无权提交报价单。")
        doc = self._quotations.get(quotation_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到报价单：{quotation_id}")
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
        if not operator or operator == "Guest":
            raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录。")
        canonical_role = normalize_role(role)
        if canonical_role not in ALLOWED_QUOTATION_APPROVER_ROLES:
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
        if not operator or operator == "Guest":
            raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录。")
        doc = self._quotations.get(quotation_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到报价单：{quotation_id}")
        if doc["status"] == "confirmed":
            raise ErpAdapterError(409, "ALREADY_CONFIRMED", "该报价单已确认，无法重复提交。")

        canonical_role = normalize_role(role)
        if require_manager_approval:
            if canonical_role not in ALLOWED_QUOTATION_APPROVER_ROLES:
                raise ErpAdapterError(403, "FORBIDDEN", f"角色 {canonical_role} 无权审批确认报价单，请由销售经理或负责人确认。")
            if operator == doc["createdBy"] or (doc.get("submittedBy") and operator == doc["submittedBy"]):
                raise ErpAdapterError(403, "SELF_APPROVAL_BLOCKED", "创建人/提交人不得审批确认自己的报价单（审批守卫拦截）。")
        else:
            if canonical_role not in (ALLOWED_QUOTATION_CREATOR_ROLES | ALLOWED_QUOTATION_APPROVER_ROLES):
                raise ErpAdapterError(403, "FORBIDDEN", f"角色 {canonical_role} 无权确认报价单。")

        doc["status"] = "confirmed"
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
        if not operator or operator == "Guest":
            raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录。")
        canonical_role = normalize_role(role)
        if canonical_role not in ALLOWED_QUOTATION_CREATOR_ROLES:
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
        if not operator or operator == "Guest":
            raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录。")
        if order_type not in ("sales_order", "purchase_order"):
            raise ErpAdapterError(400, "INVALID_ORDER_TYPE", "order_type 必须为 sales_order 或 purchase_order。")
        base = self.get_quotation_options(operator=operator, role=role)
        partners = base["customers"] if order_type == "sales_order" else list(self._suppliers)
        return {
            "orderType": order_type,
            "companies": base["companies"],
            "partners": partners,
            "customers": base["customers"],
            "suppliers": list(self._suppliers),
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
                    "lineNo": idx + 1,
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
                    "shippedQty": _fmt_qty(shipped_val),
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

    def create_order_draft(
        self,
        *,
        operator: str,
        role: str,
        order_type: str,
        idempotency_key: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        if not operator or operator == "Guest":
            raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录。")
        if order_type not in ("sales_order", "purchase_order"):
            raise ErpAdapterError(400, "INVALID_ORDER_TYPE", "order_type 必须为 sales_order 或 purchase_order。")
        creator_roles, _ = self._order_roles(order_type)
        canonical_role = normalize_role(role)
        if canonical_role not in creator_roles:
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

        lines, grand_total = self._build_order_lines(order_type, partner, raw_lines)
        self._order_seq += 1
        tx_date = payload.get("transactionDate") or date.today().isoformat()
        delivery_date = payload.get("deliveryDate") or (date.today() + timedelta(days=7)).isoformat()
        prefix = "SAL-ORD" if order_type == "sales_order" else "PUR-ORD"
        oid = f"{prefix}-{tx_date.replace('-', '')}-{self._order_seq:04d}"

        doc = {
            "id": oid,
            "orderType": order_type,
            "revision": 1,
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
        self._idempotency[idem_slot] = (digest, doc)
        return dict(doc)

    def update_order_draft(
        self,
        *,
        operator: str,
        role: str,
        order_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        if not operator or operator == "Guest":
            raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录。")
        doc = self._orders.get(order_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到订单：{order_id}")
        creator_roles, _ = self._order_roles(doc["orderType"])
        canonical_role = normalize_role(role)
        if canonical_role not in creator_roles:
            raise ErpAdapterError(403, "FORBIDDEN", f"角色 {canonical_role} 无权编辑该订单。")
        if doc["status"] != "draft":
            raise ErpAdapterError(409, "DRAFT_LOCKED", "订单已提交审批或已确认，禁止直接编辑；如需修改请先退回或使用客户改单 Diff。")

        expected_rev = payload.get("revision")
        if expected_rev is not None and int(expected_rev) != int(doc.get("revision", 1)):
            raise ErpAdapterError(409, "STALE_REVISION", "订单草稿已被更新，请刷新最新版本后重试。")

        partner_list = self._customers if doc["orderType"] == "sales_order" else self._suppliers
        partner_id = payload.get("partnerId") or doc["partnerId"]
        partner = next((p for p in partner_list if p["id"] == partner_id), None)
        if not partner:
            raise ErpAdapterError(422, "VALIDATION_ERROR", f"往来单位不存在：{partner_id}")

        raw_lines = payload.get("lines")
        if not isinstance(raw_lines, list) or not raw_lines:
            raise ErpAdapterError(422, "VALIDATION_ERROR", "至少需要一行商品明细。")

        shipped_map = {ln["productId"]: Decimal(str(ln.get("shippedQty") or "0")) for ln in doc["lines"]}
        lines, grand_total = self._build_order_lines(doc["orderType"], partner, raw_lines, existing_shipped=shipped_map)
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
        return dict(doc)

    def get_order(self, *, operator: str, role: str, order_id: str) -> dict[str, Any]:
        if not operator or operator == "Guest":
            raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录。")
        doc = self._orders.get(order_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到订单：{order_id}")
        return dict(doc)

    def submit_order_for_manager(
        self,
        *,
        operator: str,
        role: str,
        order_id: str,
        submit_note: str = "",
    ) -> dict[str, Any]:
        if not operator or operator == "Guest":
            raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录。")
        doc = self._orders.get(order_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到订单：{order_id}")
        creator_roles, _ = self._order_roles(doc["orderType"])
        if normalize_role(role) not in creator_roles:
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
        if not operator or operator == "Guest":
            raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录。")
        doc = self._orders.get(order_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到订单：{order_id}")
        _, approver_roles = self._order_roles(doc["orderType"])
        if normalize_role(role) not in approver_roles:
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
        if not operator or operator == "Guest":
            raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录。")
        doc = self._orders.get(order_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到订单：{order_id}")
        if doc["status"] == "confirmed":
            raise ErpAdapterError(409, "ALREADY_CONFIRMED", "该订单已确认，不可重复确认。")

        creator_roles, approver_roles = self._order_roles(doc["orderType"])
        canonical_role = normalize_role(role)
        if require_manager_approval:
            if canonical_role not in approver_roles:
                raise ErpAdapterError(403, "FORBIDDEN", f"角色 {canonical_role} 无权审批确认该订单。")
            if operator == doc["createdBy"] or (doc.get("submittedBy") and operator == doc["submittedBy"]):
                raise ErpAdapterError(403, "SELF_APPROVAL_BLOCKED", "创建人/提交人不得审批确认自己的订单。")
        else:
            if canonical_role not in (creator_roles | approver_roles):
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
        if not operator or operator == "Guest":
            raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录。")
        doc = self._orders.get(order_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到订单：{order_id}")
        creator_roles, approver_roles = self._order_roles(doc["orderType"])
        if normalize_role(role) not in (creator_roles | approver_roles):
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
