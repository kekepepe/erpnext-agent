"""Dual-track Taobao / 1688 / JD / PDD purchase screenshot parser: Local RapidOCR layout extraction + BYOK LLM / deterministic parser + exact Decimal arithmetic self-check."""

from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from ..llm.gateway import BYOKGateway, LLMGatewayError, parse_json_object_from_text
from ..security import SecretVault

try:
    from rapidocr_onnxruntime import RapidOCR
except ImportError:  # pragma: no cover
    RapidOCR = None  # type: ignore[assignment]

_OCR_ENGINE = None

MARKETING_NOISE_WORDS = (
    "包邮",
    "厂家直销",
    "工厂直发",
    "现货速发",
    "现货",
    "加厚",
    "正品",
    "热销",
    "爆款",
    "特价",
    "批發",
    "批发",
    "旗舰店",
    "专卖店",
    "工业级",
)

PLATFORM_PATTERNS = [
    ("taobao", ("淘宝", "天猫", "taobao", "tmall", "淘金币")),
    ("1688", ("1688", "阿里巴巴", "诚信通", "采源宝")),
    ("jd", ("京东", "jd.com", "京东自营")),
    ("pdd", ("拼多多", "pinduoduo", "百亿补贴")),
]


def _get_ocr_engine():
    global _OCR_ENGINE
    if _OCR_ENGINE is None and RapidOCR is not None:
        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def _d(val: Any) -> Decimal:
    try:
        cleaned = re.sub(r"[^0-9.\-]", "", str(val or "0"))
        return Decimal(cleaned) if cleaned else Decimal("0")
    except InvalidOperation:
        return Decimal("0")


def _fmt(val: Decimal) -> str:
    return format(val.quantize(Decimal("0.01")), "f")


def strip_ecommerce_noise(title: str) -> str:
    text = (title or "").strip()
    for word in MARKETING_NOISE_WORDS:
        text = text.replace(word, " ")
    return re.sub(r"\s+", " ", text).strip()


def run_local_ocr(image_bytes: bytes) -> str:
    """Extract layout-grouped text lines from screenshot bytes via local RapidOCR (zero external vision cost)."""
    engine = _get_ocr_engine()
    if engine is None:
        return ""
    result, _ = engine(image_bytes)
    if not result:
        return ""

    # Group OCR boxes into horizontal visual lines by Y-center proximity
    boxes = []
    for box, text, _score in result:
        ys = [pt[1] for pt in box]
        xs = [pt[0] for pt in box]
        y_mid = sum(ys) / len(ys)
        x_left = min(xs)
        boxes.append((y_mid, x_left, str(text).strip()))
    boxes.sort(key=lambda item: (item[0], item[1]))

    grouped: list[list[tuple[float, float, str]]] = []
    for item in boxes:
        if not grouped or abs(item[0] - grouped[-1][0][0]) > 18:
            grouped.append([item])
        else:
            grouped[-1].append(item)

    lines: list[str] = []
    for row in grouped:
        row.sort(key=lambda it: it[1])
        lines.append(" ".join(it[2] for it in row if it[2]))
    return "\n".join(lines)


def verify_screenshot_math(
    *,
    lines: list[dict[str, Any]],
    freight_amount: Any,
    discount_amount: Any,
    paid_amount: Any,
) -> dict[str, Any]:
    """Deterministic Decimal arithmetic check: sum(qty * unitPrice) + freight - discount == paid."""
    subtotal = Decimal("0.00")
    for ln in lines:
        qty = _d(ln.get("quantity"))
        rate = _d(ln.get("unitPrice") if ln.get("unitPrice") is not None else ln.get("rate"))
        subtotal += (qty * rate).quantize(Decimal("0.01"))

    freight = _d(freight_amount).quantize(Decimal("0.01"))
    discount = abs(_d(discount_amount)).quantize(Decimal("0.01"))
    paid = _d(paid_amount).quantize(Decimal("0.01"))

    expected_paid = (subtotal + freight - discount).quantize(Decimal("0.01"))
    diff = (paid - expected_paid).quantize(Decimal("0.01"))
    balanced = abs(diff) <= Decimal("0.01") and paid > Decimal("0.00")

    warning = ""
    if paid <= Decimal("0.00"):
        warning = "未识别到有效实付款金额，请人工核对并补填实付款！"
    elif not balanced:
        warning = (
            f"算术核验不平：明细小计 ¥{_fmt(subtotal)} + 运费 ¥{_fmt(freight)} - 优惠 ¥{_fmt(discount)}"
            f" = ¥{_fmt(expected_paid)}，与截图实付 ¥{_fmt(paid)} 相差 ¥{_fmt(diff)}，已标红强制人工核对！"
        )

    return {
        "subtotalAmount": _fmt(subtotal),
        "freightAmount": _fmt(freight),
        "discountAmount": _fmt(discount),
        "paidAmount": _fmt(paid),
        "expectedPaid": _fmt(expected_paid),
        "mathDiff": _fmt(diff),
        "mathBalanced": balanced,
        "mathWarning": warning,
    }


