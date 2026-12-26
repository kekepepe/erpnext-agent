"""Batch 1 & Batch 2 Quotation workflow: chat/file inquiry -> 3-layer SKU match & alias flywheel -> UOM/tier pricing -> inline edit + Diff -> 3-mode 2-stage approval -> XLSX & PDF."""

from __future__ import annotations

import copy
import json
import re
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

from ..auth import get_current_actor_context
from ..erp.erpnext import validate_quotation_readback
from ..erp.port import ErpAdapter, ErpAdapterError
from ..ingestion.inquiry_parser import parse_inquiry_file
from ..llm.gateway import BYOKGateway, LLMGatewayError, parse_json_object_from_text
from ..matching.sku_matcher import match_inquiry_item
from ..security import SecretVault
from ..storage import AgentStore, utc_now_iso
from ..templates.quotation_pdf import render_quotation_pdf
from ..templates.quotation_xlsx import render_quotation_xlsx
from .approval_engine import (
    MODE_LABELS, build_approval_analysis, compute_human_diff, draft_results, finish_draft, start_draft,
)


def _find_customer_from_text(text: str, customers: list[dict[str, Any]]) -> dict[str, Any] | None:
    lower_text = (text or "").lower()
    for cust in customers:
        candidates = [cust["id"], cust["label"], *(cust.get("aliases") or [])]
        if any(token.lower() in lower_text for token in candidates if token):
            return cust
    return customers[0] if customers else None


def _extract_clauses_locally(message: str) -> list[dict[str, Any]]:
    """Split natural-language inquiry text into (rawText, quantity, uom) clauses."""
    text = (message or "").strip()
    clauses = [c.strip() for c in re.split(r"[,，;；\n、]+|以及|和|and", text, flags=re.IGNORECASE) if c.strip()]
    results: list[dict[str, Any]] = []
    for clause in clauses:
        cleaned = re.sub(r"\b(?:304|316|M\d+(?:[xX×*]\d+)?|\d+(?:\.\d+)?\s*mm|DIN\d+)\b", " ", clause, flags=re.IGNORECASE)
        m = re.search(
            r"(\d+(?:\.\d+)?)\s*(件|个|把|支|盒|箱|套|包|pcs|pc|sets?|boxes?|box|ctn)?",
            cleaned,
            flags=re.IGNORECASE,
        )
        qty = "10"
        uom = ""
        if m:
            try:
                val = Decimal(m.group(1))
                if val > 0:
                    qty = format(val.normalize(), "f")
            except Exception:
                pass
            uom = (m.group(2) or "").strip()
        # Strip explicit customer inquiry prefixes (e.g. "给客户A报价：" / "Customer A needs a quote for")
        raw_desc = re.sub(
            r"^(?:(?:给|帮|为)?(?:客户[A-Za-z0-9]|Customer\s*[A-Za-z0-9])\s*(?:做|发|来|的)?(?:报价|询价|needs?\s+a\s+quote\s+for)|(?:给|帮|为)?(?:客户[A-Za-z0-9]|Customer\s*[A-Za-z0-9])[:：\s]+)[:：\s]*",
            "",
            clause,
            flags=re.IGNORECASE,
        ).strip()
        if m:
            qty_uom_span = m.group(0).strip()
            if qty_uom_span and len(qty_uom_span) >= 2:
                raw_desc = re.sub(re.escape(qty_uom_span), " ", raw_desc, count=1).strip()
        raw_desc = re.sub(r"\s+", " ", raw_desc).strip(" :：,，")
        results.append({"rawText": raw_desc or clause, "quantity": qty, "uom": uom, "remark": ""})
    return results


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
        "你只负责从用户输入中识别客户ID与商品明细（productId/rawText、quantity、uom），严禁编造或计算价格。"
        "只输出严格合法的 JSON 对象，格式为："
        '{"customerId":"...","items":[{"productId":"...","rawText":"...","quantity":"10","uom":"","remark":""}]}'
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
        max_tokens=768,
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


def _render_all_templates(erp_doc: dict[str, Any], export_dir: Path) -> tuple[Path, Path]:
    qid = erp_doc["id"]
    xlsx_path = export_dir / f"{qid}.xlsx"
    pdf_path = export_dir / f"{qid}.pdf"
    render_quotation_xlsx(erp_doc, xlsx_path)
    render_quotation_pdf(erp_doc, pdf_path)
    return xlsx_path, pdf_path


UNREACHABLE_QUOTATION_WARNING = "暂时无法连线核实 ERP 最新报价状态，禁止作为有效报价引用"


