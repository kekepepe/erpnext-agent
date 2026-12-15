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
    "warehouse_clerk": "R1库存经办",
    "director": "R1业务负责人",
    "system_manager": "System Manager",
}
ALLOWED_QUOTATION_CREATOR_ROLES = {"R1销售经办", "R1销售经理", "System Manager"}
ALLOWED_QUOTATION_APPROVER_ROLES = {"R1销售经理", "R1业务负责人", "System Manager"}


def normalize_role(role: str) -> str:
    raw = (role or "").strip()
    return ROLE_ALIASES.get(raw, raw)


def _fmt_dec(val: Decimal) -> str:
    q = val.quantize(Decimal("0.01"))
    return format(q, "f")


def _canonical_digest(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class SyntheticErpAdapter(ErpAdapter):
    """In-memory synthetic ERP adapter mirroring ERPNext v16 + hardware_erp pricing & approval guards."""

    mode_name = "synthetic"

    def __init__(self) -> None:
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
        self._products = [
            {
                "id": "HW-BOLT-M8X30",
                "label": "304不锈钢内六角螺栓 M8×30",
                "englishName": "304 Stainless Hex Socket Cap Bolt M8x30",
                "specification": "M8×30",
                "model": "DIN912-M8-30",
                "uom": "件",
                "minimumSale": "0.65",
                "stockQty": "1200",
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
                "minimumSale": "0.22",
                "stockQty": "3500",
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
                "minimumSale": "22.00",
                "stockQty": "85",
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
                "minimumSale": "6.50",
                "stockQty": "240",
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
        self._quotations: dict[str, dict[str, Any]] = {}
        self._idempotency: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}
        self._seq = 0

    def health(self) -> dict[str, Any]:
        return {
            "mode": self.mode_name,
            "connected": True,
            "note": "本地合成 L3 适配器运行中（与 ERPNext Business API v1 契约同构）",
        }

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
                    "minimumSale": p["minimumSale"],
                    "stockQty": p["stockQty"],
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
    ) -> dict[str, Any]:
        if not operator or operator == "Guest":
            raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录。")
        customer = next((c for c in self._customers if c["id"] == customer_id), None)
        if not customer:
            raise ErpAdapterError(422, "CUSTOMER_NOT_FOUND", f"未找到客户：{customer_id}")
        product = next((p for p in self._products if p["id"] == product_id), None)
        if not product:
            raise ErpAdapterError(422, "PRODUCT_NOT_FOUND", f"未找到商品：{product_id}")

        candidates: list[dict[str, Any]] = []
        party_rate = product["partyPrices"].get(customer_id)
        if party_rate is not None:
            candidates.append(
                {
                    "source": "party_price",
                    "sourceLabel": f"客户专价（{customer['label']}）",
                    "rate": party_rate,
                    "priceList": customer["priceList"],
                }
            )
        tier_rate = product["prices"].get(customer["priceList"])
        if tier_rate is not None:
            candidates.append(
                {
                    "source": "tier_price",
                    "sourceLabel": f"客户等级档位价（{customer['priceList']}）",
                    "rate": tier_rate,
                    "priceList": customer["priceList"],
                }
            )
        retail_rate = product["prices"].get("零售价")
        if retail_rate is not None and customer["priceList"] != "零售价":
            candidates.append(
                {
                    "source": "item_default",
                    "sourceLabel": "默认零售价",
                    "rate": retail_rate,
                    "priceList": "零售价",
                }
            )

        selected = candidates[0] if candidates else {
            "source": "none",
            "sourceLabel": "无匹配价格",
            "rate": "0.00",
            "priceList": customer["priceList"],
        }
        rate_dec = Decimal(str(selected["rate"]))
        min_dec = Decimal(str(product["minimumSale"]))
        below_min = rate_dec < min_dec
        return {
            "productId": product["id"],
            "customerId": customer["id"],
            "priceList": customer["priceList"],
            "selected": selected,
            "candidates": candidates,
            "minimumSaleCheck": {
                "belowMinimumSale": below_min,
                "minimumSaleRate": _fmt_dec(min_dec),
                "warning": f"建议价 {_fmt_dec(rate_dec)} 低于最低售价参考 {_fmt_dec(min_dec)}" if below_min else None,
            },
        }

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
                    "uom": item.get("uom") or product["uom"],
                    "quantity": format(qty_dec.normalize(), "f"),
                    "rate": _fmt_dec(rate_dec),
                    "amount": _fmt_dec(amount_dec),
                    "priceSource": item.get("priceSource", ""),
                    "minimumSaleRate": product["minimumSale"],
                    "belowMinimumSale": rate_dec < Decimal(product["minimumSale"]),
                    "stockQty": product["stockQty"],
                    "remark": item.get("remark", ""),
                }
            )

        self._seq += 1
        tx_date = payload.get("transactionDate") or date.today().isoformat()
        valid_till = payload.get("validTill") or (date.today() + timedelta(days=15)).isoformat()
        qid = f"SAL-QTN-{tx_date.replace('-', '')}-{self._seq:04d}"
        doc = {
            "id": qid,
            "companyId": payload.get("companyId") or self._companies[0]["id"],
            "customerId": customer["id"],
            "customerName": customer["label"],
            "tierLabel": customer["tierLabel"],
            "priceList": customer["priceList"],
            "transactionDate": tx_date,
            "validTill": valid_till,
            "currency": payload.get("currency") or customer["currency"],
            "grandTotal": _fmt_dec(grand_total),
            "status": "draft",
            "createdBy": operator,
            "confirmedBy": "",
            "confirmNote": "",
            "lines": lines,
        }
        self._quotations[qid] = doc
        self._idempotency[idem_slot] = (digest, doc)
        return dict(doc)

    def get_quotation(self, *, operator: str, role: str, quotation_id: str) -> dict[str, Any]:
        if not operator or operator == "Guest":
            raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录。")
        doc = self._quotations.get(quotation_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到报价单：{quotation_id}")
        return dict(doc)

    def confirm_quotation_mode1(
        self,
        *,
        operator: str,
        role: str,
        quotation_id: str,
        confirm_note: str = "",
    ) -> dict[str, Any]:
        if not operator or operator == "Guest":
            raise ErpAdapterError(401, "UNAUTHORIZED", "请先登录。")
        doc = self._quotations.get(quotation_id)
        if not doc:
            raise ErpAdapterError(404, "NOT_FOUND", f"未找到报价单：{quotation_id}")
        if doc["status"] != "draft":
            raise ErpAdapterError(409, "ALREADY_CONFIRMED", "该报价单已确认，无法重复提交。")
        canonical_role = normalize_role(role)
        if canonical_role not in ALLOWED_QUOTATION_APPROVER_ROLES:
            raise ErpAdapterError(403, "FORBIDDEN", f"角色 {canonical_role} 无权审批确认报价单，请由销售经理或负责人确认。")
        if operator == doc["createdBy"]:
            raise ErpAdapterError(403, "SELF_APPROVAL_BLOCKED", "创建人不得审批确认自己创建的报价单（审批守卫拦截）。")

        doc["status"] = "confirmed"
        doc["confirmedBy"] = operator
        doc["confirmNote"] = confirm_note
        return dict(doc)
