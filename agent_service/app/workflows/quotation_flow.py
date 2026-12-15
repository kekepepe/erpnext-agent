"""Batch 1 Walking Skeleton workflow: chat inquiry -> BYOK extraction -> L3 tier pricing -> ERP draft -> fixed xlsx -> Mode 1 confirm."""

from __future__ import annotations

import json
import re
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

from ..erp.port import ErpAdapter, ErpAdapterError
from ..llm.gateway import BYOKGateway, LLMGatewayError, parse_json_object_from_text
from ..security import SecretVault
from ..storage import AgentStore, utc_now_iso
from ..templates.quotation_xlsx import render_quotation_xlsx


def _extract_locally(message: str, options: dict[str, Any]) -> dict[str, Any]:
    """Deterministic fallback extractor so Batch 1 works offline and before API keys are configured."""
    text = message.strip()
    lower_text = text.lower()

    # 1. Match customer
    matched_customer = None
    for cust in options.get("customers") or []:
        candidates = [cust["id"], cust["label"], *(cust.get("aliases") or [])]
        if any(token.lower() in lower_text for token in candidates if token):
            matched_customer = cust
            break
    if matched_customer is None and options.get("customers"):
        matched_customer = options["customers"][0]

    # 2. Split into clauses and match products + quantities
    clauses = [c.strip() for c in re.split(r"[,，;；\n、]+|以及|和|and", text, flags=re.IGNORECASE) if c.strip()]
    matched_items: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    products = options.get("products") or []

    def _find_qty(snippet: str) -> str:
        # Match patterns like "100件", "50 pcs", "x 20", "数量 30", or standalone leading numbers (avoiding M8/14mm/304/6.0mm)
        cleaned = re.sub(r"\b(?:304|316|M\d+(?:[xX×*]\d+)?|\d+(?:\.\d+)?\s*mm|DIN\d+)\b", " ", snippet, flags=re.IGNORECASE)
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:件|个|把|支|盒|箱|套|pcs|pc|sets?|boxes?)?", cleaned, flags=re.IGNORECASE)
        if m:
            try:
                val = Decimal(m.group(1))
                if val > 0:
                    return format(val.normalize(), "f")
            except Exception:
                pass
        return "10"

    for clause in clauses:
        cl_low = clause.lower()
        best_prod = None
        best_score = 0
        for prod in products:
            tokens = [prod["id"], prod["label"], prod.get("englishName", ""), prod.get("model", ""), *(prod.get("keywords") or [])]
            score = 0
            for tok in tokens:
                t = (tok or "").strip().lower()
                if t and t in cl_low:
                    score += len(t)
            if score > best_score:
                best_score = score
                best_prod = prod
        if best_prod and best_prod["id"] not in seen_ids:
            seen_ids.add(best_prod["id"])
            matched_items.append(
                {
                    "productId": best_prod["id"],
                    "quantity": _find_qty(clause),
                    "remark": "",
                }
            )

    if not matched_items and products:
        # Try whole-text scan for any matching product keyword
        for prod in products:
            tokens = [prod["id"], prod["label"], prod.get("model", ""), *(prod.get("keywords") or [])]
            if any(tok and tok.lower() in lower_text for tok in tokens):
                matched_items.append({"productId": prod["id"], "quantity": _find_qty(text), "remark": ""})
        if not matched_items:
            matched_items.append({"productId": products[0]["id"], "quantity": _find_qty(text), "remark": "默认样例匹配"})

    return {
        "customerId": matched_customer["id"] if matched_customer else "",
        "items": matched_items,
    }


def _extract_via_llm(
    message: str,
    options: dict[str, Any],
    provider: dict[str, Any],
    vault: SecretVault,
    gateway: BYOKGateway,
) -> tuple[dict[str, Any], dict[str, Any]]:
    customers_brief = [
        {"id": c["id"], "label": c["label"], "aliases": c.get("aliases", []), "priceList": c.get("priceList", "")}
        for c in (options.get("customers") or [])
    ]
    products_brief = [
        {
            "id": p["id"],
            "label": p["label"],
            "englishName": p.get("englishName", ""),
            "specification": p.get("specification", ""),
            "model": p.get("model", ""),
            "uom": p.get("uom", ""),
        }
        for p in (options.get("products") or [])
    ]
    system_prompt = (
        "你是五金贸易 ERP 的报价单意图解析助手。"
        "你只负责从用户输入中识别客户ID与商品明细（productId 和 quantity），严禁编造或计算价格。"
        "只输出严格合法的 JSON 对象，格式为："
        '{"customerId":"...","items":[{"productId":"...","quantity":"10","remark":""}]}'
    )
    user_prompt = json.dumps(
        {
            "userMessage": message,
            "availableCustomers": customers_brief,
            "availableProducts": products_brief,
        },
        ensure_ascii=False,
    )
    api_key = vault.decrypt(provider["encryptedApiKey"])
    resp = gateway.complete(
        protocol=provider["protocol"],
        base_url=provider["baseUrl"],
        api_key=api_key,
        model_id=provider["modelId"],
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        max_tokens=512,
    )
    parsed = parse_json_object_from_text(resp["text"])
    if not isinstance(parsed, dict) or not parsed.get("customerId") or not isinstance(parsed.get("items"), list):
        raise LLMGatewayError("模型返回的 JSON 缺少 customerId 或 items。")
    return parsed, {
        "providerId": provider["id"],
        "providerName": provider["name"],
        "protocol": provider["protocol"],
        "modelId": provider["modelId"],
        "latencyMs": resp["latencyMs"],
    }