def _compose_quotation_response(
    *,
    saved: dict[str, Any],
    pkg: dict[str, Any],
    erp_mode: str,
    llm_meta: dict[str, Any] | None = None,
    fallback_notice: str = "",
    unmatched_items: list[dict[str, Any]] | None = None,
    assistant_reply: str = "",
) -> dict[str, Any]:
    erp_doc = saved["payload"]
    qid = saved["erpQuotationId"]
    mode = int(pkg.get("approvalMode", 1))
    warnings: list[str] = []
    erp_sync_status = str(erp_doc.get("erpSyncStatus") or "synced")
    is_unreachable = erp_sync_status == "unreachable"
    is_cancelled = (
        int(erp_doc.get("docstatus") or 0) == 2
        or str(erp_doc.get("status") or "").lower() == "cancelled"
        or bool(erp_doc.get("isCancelled"))
        or str(erp_doc.get("erpStatus") or "") == "Cancelled"
    )
    if is_unreachable:
        erp_doc["erpSyncStatus"] = "unreachable"
        erp_doc["isEffective"] = False
        warning_text = erp_doc.get("warning") or UNREACHABLE_QUOTATION_WARNING
        erp_doc["warning"] = warning_text
        warnings.append(warning_text)
    elif is_cancelled:
        erp_doc["docstatus"] = 2
        erp_doc["status"] = "cancelled"
        erp_doc["isCancelled"] = True
        erp_doc["isEffective"] = False
        warning_text = erp_doc.get("warning") or "该报价单已撤销，不可作为有效报价引用"
        erp_doc["warning"] = warning_text
        warnings.append(warning_text)
    elif erp_doc.get("isExpired"):
        erp_doc["isEffective"] = False
        warning_text = erp_doc.get("warning") or "该报价单已过期，请重新核价"
        erp_doc["warning"] = warning_text
        warnings.append(warning_text)
    elif str(erp_doc.get("erpStatus") or "") == "Lost":
        erp_doc["isEffective"] = False
        warning_text = erp_doc.get("warning") or "该报价单已失单失效，不可作为有效报价引用"
        erp_doc["warning"] = warning_text
        warnings.append(warning_text)
    for idx, ln in enumerate(erp_doc.get("lines") or [], 1):
        if ln.get("belowMinimumSale"):
            warnings.append(f"第{ln.get('lineNo') or idx}行 {ln.get('productId', '')} 低于最低售价参考 ¥{ln.get('minimumSaleRate')}")
        if ln.get("uomWarning"):
            warnings.append(ln["uomWarning"])
        if ln.get("stockShortage"):
            warnings.append(
                f"第{ln.get('lineNo') or idx}行 {ln.get('productId', '')} 需求 {ln.get('stockQtyRequired', ln.get('quantity'))}{ln.get('stockUom', ln.get('uom', ''))}，超过当前现货 {ln.get('stockQty')}"
            )

    effective_stage = "cancelled" if is_cancelled else pkg.get("stage", erp_doc.get("status", "draft"))
    is_effective = bool(
        not is_unreachable
        and not is_cancelled
        and not erp_doc.get("isExpired")
        and str(erp_doc.get("erpStatus") or "") != "Lost"
        and erp_doc.get("isEffective", False)
    )
    resp = {
        **draft_results(erp_doc, pkg),
        "recordId": saved["id"],
        "erpQuotationId": qid,
        "erpMode": erp_mode,
        "erpSyncStatus": erp_sync_status,
        "isEffective": is_effective,
        "parseMode": saved["parseMode"],
        "llmMeta": llm_meta or {},
        "fallbackNotice": fallback_notice,
        "approvalMode": mode,
        "approvalModeLabel": MODE_LABELS.get(mode, MODE_LABELS[1]),
        "requireManagerApproval": bool(pkg.get("requireManagerApproval", True)),
        "stage": effective_stage,
        "status": "cancelled" if is_cancelled else saved.get("status", erp_doc.get("status", "draft")),
        "humanDiff": pkg.get("humanDiff") or [],
        "advisory": pkg.get("advisory") or {},
        "decisionOptions": pkg.get("decisionOptions") or [],
        "selectedOptionId": pkg.get("selectedOptionId") or "",
        "submittedBy": pkg.get("submittedBy") or "",
        "submittedAt": pkg.get("submittedAt") or "",
        "confirmedBy": pkg.get("confirmedBy") or "",
        "confirmedAt": pkg.get("confirmedAt") or "",
        "rejectReason": pkg.get("rejectReason") or erp_doc.get("rejectReason") or "",
        "unmatchedItems": unmatched_items or [],
        "warnings": warnings,
        "assistantReply": assistant_reply,
        "quotation": erp_doc,
        "exportUrl": f"/api/v1/quotations/{qid}/export.xlsx",
        "exportPdfUrl": f"/api/v1/quotations/{qid}/export.pdf",
    }
    if erp_doc.get("warning"):
        resp["warning"] = erp_doc["warning"]
    return resp