def _extract_deterministic_ecommerce(ocr_text: str) -> dict[str, Any]:
    """Deterministic parser for Taobao / 1688 / JD / PDD order screenshots OCR text."""
    text = (ocr_text or "").strip()
    low = text.lower()

    platform = "taobao"
    for pkey, kws in PLATFORM_PATTERNS:
        if any(k in low for k in kws):
            platform = pkey
            break

    # External order number (Taobao/1688 12-24 digits or explicit TB/AL prefixed)
    ord_m = re.search(
        r"(?:订单编号|订单号|Order\s*No\.?|交易号)\s*[:：#]?\s*([A-Za-z0-9\-]{8,30})",
        text,
        flags=re.IGNORECASE,
    )
    if not ord_m:
        ord_m = re.search(r"\b(\d{12,24})\b", text)
    external_order_no = ord_m.group(1).strip() if ord_m else ""

    # Shop name
    shop_m = re.search(r"(?:店铺|卖家|商家|Shop)\s*[:：]?\s*([^\n|]{2,40})", text, flags=re.IGNORECASE)
    shop_name = shop_m.group(1).strip() if shop_m else ""

    # Order time
    time_m = re.search(r"(20\d{2}[-/.]\d{1,2}[-/.]\d{1,2}(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?)", text)
    order_time = time_m.group(1).replace("/", "-") if time_m else ""

    # Tracking number
    trk_m = re.search(
        r"(?:快递单号|运单号|物流单号|Tracking)\s*[:：]?\s*([A-Za-z0-9]{6,24})",
        text,
        flags=re.IGNORECASE,
    )
    tracking_no = trk_m.group(1).strip() if trk_m else ""

    # Freight / discount / paid amounts
    def _find_money(pattern: str) -> str:
        m = re.search(pattern, text, flags=re.IGNORECASE)
        return _fmt(_d(m.group(1))) if m else "0.00"

    freight = _find_money(r"(?:运费|快递费|邮费|Freight)\s*[:：]?\s*[¥￥$]?\s*(\d+(?:\.\d{1,2})?)")
    discount = _find_money(r"(?:优惠|满减|立减|红包|淘金币|Discount)\s*[:：]?\s*[-−]?[¥￥$]?\s*(\d+(?:\.\d{1,2})?)")
    paid = _find_money(r"(?:实付款|实付金额|实付|合计实付|Paid\s*Total|Paid)\s*[:：]?\s*[¥￥$]?\s*(\d+(?:\.\d{1,2})?)")

    # Item lines: look for lines containing price + qty (e.g., "Item ... ¥18.00 x 70" or "Item | 18.00 | 70")
    items: list[dict[str, Any]] = []
    skip_tokens = ("订单编号", "订单号", "实付", "运费", "优惠", "满减", "店铺", "卖家", "下单时间", "快递单号", "运单号", "小计", "总价")
    for raw_ln in text.splitlines():
        ln = raw_ln.strip()
        if not ln or any(sk in ln for sk in skip_tokens):
            continue
        # Pattern A: "<title> ¥18.00 x 70" OR OCR-compacted "<title>14mm18.00x70"
        m_a = re.search(
            r"(.+?)\s*(?:单价[:：]?|[¥￥$])?\s*(?<![0-9.])(\d+\.\d{1,2}|\d+)\s*(?:元)?\s*[xX×\*]\s*(\d+(?:\.\d+)?)\s*(件|把|支|盒|箱|套|包|个|pcs)?$",
            ln,
            flags=re.IGNORECASE,
        )
        if m_a:
            raw_title = m_a.group(1).strip(" -|·:")
            price = _fmt(_d(m_a.group(2)))
            qty = m_a.group(3)
            uom = (m_a.group(4) or "").strip()
            if raw_title and _d(qty) > 0:
                items.append(
                    {
                        "rawTitle": raw_title,
                        "cleanTitle": strip_ecommerce_noise(raw_title),
                        "quantity": qty,
                        "unitPrice": price,
                        "uom": uom,
                    }
                )
                continue

        # Pattern B: "<title> 数量70 单价18.00"
        m_b = re.search(
            r"(.+?)\s+数量[:：]?\s*(\d+(?:\.\d+)?)\s*(件|把|支|盒|箱|套|包|个)?\s+单价[:：]?\s*[¥￥$]?\s*(\d+(?:\.\d{1,2})?)",
            ln,
        )
        if m_b:
            raw_title = m_b.group(1).strip(" -|·:")
            qty = m_b.group(2)
            uom = (m_b.group(3) or "").strip()
            price = _fmt(_d(m_b.group(4)))
            if raw_title and _d(qty) > 0:
                items.append(
                    {
                        "rawTitle": raw_title,
                        "cleanTitle": strip_ecommerce_noise(raw_title),
                        "quantity": qty,
                        "unitPrice": price,
                        "uom": uom,
                    }
                )

    return {
        "platform": platform,
        "externalOrderNo": external_order_no,
        "shopName": shop_name,
        "orderTime": order_time,
        "trackingNo": tracking_no,
        "freightAmount": freight,
        "discountAmount": discount,
        "paidAmount": paid,
        "items": items,
    }