def run_quotation_walking_skeleton(
    *,
    message: str,
    operator: str,
    role: str,
    idempotency_key: str,
    erp: ErpAdapter,
    store: AgentStore,
    vault: SecretVault,
    gateway: BYOKGateway,
    export_dir: Path,
    customer_id_override: str | None = None,
) -> dict[str, Any]:
    if not message.strip():
        raise ErpAdapterError(422, "EMPTY_MESSAGE", "请输入询价内容，例如：给客户A报价100件M8x30内六角螺栓。")

    options = erp.get_quotation_options(operator=operator, role=role)
    valid_customer_ids = {c["id"] for c in (options.get("customers") or [])}
    valid_product_ids = {p["id"] for p in (options.get("products") or [])}

    parse_mode = "local_rule_fallback"
    llm_meta: dict[str, Any] = {}
    fallback_notice = ""

    active_provider = store.get_active_provider()
    extracted: dict[str, Any] | None = None
    if active_provider is not None:
        try:
            candidate, llm_meta = _extract_via_llm(message, options, active_provider, vault, gateway)
            # Validate IDs returned by LLM against L3 catalog
            clean_items = [
                {
                    "productId": str(it["productId"]),
                    "quantity": str(it.get("quantity") or "1"),
                    "remark": str(it.get("remark") or ""),
                }
                for it in candidate.get("items", [])
                if isinstance(it, dict) and str(it.get("productId")) in valid_product_ids
            ]
            if str(candidate.get("customerId")) in valid_customer_ids and clean_items:
                extracted = {"customerId": str(candidate["customerId"]), "items": clean_items}
                parse_mode = "llm_byok"
            else:
                fallback_notice = "模型提取结果未能完全命中主数据，已自动回退规则引擎匹配。"
        except (LLMGatewayError, ValueError, KeyError) as exc:
            fallback_notice = f"已配置的模型调用未成功（{exc}），已自动回退本地规则匹配以保证流程可用。"

    if extracted is None:
        extracted = _extract_locally(message, options)

    customer_id = customer_id_override if (customer_id_override and customer_id_override in valid_customer_ids) else extracted["customerId"]
    if not customer_id or customer_id not in valid_customer_ids:
        raise ErpAdapterError(422, "CUSTOMER_NOT_RESOLVED", "未能识别有效客户，请在对话中明确客户名称。")

    company_id = options["defaults"]["companyId"]
    tx_date = options["defaults"]["transactionDate"]
    valid_till = options["defaults"].get("validTill", "")

    priced_lines: list[dict[str, Any]] = []
    warnings: list[str] = []
    for item in extracted["items"]:
        quote = erp.resolve_price_quote(
            operator=operator,
            role=role,
            company_id=company_id,
            customer_id=customer_id,
            product_id=item["productId"],
            quantity=str(item["quantity"]),
            posting_date=tx_date,
        )
        selected = quote["selected"]
        rate_str = str(selected.get("rate") or "0.00")
        min_check = quote.get("minimumSaleCheck") or {}
        if min_check.get("belowMinimumSale") and min_check.get("warning"):
            warnings.append(f"{item['productId']}: {min_check['warning']}")
        priced_lines.append(
            {
                "productId": item["productId"],
                "quantity": str(item["quantity"]),
                "rate": rate_str,
                "priceSource": selected.get("sourceLabel") or selected.get("source") or "",
                "remark": item.get("remark", ""),
            }
        )

    draft_payload = {
        "companyId": company_id,
        "customerId": customer_id,
        "transactionDate": tx_date,
        "validTill": valid_till,
        "lines": priced_lines,
    }
    erp_doc = erp.create_quotation_draft(
        operator=operator,
        role=role,
        idempotency_key=idempotency_key,
        payload=draft_payload,
    )
    erp_doc["approvalMode"] = 1

    export_filename = f"{erp_doc['id']}.xlsx"
    export_path = export_dir / export_filename
    render_quotation_xlsx(erp_doc, export_path)

    record_id = f"AQ-{uuid.uuid4().hex[:10].upper()}"
    saved = store.save_quotation_record(
        {
            "id": record_id,
            "erpQuotationId": erp_doc["id"],
            "customerId": erp_doc["customerId"],
            "customerName": erp_doc["customerName"],
            "priceList": erp_doc.get("priceList", ""),
            "approvalMode": 1,
            "status": erp_doc["status"],
            "parseMode": parse_mode,
            "sourceMessage": message,
            "payload": erp_doc,
            "exportXlsxPath": str(export_path),
            "createdBy": operator,
        }
    )
    store.record_audit(
        operator=operator,
        role=role,
        action="create_quotation_draft",
        target_type="Quotation",
        target_id=erp_doc["id"],
        status="OK",
        detail={
            "recordId": record_id,
            "parseMode": parse_mode,
            "llmMeta": llm_meta,
            "erpMode": erp.mode_name,
            "lineCount": len(erp_doc["lines"]),
            "grandTotal": erp_doc["grandTotal"],
        },
    )

    reply_lines = [
        f"已为 **{erp_doc['customerName']}**（{erp_doc.get('priceList', '默认档位')}）生成报价草稿 `{erp_doc['id']}`，共 {len(erp_doc['lines'])} 项商品，合计 **¥{erp_doc['grandTotal']}**。",
        "价格全部来自 L3 确定性取价引擎，固定模板 `.xlsx` 报价单已生成。",
        "当前审批方式：**模式 1（纯人工确认）**，请具备审批权限的人员在右侧核对无误后点击「确认报价单」。",
    ]
    if fallback_notice:
        reply_lines.append(f"提示：{fallback_notice}")

    return {
        "recordId": saved["id"],
        "erpQuotationId": erp_doc["id"],
        "erpMode": erp.mode_name,
        "parseMode": parse_mode,
        "llmMeta": llm_meta,
        "fallbackNotice": fallback_notice,
        "approvalMode": 1,
        "approvalModeLabel": "模式 1：纯人工确认",
        "warnings": warnings,
        "assistantReply": "\n".join(reply_lines),
        "quotation": erp_doc,
        "exportUrl": f"/api/v1/quotations/{erp_doc['id']}/export.xlsx",
    }