def _persist_aliases_from_lines(
    *,
    customer_id: str,
    lines: list[dict[str, Any]],
    operator: str,
    store: AgentStore,
) -> int:
    written = 0
    for ln in lines:
        raw_text = (ln.get("rawText") or "").strip()
        pid = (ln.get("productId") or "").strip()
        if raw_text and pid and raw_text.lower() != pid.lower():
            res = store.upsert_sku_alias(
                raw_text=raw_text,
                product_id=pid,
                customer_id=customer_id,
                uom=ln.get("uom") or "",
                conversion_factor=str(ln.get("conversionFactor") or "1"),
                confirmed_by=operator,
            )
            if res is not None:
                written += 1
    return written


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
    requested_approval_mode: int | None = 1,
    file_items: list[dict[str, Any]] | None = None,
    file_source_label: str = "",
) -> dict[str, Any]:
    if not message.strip() and not file_items:
        raise ErpAdapterError(422, "EMPTY_MESSAGE", "请输入询价内容或上传询价文件（.xlsx / .csv / .txt）。")

    options = erp.get_quotation_options(operator=operator, role=role)
    customers = options.get("customers") or []
    products = options.get("products") or []
    valid_customer_ids = {c["id"] for c in customers}
    valid_product_ids = {p["id"] for p in products}

    parse_mode = "file_structured" if file_items else "local_rule_fallback"
    llm_meta: dict[str, Any] = {}
    fallback_notice = ""
    raw_items_to_match: list[dict[str, Any]] = []
    customer_id = ""

    if file_items:
        matched_cust = _find_customer_from_text(message, customers)
        customer_id = matched_cust["id"] if matched_cust else ""
        raw_items_to_match = list(file_items)
    else:
        active_provider = store.get_active_provider()
        if active_provider is not None:
            try:
                candidate, llm_meta = _extract_via_llm(message, options, active_provider, vault, gateway)
                clean_items = []
                for it in candidate.get("items", []):
                    if not isinstance(it, dict):
                        continue
                    pid = str(it.get("productId") or "")
                    clean_items.append(
                        {
                            "productId": pid if pid in valid_product_ids else "",
                            "rawText": str(it.get("rawText") or pid or ""),
                            "quantity": str(it.get("quantity") or "1"),
                            "uom": str(it.get("uom") or ""),
                            "remark": str(it.get("remark") or ""),
                        }
                    )
                if str(candidate.get("customerId")) in valid_customer_ids and clean_items:
                    customer_id = str(candidate["customerId"])
                    raw_items_to_match = clean_items
                    parse_mode = "llm_byok"
                else:
                    fallback_notice = "模型提取结果未能完全命中主数据，已自动回退三层规则与别名引擎匹配。"
            except (LLMGatewayError, ValueError, KeyError) as exc:
                fallback_notice = f"已配置的模型调用未成功（{exc}），已自动回退本地三层匹配引擎以保证流程可用。"

        if not raw_items_to_match:
            matched_cust = _find_customer_from_text(message, customers)
            customer_id = matched_cust["id"] if matched_cust else ""
            raw_items_to_match = _extract_clauses_locally(message)

    if customer_id_override and customer_id_override in valid_customer_ids:
        customer_id = customer_id_override
    if not customer_id or customer_id not in valid_customer_ids:
        raise ErpAdapterError(422, "CUSTOMER_NOT_RESOLVED", "未能识别有效客户，请在对话中明确客户名称。")

    company_id = options["defaults"]["companyId"]
    tx_date = options["defaults"]["transactionDate"]
    valid_till = options["defaults"].get("validTill", "")

    matched_lines: list[dict[str, Any]] = []
    quotes = {}
    unmatched_items: list[dict[str, Any]] = []

    for entry in raw_items_to_match:
        pre_pid = entry.get("productId") or ""
        raw_text = (entry.get("rawText") or "").strip()
        qty = str(entry.get("quantity") or "1")
        uom = (entry.get("uom") or "").strip()
        remark = (entry.get("remark") or "").strip()

        if pre_pid and pre_pid in valid_product_ids:
            selected_pid = pre_pid
            match_conf = 0.95
            match_source = "llm_byok"
            match_reason = "BYOK 模型识别命中库存编码"
            candidates = [{"productId": pre_pid, "confidence": 0.95, "source": "llm_byok", "reason": match_reason}]
            needs_review = False
        else:
            mres = match_inquiry_item(
                raw_text=raw_text,
                customer_id=customer_id,
                products=products,
                store=store,
            )
            if mres["unmatched"] or not mres["selected"]:
                unmatched_items.append(
                    {
                        "rawText": raw_text,
                        "quantity": qty,
                        "uom": uom,
                        "remark": remark,
                        "candidates": mres["candidates"],
                    }
                )
                continue
            selected_pid = mres["selected"]["productId"]
            match_conf = mres["selected"]["confidence"]
            match_source = mres["selected"]["source"]
            match_reason = mres["selected"]["reason"]
            candidates = mres["candidates"]
            needs_review = bool(mres["needsReview"])
            if not uom and mres.get("suggestedUom"):
                uom = mres["suggestedUom"]

        quote = erp.resolve_price_quote(
            operator=operator,
            role=role,
            company_id=company_id,
            customer_id=customer_id,
            product_id=selected_pid,
            quantity=qty,
            posting_date=tx_date,
            uom=uom or None,
        )
        quotes[selected_pid, quote.get("uom") or uom] = quote
        selected_price = quote["selected"]
        matched_lines.append(
            {
                "productId": selected_pid,
                "quantity": qty,
                "uom": quote.get("uom") or uom,
                "rate": str(selected_price.get("rate") or "0.00"),
                "priceSource": selected_price.get("sourceLabel") or selected_price.get("source") or "",
                "rawText": raw_text,
                "matchConfidence": match_conf,
                "matchSource": match_source,
                "matchReason": match_reason,
                "matchCandidates": candidates,
                "needsReview": needs_review,
                "remark": remark,
            }
        )

    # Guarantee at least one fallback matched line if pure casual text had no direct product token
    if not matched_lines and not unmatched_items and products:
        fallback_prod = products[0]
        quote = erp.resolve_price_quote(
            operator=operator,
            role=role,
            company_id=company_id,
            customer_id=customer_id,
            product_id=fallback_prod["id"],
            quantity="10",
            posting_date=tx_date,
        )
        quotes[fallback_prod["id"], fallback_prod["uom"]] = quote
        matched_lines.append(
            {
                "productId": fallback_prod["id"],
                "quantity": "10",
                "uom": fallback_prod["uom"],
                "rate": str(quote["selected"].get("rate") or "0.00"),
                "priceSource": quote["selected"].get("sourceLabel") or "",
                "rawText": message[:80],
                "matchConfidence": 0.4,
                "matchSource": "fallback",
                "matchReason": "默认候选占位，请人工核对替换",
                "matchCandidates": [],
                "needsReview": True,
                "remark": "默认样例匹配",
            }
        )

    if not matched_lines and unmatched_items:
        # Still create a single-line placeholder or ask user to quick-create via structured 422 with unmatched list
        raise ErpAdapterError(
            422,
            "ALL_ITEMS_UNMATCHED",
            f"检测到 {len(unmatched_items)} 项未建档商品（如：{unmatched_items[0]['rawText']}），请先使用「行内快捷建品」建档后再报价。",
        )

    draft_payload = {
        "companyId": company_id,
        "customerId": customer_id,
        "transactionDate": tx_date,
        "validTill": valid_till,
        "lines": matched_lines,
    }
    erp_doc = erp.create_quotation_draft(
        operator=operator,
        role=role,
        idempotency_key=idempotency_key,
        payload=draft_payload,
    )

    erp_doc = start_draft(erp_doc, "quotation")
    existing_rec = store.get_quotation_record(erp_doc["id"])
    record_id = existing_rec["id"] if existing_rec else f"AQ-{uuid.uuid4().hex[:10].upper()}"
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
            "sourceMessage": f"[{file_source_label}] {message}".strip() if file_source_label else message,
            "payload": erp_doc,
            "exportXlsxPath": "",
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
            "draftSaveResult": erp_doc["draftSaveResult"],
            "recordId": record_id,
            "parseMode": parse_mode,
            "requestedApprovalMode": requested_approval_mode,
            "unmatchedCount": len(unmatched_items),
            "lineCount": len(erp_doc["lines"]),
            "grandTotal": erp_doc["grandTotal"],
        },
    )

    analysis, xlsx_path, pdf_path = finish_draft(
        erp_doc, analyze=build_approval_analysis, render=_render_all_templates, export_dir=export_dir,
        requested_mode=requested_approval_mode, unmatched_count=len(unmatched_items),
        products=products, matches=matched_lines, quotes=quotes,
    )
    saved = store.save_quotation_record({**saved, "payload": erp_doc, "approvalMode": analysis["approvalMode"],
                                      "exportXlsxPath": xlsx_path, "exportPdfPath": pdf_path})
    policy = store.get_approval_policy()
    approval_mode = analysis["approvalMode"]
    existing_pkg = store.get_approval_package(erp_doc["id"])
    ai_original = existing_pkg["aiOriginal"] if existing_pkg else copy.deepcopy(erp_doc)
    pkg = store.save_approval_package(
        {
            "quotationId": erp_doc["id"],
            "approvalMode": approval_mode,
            "requireManagerApproval": policy["requireManagerApproval"],
            "stage": erp_doc["status"],
            "aiOriginal": ai_original,
            "humanDiff": compute_human_diff(ai_original, erp_doc),
            "advisory": analysis["advisory"],
            "decisionOptions": analysis["decisionOptions"],
            "selectedOptionId": existing_pkg.get("selectedOptionId", "") if existing_pkg else "",
            "exportPdfPath": str(pdf_path),
        }
    )

    reply_lines = [
        f"已为 **{erp_doc['customerName']}**（{erp_doc.get('priceList', '默认档位')}）生成报价草稿 `{erp_doc['id']}`，共 {len(erp_doc['lines'])} 项已匹配商品，合计 **¥{erp_doc['grandTotal']}**。",
        f"审批方式：**{analysis['approvalModeLabel']}**（{analysis['routingReason']}）。",
        "右侧可直接手动修改任意商品、数量、单位与单价；核对无误后"
        + ("提交经理复核确认。" if policy["requireManagerApproval"] else "即可直接确认定稿。"),
    ]
    if unmatched_items:
        reply_lines.append(f"另有 {len(unmatched_items)} 项库存未建档商品，可在右侧点击「行内快捷建品」一键建档并加入报价。")
    if fallback_notice:
        reply_lines.append(f"提示：{fallback_notice}")

    return _compose_quotation_response(
        saved=saved,
        pkg=pkg,
        erp_mode=erp.mode_name,
        llm_meta=llm_meta,
        fallback_notice=fallback_notice,
        unmatched_items=unmatched_items,
        assistant_reply="\n".join(reply_lines),
    )