def _extract_via_byok_llm(
    ocr_text: str,
    provider: dict[str, Any],
    vault: SecretVault,
    gateway: BYOKGateway,
) -> dict[str, Any]:
    system_prompt = (
        "你是电商采购截图（淘宝/1688/京东/拼多多）结构化抽取助手。"
        "请从 OCR 提取出的订单文本中抽取平台、订单号、店铺名、下单时间、快递单号、商品明细（rawTitle/quantity/unitPrice/uom）、运费、优惠、实付款。"
        "严禁自行编造金额或篡改实付款，原样提取数字。"
        '只输出严格 JSON：{"platform":"taobao|1688|jd|pdd","externalOrderNo":"","shopName":"","orderTime":"","trackingNo":"","freightAmount":"0.00","discountAmount":"0.00","paidAmount":"0.00","items":[{"rawTitle":"","quantity":"1","unitPrice":"0.00","uom":""}]}'
    )
    api_key = vault.decrypt(provider["encryptedApiKey"])
    resp = gateway.complete(
        protocol=provider["protocol"],
        base_url=provider["baseUrl"],
        api_key=api_key,
        model_id=provider["modelId"],
        system_prompt=system_prompt,
        user_prompt=ocr_text[:3500],
        max_tokens=800,
    )
    parsed = parse_json_object_from_text(resp["text"])
    if not isinstance(parsed, dict) or not isinstance(parsed.get("items"), list):
        raise LLMGatewayError("模型未返回合法的商品明细 JSON。")
    for it in parsed["items"]:
        it["cleanTitle"] = strip_ecommerce_noise(str(it.get("rawTitle") or ""))
    return parsed


def parse_purchase_screenshot(
    *,
    image_bytes: bytes | None,
    fallback_text: str,
    active_provider: dict[str, Any] | None,
    vault: SecretVault,
    gateway: BYOKGateway,
) -> dict[str, Any]:
    """Run local RapidOCR -> BYOK LLM (if configured) or deterministic ecommerce extractor + math verification."""
    ocr_text = ""
    parse_track = "text_fallback"
    if image_bytes:
        ocr_text = run_local_ocr(image_bytes)
        if ocr_text.strip():
            parse_track = "local_ocr_rule"
    if fallback_text.strip():
        ocr_text = f"{ocr_text}\n{fallback_text}".strip() if ocr_text else fallback_text.strip()

    extracted: dict[str, Any] | None = None
    if active_provider is not None and ocr_text.strip():
        try:
            cand = _extract_via_byok_llm(ocr_text, active_provider, vault, gateway)
            if cand.get("items"):
                extracted = cand
                parse_track = "local_ocr_llm" if image_bytes else "llm_text"
        except (LLMGatewayError, ValueError, KeyError):
            extracted = None

    if extracted is None:
        extracted = _extract_deterministic_ecommerce(ocr_text)

    math_res = verify_screenshot_math(
        lines=extracted.get("items") or [],
        freight_amount=extracted.get("freightAmount", "0.00"),
        discount_amount=extracted.get("discountAmount", "0.00"),
        paid_amount=extracted.get("paidAmount", "0.00"),
    )

    return {
        **extracted,
        **math_res,
        "ocrText": ocr_text,
        "parseTrack": parse_track,
    }