def confirm_quotation_mode1_flow(
    *,
    quotation_id: str,
    operator: str,
    role: str,
    confirm_note: str,
    erp: ErpAdapter,
    store: AgentStore,
    export_dir: Path,
) -> dict[str, Any]:
    existing = store.get_quotation_record(quotation_id)
    if existing is None:
        raise ErpAdapterError(404, "NOT_FOUND", f"找不到报价记录：{quotation_id}")

    erp_id = existing["erpQuotationId"]
    confirmed_doc = erp.confirm_quotation_mode1(
        operator=operator,
        role=role,
        quotation_id=erp_id,
        confirm_note=confirm_note,
    )
    confirmed_doc["approvalMode"] = existing["approvalMode"]

    export_path = export_dir / f"{erp_id}.xlsx"
    render_quotation_xlsx(confirmed_doc, export_path)

    updated = store.save_quotation_record(
        {
            "id": existing["id"],
            "erpQuotationId": erp_id,
            "customerId": confirmed_doc["customerId"],
            "customerName": confirmed_doc["customerName"],
            "priceList": confirmed_doc.get("priceList", ""),
            "approvalMode": existing["approvalMode"],
            "status": confirmed_doc["status"],
            "parseMode": existing["parseMode"],
            "sourceMessage": existing["sourceMessage"],
            "payload": confirmed_doc,
            "exportXlsxPath": str(export_path),
            "createdBy": existing["createdBy"],
            "confirmedBy": operator,
            "confirmedAt": utc_now_iso(),
        }
    )
    store.record_audit(
        operator=operator,
        role=role,
        action="confirm_quotation_mode1",
        target_type="Quotation",
        target_id=erp_id,
        status="OK",
        detail={"recordId": existing["id"], "confirmNote": confirm_note},
    )
    return {
        "recordId": updated["id"],
        "erpQuotationId": erp_id,
        "status": updated["status"],
        "confirmedBy": operator,
        "confirmedAt": updated["confirmedAt"],
        "quotation": confirmed_doc,
        "exportUrl": f"/api/v1/quotations/{erp_id}/export.xlsx",
    }