def update_quotation_draft_flow(
    *,
    quotation_id: str,
    payload: dict[str, Any],
    operator: str,
    role: str,
    erp: ErpAdapter,
    store: AgentStore,
    export_dir: Path,
    preserve_decision_options: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    existing = store.get_quotation_record(quotation_id)
    if existing is None:
        raise ErpAdapterError(404, "NOT_FOUND", f"找不到报价记录：{quotation_id}")
    erp_id = existing["erpQuotationId"]
    prev_pkg = store.get_approval_package(erp_id)

    updated_doc = erp.update_quotation_draft(
        operator=operator,
        role=role,
        quotation_id=erp_id,
        payload=payload,
    )
    updated_doc = start_draft(updated_doc, "quotation")
    requested_mode = payload.get("approvalMode")
    if requested_mode not in (1, 2, 3):
        requested_mode = prev_pkg["approvalMode"] if prev_pkg else existing["approvalMode"]

    # Alias flywheel write-back whenever human edits/confirms a line with rawText
    aliases_written = _persist_aliases_from_lines(
        customer_id=updated_doc["customerId"],
        lines=updated_doc["lines"],
        operator=operator,
        store=store,
    )

    ai_original = prev_pkg["aiOriginal"] if prev_pkg else copy.deepcopy(existing["payload"])
    human_diff = compute_human_diff(ai_original, updated_doc)
    policy = store.get_approval_policy()

    saved = store.save_quotation_record(
        {
            "id": existing["id"],
            "erpQuotationId": erp_id,
            "customerId": updated_doc["customerId"],
            "customerName": updated_doc["customerName"],
            "priceList": updated_doc.get("priceList", ""),
            "approvalMode": 1,
            "status": updated_doc["status"],
            "parseMode": existing["parseMode"],
            "sourceMessage": existing["sourceMessage"],
            "payload": updated_doc,
            "exportXlsxPath": "",
            "createdBy": existing["createdBy"],
            "confirmedBy": "",
            "confirmedAt": "",
        }
    )
    store.record_audit(
        operator=operator,
        role=role,
        action="update_quotation_draft",
        target_type="Quotation",
        target_id=erp_id,
        status="OK",
        detail={
            "draftSaveResult": updated_doc["draftSaveResult"],
            "revision": updated_doc.get("revision"),
            "diffCount": len(human_diff),
            "aliasesWritten": aliases_written,
            "requestedApprovalMode": requested_mode,
            "grandTotal": updated_doc["grandTotal"],
        },
    )
    analysis, xlsx_path, pdf_path = finish_draft(
        updated_doc, analyze=build_approval_analysis, render=_render_all_templates, export_dir=export_dir,
        requested_mode=requested_mode,
    )
    saved = store.save_quotation_record({**saved, "payload": updated_doc, "approvalMode": analysis["approvalMode"],
                                      "exportXlsxPath": xlsx_path, "exportPdfPath": pdf_path})
    # Preserve frozen decision options when applying an option/switching mode;
    # regenerate fresh baseline options & clear selection only on manual human edits.
    effective_options = (
        preserve_decision_options
        if preserve_decision_options and updated_doc["aiAnalysisResult"]["status"] != "failed"
        else analysis["decisionOptions"]
    )
    effective_selected_opt = (
        payload.get("selectedOptionId", "")
        if preserve_decision_options is not None
        else ""
    )

    pkg = store.save_approval_package(
        {
            "quotationId": erp_id,
            "approvalMode": analysis["approvalMode"],
            "requireManagerApproval": policy["requireManagerApproval"],
            "stage": updated_doc["status"],
            "aiOriginal": ai_original,
            "humanDiff": human_diff,
            "advisory": analysis["advisory"],
            "decisionOptions": effective_options,
            "selectedOptionId": effective_selected_opt,
            "submittedBy": "",
            "submittedAt": "",
            "confirmedBy": "",
            "confirmedAt": "",
            "rejectReason": updated_doc.get("rejectReason", ""),
            "exportPdfPath": str(pdf_path),
        }
    )
    return _compose_quotation_response(saved=saved, pkg=pkg, erp_mode=erp.mode_name)


def apply_decision_option_flow(
    *,
    quotation_id: str,
    approval_mode: int | None,
    selected_option_id: str | None,
    operator: str,
    role: str,
    erp: ErpAdapter,
    store: AgentStore,
    export_dir: Path,
) -> dict[str, Any]:
    existing = store.get_quotation_record(quotation_id)
    if existing is None:
        raise ErpAdapterError(404, "NOT_FOUND", f"找不到报价记录：{quotation_id}")
    erp_id = existing["erpQuotationId"]
    pkg = store.get_approval_package(erp_id)
    if pkg is None:
        raise ErpAdapterError(404, "NOT_FOUND", "找不到审批分析包。")

    doc = existing["payload"]
    frozen_options = copy.deepcopy(pkg.get("decisionOptions") or [])
    target_mode = approval_mode if approval_mode in (1, 2, 3) else pkg["approvalMode"]

    # Pure display-mode switch (1/2/3) without choosing a decision option:
    # never mutate lines, bump revision, or re-discount frozen decisionOptions!
    if not selected_option_id:
        analysis = build_approval_analysis(doc, requested_mode=target_mode)
        doc["approvalMode"] = analysis["approvalMode"]
        eff_options = frozen_options if frozen_options else analysis["decisionOptions"]
        pkg = store.save_approval_package(
            {
                **pkg,
                "approvalMode": analysis["approvalMode"],
                "advisory": analysis["advisory"],
                "decisionOptions": eff_options,
            }
        )
        saved = store.save_quotation_record({**existing, "approvalMode": analysis["approvalMode"], "payload": doc})
        return _compose_quotation_response(saved=saved, pkg=pkg, erp_mode=erp.mode_name)

    if doc["status"] != "draft":
        raise ErpAdapterError(409, "DRAFT_LOCKED", "待经理审批状态已锁定单据内容；如需套用决策方案改价/改量，请先退回草稿。")

    # Idempotent guard: clicking the already-applied option in the same mode does nothing
    if selected_option_id == pkg.get("selectedOptionId") and target_mode == pkg.get("approvalMode"):
        return _compose_quotation_response(saved=existing, pkg=pkg, erp_mode=erp.mode_name)

    option = next((o for o in frozen_options if o["id"] == selected_option_id), None)
    if not option:
        raise ErpAdapterError(422, "OPTION_NOT_FOUND", f"未找到决策方案：{selected_option_id}")

    new_lines = copy.deepcopy(doc["lines"])
    overrides_by_no = {ov.get("lineNo") or i: ov for i, ov in enumerate(option.get("lineOverrides") or [], 1)}
    for i, ln in enumerate(new_lines, 1):
        ov = overrides_by_no.get(ln.get("lineNo") or i)
        if ov:
            ln["quantity"] = ov["quantity"]
            ln["uom"] = ov["uom"]
            ln["rate"] = ov["rate"]
            if ov.get("priceSource"):
                ln["priceSource"] = ov["priceSource"]
            if "remark" in ov:
                ln["remark"] = ov["remark"]

    return update_quotation_draft_flow(
        quotation_id=erp_id,
        payload={
            "customerId": doc["customerId"],
            "transactionDate": doc["transactionDate"],
            "validTill": doc.get("validTill", ""),
            "remarks": doc.get("remarks", ""),
            "approvalMode": target_mode,
            "selectedOptionId": selected_option_id,
            "lines": new_lines,
        },
        operator=operator,
        role=role,
        erp=erp,
        store=store,
        export_dir=export_dir,
        preserve_decision_options=frozen_options,
    )


def submit_quotation_for_manager_flow(
    *,
    quotation_id: str,
    submit_note: str,
    operator: str,
    role: str,
    erp: ErpAdapter,
    store: AgentStore,
    export_dir: Path,
) -> dict[str, Any]:
    existing = store.get_quotation_record(quotation_id)
    if existing is None:
        raise ErpAdapterError(404, "NOT_FOUND", f"找不到报价记录：{quotation_id}")
    erp_id = existing["erpQuotationId"]
    prev_pkg = store.get_approval_package(erp_id)

    submitted_doc = erp.submit_quotation_for_manager(
        operator=operator,
        role=role,
        quotation_id=erp_id,
        submit_note=submit_note,
    )
    submitted_doc["approvalMode"] = prev_pkg["approvalMode"] if prev_pkg else existing["approvalMode"]
    xlsx_path, pdf_path = _render_all_templates(submitted_doc, export_dir)

    aliases_written = _persist_aliases_from_lines(
        customer_id=submitted_doc["customerId"],
        lines=submitted_doc["lines"],
        operator=operator,
        store=store,
    )
    analysis = build_approval_analysis(submitted_doc, requested_mode=submitted_doc["approvalMode"])
    ai_original = prev_pkg["aiOriginal"] if prev_pkg else copy.deepcopy(submitted_doc)
    human_diff = compute_human_diff(ai_original, submitted_doc)
    policy = store.get_approval_policy()

    saved = store.save_quotation_record(
        {
            **existing,
            "status": submitted_doc["status"],
            "payload": submitted_doc,
            "exportXlsxPath": str(xlsx_path),
        }
    )
    pkg = store.save_approval_package(
        {
            "quotationId": erp_id,
            "approvalMode": submitted_doc["approvalMode"],
            "requireManagerApproval": policy["requireManagerApproval"],
            "stage": submitted_doc["status"],
            "aiOriginal": ai_original,
            "humanDiff": human_diff,
            "advisory": analysis["advisory"],
            "decisionOptions": (prev_pkg.get("decisionOptions") if prev_pkg and prev_pkg.get("decisionOptions") else analysis["decisionOptions"]),
            "selectedOptionId": prev_pkg.get("selectedOptionId", "") if prev_pkg else "",
            "submittedBy": operator,
            "submittedAt": utc_now_iso(),
            "confirmedBy": "",
            "confirmedAt": "",
            "rejectReason": "",
            "exportPdfPath": str(pdf_path),
        }
    )
    store.record_audit(
        operator=operator,
        role=role,
        action="submit_quotation_for_manager",
        target_type="Quotation",
        target_id=erp_id,
        status="OK",
        detail={"submitNote": submit_note, "diffCount": len(human_diff), "aliasesWritten": aliases_written},
    )
    return _compose_quotation_response(saved=saved, pkg=pkg, erp_mode=erp.mode_name)


def reject_quotation_to_draft_flow(
    *,
    quotation_id: str,
    reason: str,
    operator: str,
    role: str,
    erp: ErpAdapter,
    store: AgentStore,
    export_dir: Path,
) -> dict[str, Any]:
    existing = store.get_quotation_record(quotation_id)
    if existing is None:
        raise ErpAdapterError(404, "NOT_FOUND", f"找不到报价记录：{quotation_id}")
    erp_id = existing["erpQuotationId"]
    prev_pkg = store.get_approval_package(erp_id)

    reopened_doc = erp.reject_quotation_to_draft(
        operator=operator,
        role=role,
        quotation_id=erp_id,
        reason=reason,
    )
    reopened_doc["approvalMode"] = prev_pkg["approvalMode"] if prev_pkg else existing["approvalMode"]
    xlsx_path, pdf_path = _render_all_templates(reopened_doc, export_dir)

    saved = store.save_quotation_record(
        {
            **existing,
            "status": reopened_doc["status"],
            "payload": reopened_doc,
            "exportXlsxPath": str(xlsx_path),
        }
    )
    pkg = store.save_approval_package(
        {
            **(prev_pkg or {"quotationId": erp_id, "aiOriginal": reopened_doc}),
            "stage": reopened_doc["status"],
            "rejectReason": reopened_doc.get("rejectReason", reason),
            "exportPdfPath": str(pdf_path),
        }
    )
    store.record_audit(
        operator=operator,
        role=role,
        action="reject_quotation_to_draft",
        target_type="Quotation",
        target_id=erp_id,
        status="OK",
        detail={"reason": reopened_doc.get("rejectReason", reason)},
    )
    return _compose_quotation_response(saved=saved, pkg=pkg, erp_mode=erp.mode_name)


def confirm_quotation_mode1_flow(
    *,
    quotation_id: str,
    operator: str,
    role: str,
    confirm_note: str,
    erp: ErpAdapter,
    store: AgentStore,
    export_dir: Path,
    require_submitted_stage: bool = False,
) -> dict[str, Any]:
    existing = store.get_quotation_record(quotation_id)
    if existing is None:
        raise ErpAdapterError(404, "NOT_FOUND", f"找不到报价记录：{quotation_id}")

    erp_id = existing["erpQuotationId"]
    prev_pkg = store.get_approval_package(erp_id)
    policy = store.get_approval_policy()
    require_mgr = bool(policy["requireManagerApproval"])

    if require_mgr and require_submitted_stage and existing["status"] != "pending_manager":
        raise ErpAdapterError(
            409,
            "SUBMIT_REQUIRED_FIRST",
            "当前策略要求先由经办人核对并点击「提交经理审批」，再由经理复核确认。",
        )

    confirmed_doc = erp.confirm_quotation(
        operator=operator,
        role=role,
        quotation_id=erp_id,
        require_manager_approval=require_mgr,
        confirm_note=confirm_note,
    )
    confirmed_doc["approvalMode"] = prev_pkg["approvalMode"] if prev_pkg else existing["approvalMode"]

    xlsx_path, pdf_path = _render_all_templates(confirmed_doc, export_dir)
    aliases_written = _persist_aliases_from_lines(
        customer_id=confirmed_doc["customerId"],
        lines=confirmed_doc["lines"],
        operator=operator,
        store=store,
    )

    confirmed_at = utc_now_iso()
    saved = store.save_quotation_record(
        {
            "id": existing["id"],
            "erpQuotationId": erp_id,
            "customerId": confirmed_doc["customerId"],
            "customerName": confirmed_doc["customerName"],
            "priceList": confirmed_doc.get("priceList", ""),
            "approvalMode": confirmed_doc["approvalMode"],
            "status": confirmed_doc["status"],
            "parseMode": existing["parseMode"],
            "sourceMessage": existing["sourceMessage"],
            "payload": confirmed_doc,
            "exportXlsxPath": str(xlsx_path),
            "createdBy": existing["createdBy"],
            "confirmedBy": operator,
            "confirmedAt": confirmed_at,
        }
    )
    pkg = store.save_approval_package(
        {
            **(prev_pkg or {"quotationId": erp_id, "aiOriginal": confirmed_doc}),
            "requireManagerApproval": require_mgr,
            "stage": confirmed_doc["status"],
            "confirmedBy": operator,
            "confirmedAt": confirmed_at,
            "exportPdfPath": str(pdf_path),
        }
    )
    store.record_audit(
        operator=operator,
        role=role,
        action="confirm_quotation",
        target_type="Quotation",
        target_id=erp_id,
        status="OK",
        detail={
            "recordId": existing["id"],
            "approvalMode": confirmed_doc["approvalMode"],
            "requireManagerApproval": require_mgr,
            "selectedOptionId": pkg.get("selectedOptionId", ""),
            "aliasesWritten": aliases_written,
            "confirmNote": confirm_note,
        },
    )
    res = _compose_quotation_response(saved=saved, pkg=pkg, erp_mode=erp.mode_name)
    res["status"] = updated_status = saved["status"]
    assert updated_status == confirmed_doc["status"]
    return res


def get_quotation_detail_flow(
    *,
    quotation_id: str,
    erp: ErpAdapter,
    store: AgentStore,
    operator: str | None = None,
    role: str | None = None,
) -> dict[str, Any]:
    existing = store.get_quotation_record(quotation_id)
    if existing is None:
        raise ErpAdapterError(404, "NOT_FOUND", f"找不到报价记录：{quotation_id}")
    erp_id = existing["erpQuotationId"]
    pkg = store.get_approval_package(erp_id)

    # Sync live ERP status on readback (especially cancelled / expired quotations).
    actor = get_current_actor_context() or {}
    eff_operator = operator or actor.get("operator") or existing.get("createdBy") or "sales"
    eff_role = role or actor.get("role") or "R1销售经办"
    live_doc = None
    try:
        live_doc = validate_quotation_readback(
            erp.get_quotation(operator=eff_operator, role=eff_role, quotation_id=erp_id), erp_id
        )
    except ErpAdapterError as exc:
        if exc.status_code in (401, 403) or exc.code in (
            "UNAUTHORIZED",
            "FORBIDDEN",
            "SESSION_REQUIRED",
            "CSRF_REQUIRED",
            "PERMISSION_DENIED",
        ):
            raise
    except (ConnectionError, TimeoutError):
        pass

    updated = None
    if live_doc is not None:
        fields = {key: live_doc[key] for key in (
            "docstatus", "status", "erpStatus", "validTill", "isCancelled", "isExpired", "isEffective"
        )}
        fields["warning"] = live_doc.get("warning") or ""
        # Do not advance the editable document revision without refreshing its business lines.
        fields["erpStatusVersion"] = (
            live_doc.get("revision") or live_doc.get("version") or live_doc.get("modified")
        )
        updated = store.sync_quotation_status_fields(
            existing["id"], fields, sync_status=fields["status"], expected_payload=existing["payload"],
            expected_status=existing["status"], expected_stage=pkg.get("stage") if pkg else None,
        )
    if updated is None:
        # A malformed, stale or unavailable response cannot certify the current cached revision.
        existing = copy.deepcopy(store.get_quotation_record(erp_id) or existing)
        existing["payload"].update(
            erpSyncStatus="unreachable", isEffective=False, warning=UNREACHABLE_QUOTATION_WARNING
        )
    else:
        existing = updated
        existing["payload"]["erpSyncStatus"] = "synced"
    pkg = store.get_approval_package(erp_id)

    if pkg is None:
        analysis = build_approval_analysis(existing["payload"], requested_mode=existing["approvalMode"])
        pkg = {
            "quotationId": erp_id,
            "approvalMode": existing["approvalMode"],
            "requireManagerApproval": store.get_approval_policy()["requireManagerApproval"],
            "stage": existing["status"],
            "aiOriginal": existing["payload"],
            "humanDiff": [],
            "advisory": analysis["advisory"],
            "decisionOptions": analysis["decisionOptions"],
            "selectedOptionId": "",
            "submittedBy": existing["payload"].get("submittedBy", ""),
            "submittedAt": "",
            "confirmedBy": existing.get("confirmedBy", ""),
            "confirmedAt": existing.get("confirmedAt", ""),
            "rejectReason": existing["payload"].get("rejectReason", ""),
        }
    return _compose_quotation_response(saved=existing, pkg=pkg, erp_mode=erp.mode_name)


def run_inquiry_file_upload_flow(
    *,
    filename: str,
    content: bytes,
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
    requested_approval_mode: int | None = None,
) -> dict[str, Any]:
    parsed = parse_inquiry_file(filename, content)
    items = parsed.get("items") or []
    if not items:
        raise ErpAdapterError(422, "EMPTY_INQUIRY_FILE", f"文件 {filename} 未解析出有效商品行，请检查表头或格式。")
    return run_quotation_walking_skeleton(
        message=message or f"上传询价文件 {filename}",
        operator=operator,
        role=role,
        idempotency_key=idempotency_key,
        erp=erp,
        store=store,
        vault=vault,
        gateway=gateway,
        export_dir=export_dir,
        customer_id_override=customer_id_override,
        requested_approval_mode=requested_approval_mode,
        file_items=items,
        file_source_label=f"文件:{filename}",
    )
