"""Batch 3 Sales Order & Purchase Order workflows: multi-format/English PO ingestion, bilingual fixed output, 3-mode 2-stage approval, and Customer Amendment Diff with shipped-qty locks."""

from __future__ import annotations

import copy
import json
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

from ..erp.port import ErpAdapter, ErpAdapterError
from ..ingestion.order_parser import parse_customer_order_file
from ..llm.gateway import BYOKGateway, LLMGatewayError, parse_json_object_from_text
from ..matching.sku_matcher import match_inquiry_item
from ..security import SecretVault
from ..storage import AgentStore, utc_now_iso
from ..templates.order_templates import render_order_pdf, render_order_xlsx
from .approval_engine import (
    MODE_LABELS, build_approval_analysis, compute_human_diff, draft_results, finish_draft, start_draft,
)
from .quotation_flow import _extract_clauses_locally, _find_customer_from_text, _persist_aliases_from_lines


def _render_order_templates(order_doc: dict[str, Any], export_dir: Path) -> tuple[Path, Path]:
    oid = order_doc["id"]
    xlsx_path = export_dir / f"{oid}.xlsx"
    pdf_path = export_dir / f"{oid}.pdf"
    render_order_xlsx(order_doc, xlsx_path)
    render_order_pdf(order_doc, pdf_path)
    return xlsx_path, pdf_path


def _extract_order_via_llm(
    *,
    raw_text: str,
    order_type: str,
    options: dict[str, Any],
    provider: dict[str, Any],
    vault: SecretVault,
    gateway: BYOKGateway,
) -> tuple[dict[str, Any], dict[str, Any]]:
    partners = [{"id": p["id"], "label": p["label"], "aliases": p.get("aliases", [])} for p in (options.get("partners") or [])]
    products = [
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
    role_desc = "客户采购单转固定中英对照销售单" if order_type == "sales_order" else "采购需求转采购订单"
    system_prompt = (
        f"你是五金贸易 ERP 的{role_desc}结构化解析助手。"
        "你只负责从英文/中文订单文本中提取往来单位ID、外部单号、币种及商品明细（productId/rawText、quantity、uom、rate、englishRequirement），严禁自行编造不存在的库存编码或计算合计。"
        '只输出严格合法的 JSON：{"partnerId":"...","externalPoNo":"","currency":"CNY","items":[{"productId":"","rawText":"...","quantity":"10","uom":"","rate":null,"englishRequirement":""}]}'
    )
    user_prompt = json.dumps(
        {
            "orderText": raw_text[:3500],
            "availablePartners": partners,
            "availableProducts": products,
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
        max_tokens=900,
    )
    parsed = parse_json_object_from_text(resp["text"])
    if not isinstance(parsed, dict) or not isinstance(parsed.get("items"), list):
        raise LLMGatewayError("模型返回的订单 JSON 缺少 items。")
    return parsed, {
        "providerId": provider["id"],
        "providerName": provider["name"],
        "protocol": provider["protocol"],
        "modelId": provider["modelId"],
        "latencyMs": resp["latencyMs"],
    }


def _compose_order_response(
    *,
    saved: dict[str, Any],
    pkg: dict[str, Any],
    erp_mode: str,
    llm_meta: dict[str, Any] | None = None,
    fallback_notice: str = "",
    unmatched_items: list[dict[str, Any]] | None = None,
    suggested_profile: dict[str, Any] | None = None,
    assistant_reply: str = "",
) -> dict[str, Any]:
    doc = saved["payload"]
    oid = saved["erpOrderId"]
    mode = int(pkg.get("approvalMode", 2))
    return {
        **draft_results(doc, pkg),
        "recordId": saved["id"],
        "orderType": saved["orderType"],
        "erpOrderId": oid,
        "erpMode": erp_mode,
        "parseMode": saved["parseMode"],
        "profileId": saved.get("profileId", ""),
        "suggestedProfile": suggested_profile,
        "sourceFilename": saved.get("sourceFilename", ""),
        "sourceAttachmentUrl": f"/api/v1/orders/{oid}/source-attachment" if saved.get("sourceAttachmentPath") else "",
        "llmMeta": llm_meta or {},
        "fallbackNotice": fallback_notice,
        "approvalMode": mode,
        "approvalModeLabel": MODE_LABELS.get(mode, MODE_LABELS[2]),
        "requireManagerApproval": bool(pkg.get("requireManagerApproval", True)),
        "stage": pkg.get("stage", doc.get("status", "draft")),
        "humanDiff": pkg.get("humanDiff") or [],
        "advisory": pkg.get("advisory") or {},
        "decisionOptions": pkg.get("decisionOptions") or [],
        "selectedOptionId": pkg.get("selectedOptionId") or "",
        "submittedBy": pkg.get("submittedBy") or "",
        "submittedAt": pkg.get("submittedAt") or "",
        "confirmedBy": pkg.get("confirmedBy") or "",
        "confirmedAt": pkg.get("confirmedAt") or "",
        "rejectReason": pkg.get("rejectReason") or doc.get("rejectReason") or "",
        "amendmentHistory": pkg.get("amendmentHistory") or [],
        "unmatchedItems": unmatched_items or [],
        "assistantReply": assistant_reply,
        "order": doc,
        "exportUrl": f"/api/v1/orders/{oid}/export.xlsx",
        "exportPdfUrl": f"/api/v1/orders/{oid}/export.pdf",
    }


def create_order_flow(
    *,
    order_type: str,
    message: str,
    operator: str,
    role: str,
    idempotency_key: str,
    erp: ErpAdapter,
    store: AgentStore,
    vault: SecretVault,
    gateway: BYOKGateway,
    export_dir: Path,
    attachments_dir: Path,
    partner_id_override: str | None = None,
    requested_approval_mode: int | None = None,
    external_po_no_override: str = "",
    transaction_date_override: str = "",
    file_name: str = "",
    file_bytes: bytes | None = None,
) -> dict[str, Any]:
    if order_type not in ("sales_order", "purchase_order"):
        raise ErpAdapterError(400, "INVALID_ORDER_TYPE", "orderType 必须为 sales_order 或 purchase_order。")
    if not message.strip() and not file_bytes:
        raise ErpAdapterError(422, "EMPTY_INPUT", "请输入订单内容或上传多格式/英文客户采购单文件。")

    options = erp.get_order_options(operator=operator, role=role, order_type=order_type)
    partners = options.get("partners") or []
    products = options.get("products") or []
    valid_partner_ids = {p["id"] for p in partners}
    valid_product_ids = {p["id"] for p in products}

    # Resolve partner early so customer-specific profiles can be loaded first
    partner_id = partner_id_override if (partner_id_override and partner_id_override in valid_partner_ids) else ""
    if not partner_id:
        found = _find_customer_from_text(message, partners)
        partner_id = found["id"] if found else ""

    profiles = store.list_order_profiles(customer_id=partner_id) if (order_type == "sales_order" and partner_id) else store.list_order_profiles() if order_type == "sales_order" else []

    parse_mode = "rule_fallback"
    matched_profile_id = ""
    suggested_profile: dict[str, Any] | None = None
    external_po_no = external_po_no_override.strip()
    currency = "CNY"
    delivery_date = options["defaults"].get("deliveryDate", "")
    raw_items: list[dict[str, Any]] = []
    llm_meta: dict[str, Any] = {}
    fallback_notice = ""
    saved_attachment_path = ""

    if file_bytes is not None and file_name:
        attachments_dir.mkdir(parents=True, exist_ok=True)
        safe_name = f"{uuid.uuid4().hex[:8]}_{Path(file_name).name}"
        att_path = attachments_dir / safe_name
        att_path.write_bytes(file_bytes)
        saved_attachment_path = str(att_path)

        parsed = parse_customer_order_file(filename=file_name, content=file_bytes, profiles=profiles)
        parse_mode = parsed["parseMode"]
        matched_profile_id = parsed["matchedProfileId"]
        suggested_profile = parsed["suggestedProfile"]
        if not external_po_no and parsed.get("externalPoNo"):
            external_po_no = parsed["externalPoNo"]
        if parsed.get("currency"):
            currency = parsed["currency"]
        if parsed.get("deliveryDate"):
            delivery_date = parsed["deliveryDate"]
        raw_items = parsed.get("items") or []

        # Also try inferring partner from file content if not overridden
        if not partner_id_override and parsed.get("rawTextPreview"):
            hint_partner = _find_customer_from_text(f"{message}\n{parsed['rawTextPreview']}", partners)
            if hint_partner:
                partner_id = hint_partner["id"]

        # If deterministic parser got 0 rows on a freeform file & BYOK model exists, try LLM fallback
        if not raw_items and parsed.get("rawTextPreview"):
            active_provider = store.get_active_provider()
            if active_provider is not None:
                try:
                    llm_res, llm_meta = _extract_order_via_llm(
                        raw_text=parsed["rawTextPreview"],
                        order_type=order_type,
                        options=options,
                        provider=active_provider,
                        vault=vault,
                        gateway=gateway,
                    )
                    raw_items = llm_res.get("items") or []
                    if raw_items:
                        parse_mode = "llm_byok"
                    if not external_po_no and llm_res.get("externalPoNo"):
                        external_po_no = str(llm_res["externalPoNo"])
                except (LLMGatewayError, ValueError, KeyError) as exc:
                    fallback_notice = f"模型提取未成功（{exc}），已回退规则解析。"
    else:
        # Chat or pasted email body
        active_provider = store.get_active_provider()
        if active_provider is not None:
            try:
                llm_res, llm_meta = _extract_order_via_llm(
                    raw_text=message,
                    order_type=order_type,
                    options=options,
                    provider=active_provider,
                    vault=vault,
                    gateway=gateway,
                )
                if llm_res.get("items"):
                    raw_items = llm_res["items"]
                    parse_mode = "llm_byok"
                if not partner_id_override and str(llm_res.get("partnerId") or "") in valid_partner_ids:
                    partner_id = str(llm_res["partnerId"])
                if not external_po_no and llm_res.get("externalPoNo"):
                    external_po_no = str(llm_res["externalPoNo"])
            except (LLMGatewayError, ValueError, KeyError) as exc:
                fallback_notice = f"已配置模型调用未成功（{exc}），已自动回退本地多格式解析器。"

        if not raw_items:
            # Try structured email/text order parser first, then natural-language clause parser
            parsed_txt = parse_customer_order_file(filename="email.txt", content=message.encode("utf-8"), profiles=profiles)
            if parsed_txt.get("items"):
                raw_items = parsed_txt["items"]
                parse_mode = parsed_txt["parseMode"]
                if not external_po_no and parsed_txt.get("externalPoNo"):
                    external_po_no = parsed_txt["externalPoNo"]
            else:
                raw_items = _extract_clauses_locally(message)
                parse_mode = "local_rule_fallback"

    if not partner_id or partner_id not in valid_partner_ids:
        raise ErpAdapterError(422, "PARTNER_NOT_RESOLVED", "未能识别有效客户或供应商，请明确选择往来单位。")

    matched_lines: list[dict[str, Any]] = []
    unmatched_items: list[dict[str, Any]] = []

    for entry in raw_items:
        pre_pid = str(entry.get("productId") or "")
        raw_text = str(entry.get("rawText") or pre_pid or "").strip()
        qty = str(entry.get("quantity") or "1")
        uom = str(entry.get("uom") or "").strip()
        rate = entry.get("rate")
        eng_req = str(entry.get("englishRequirement") or "").strip()
        remark = str(entry.get("remark") or "").strip()

        if pre_pid and pre_pid in valid_product_ids:
            pid = pre_pid
            conf = 0.95
            msrc = "llm_byok"
            mreason = "BYOK 模型直接命中库存编码"
            cands = [{"productId": pre_pid, "confidence": 0.95, "source": "llm_byok", "reason": mreason}]
            needs_review = False
        else:
            mres = match_inquiry_item(
                raw_text=raw_text,
                customer_id=partner_id if order_type == "sales_order" else "",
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
            pid = mres["selected"]["productId"]
            conf = mres["selected"]["confidence"]
            msrc = mres["selected"]["source"]
            mreason = mres["selected"]["reason"]
            cands = mres["candidates"]
            needs_review = bool(mres["needsReview"])
            if not uom and mres.get("suggestedUom"):
                uom = mres["suggestedUom"]

        line_payload: dict[str, Any] = {
            "productId": pid,
            "quantity": qty,
            "uom": uom,
            "rawText": raw_text,
            "englishRequirement": eng_req,
            "matchConfidence": conf,
            "matchSource": msrc,
            "matchReason": mreason,
            "matchCandidates": cands,
            "needsReview": needs_review,
            "remark": remark,
        }
        if rate is not None and str(rate).strip() != "":
            line_payload["rate"] = str(rate)
            line_payload["priceSource"] = "客户原单单价" if order_type == "sales_order" else "采购单指定单价"
        matched_lines.append(line_payload)

    if not matched_lines:
        raise ErpAdapterError(
            422,
            "NO_MATCHED_ORDER_LINES",
            f"未能将订单行匹配到现有库存商品（未建档 {len(unmatched_items)} 项），请先快捷建品或核对商品描述。",
        )

    order_payload = {
        "companyId": options["defaults"]["companyId"],
        "partnerId": partner_id,
        "externalPoNo": external_po_no,
        "transactionDate": transaction_date_override.strip() or options["defaults"]["transactionDate"],
        "deliveryDate": delivery_date,
        "currency": currency,
        "lines": matched_lines,
    }
    erp_doc = erp.create_order_draft(
        operator=operator,
        role=role,
        order_type=order_type,
        idempotency_key=idempotency_key,
        payload=order_payload,
    )

    erp_doc = start_draft(erp_doc, order_type)
    existing_rec = store.get_order_record(erp_doc["id"])
    rec_id = existing_rec["id"] if existing_rec else f"AO-{uuid.uuid4().hex[:10].upper()}"
    saved = store.save_order_record(
        {
            "id": rec_id,
            "orderType": order_type,
            "erpOrderId": erp_doc["id"],
            "partnerId": erp_doc["partnerId"],
            "partnerName": erp_doc["partnerName"],
            "externalPoNo": erp_doc.get("externalPoNo", ""),
            "currency": erp_doc.get("currency", "CNY"),
            "approvalMode": 1,
            "status": erp_doc["status"],
            "parseMode": parse_mode,
            "profileId": matched_profile_id,
            "sourceFilename": file_name,
            "sourceAttachmentPath": saved_attachment_path,
            "sourceMessage": message,
            "payload": erp_doc,
            "exportXlsxPath": "",
            "exportPdfPath": "",
            "createdBy": operator,
        }
    )

    store.record_audit(
        operator=operator,
        role=role,
        action=f"create_{order_type}_draft",
        target_type="SalesOrder" if order_type == "sales_order" else "PurchaseOrder",
        target_id=erp_doc["id"],
        status="OK",
        detail={
            "draftSaveResult": erp_doc["draftSaveResult"],
            "parseMode": parse_mode,
            "profileId": matched_profile_id,
            "externalPoNo": external_po_no,
            "lineCount": len(erp_doc["lines"]),
            "unmatchedCount": len(unmatched_items),
            "grandTotal": erp_doc["grandTotal"],
        },
    )

    analysis, xlsx_path, pdf_path = finish_draft(
        erp_doc, analyze=build_approval_analysis, render=_render_order_templates, export_dir=export_dir,
        requested_mode=requested_approval_mode, unmatched_count=len(unmatched_items),
        products=products, matches=matched_lines,
    )
    saved = store.save_order_record({**saved, "payload": erp_doc, "approvalMode": analysis["approvalMode"],
                                      "exportXlsxPath": xlsx_path, "exportPdfPath": pdf_path})
    policy = store.get_approval_policy()
    existing_pkg = store.get_order_approval_package(erp_doc["id"])
    ai_original = existing_pkg["aiOriginal"] if existing_pkg else copy.deepcopy(erp_doc)
    pkg = store.save_order_approval_package(
        {
            "orderId": erp_doc["id"],
            "orderType": order_type,
            "approvalMode": analysis["approvalMode"],
            "requireManagerApproval": policy["requireManagerApproval"],
            "stage": erp_doc["status"],
            "aiOriginal": ai_original,
            "humanDiff": compute_human_diff(ai_original, erp_doc),
            "advisory": analysis["advisory"],
            "decisionOptions": analysis["decisionOptions"],
            "selectedOptionId": "",
            "amendmentHistory": existing_pkg.get("amendmentHistory", []) if existing_pkg else [],
        }
    )

    kind_cn = "固定中英对照销售单" if order_type == "sales_order" else "采购订单"
    reply = (
        f"已生成{kind_cn}草稿 `{erp_doc['id']}`（{erp_doc['partnerName']}，外部单号：{external_po_no or '无'}），"
        f"共匹配 {len(erp_doc['lines'])} 项库存商品，合计 **¥{erp_doc['grandTotal']}**。"
        f"\n解析方式：`{parse_mode}`"
        + (f"（命中客户模板 `{matched_profile_id}`）" if matched_profile_id else "")
        + f"；审批方式：**{analysis['approvalModeLabel']}**。"
    )
    if unmatched_items:
        reply += f"\n另有 {len(unmatched_items)} 项未建档商品未静默丢弃，可在右侧一键快捷建品补入。"

    return _compose_order_response(
        saved=saved,
        pkg=pkg,
        erp_mode=erp.mode_name,
        llm_meta=llm_meta,
        fallback_notice=fallback_notice,
        unmatched_items=unmatched_items,
        suggested_profile=suggested_profile,
        assistant_reply=reply,
    )


def update_order_draft_flow(
    *,
    order_id: str,
    payload: dict[str, Any],
    operator: str,
    role: str,
    erp: ErpAdapter,
    store: AgentStore,
    export_dir: Path,
) -> dict[str, Any]:
    existing = store.get_order_record(order_id)
    if not existing:
        raise ErpAdapterError(404, "NOT_FOUND", f"找不到订单记录：{order_id}")
    erp_id = existing["erpOrderId"]
    prev_pkg = store.get_order_approval_package(erp_id)

    updated_doc = erp.update_order_draft(operator=operator, role=role, order_id=erp_id, payload=payload)
    updated_doc = start_draft(updated_doc, existing["orderType"])
    req_mode = payload.get("approvalMode")
    if req_mode not in (1, 2, 3):
        req_mode = prev_pkg["approvalMode"] if prev_pkg else existing["approvalMode"]

    if updated_doc["orderType"] == "sales_order":
        _persist_aliases_from_lines(
            customer_id=updated_doc["partnerId"],
            lines=updated_doc["lines"],
            operator=operator,
            store=store,
        )

    ai_original = prev_pkg["aiOriginal"] if prev_pkg else copy.deepcopy(existing["payload"])
    human_diff = compute_human_diff(ai_original, updated_doc)
    policy = store.get_approval_policy()

    saved = store.save_order_record(
        {
            **existing,
            "partnerId": updated_doc["partnerId"],
            "partnerName": updated_doc["partnerName"],
            "externalPoNo": updated_doc.get("externalPoNo", ""),
            "approvalMode": 1,
            "status": updated_doc["status"],
            "payload": updated_doc,
            "exportXlsxPath": "",
            "exportPdfPath": "",
        }
    )
    store.record_audit(
        operator=operator,
        role=role,
        action=f"update_{updated_doc['orderType']}_draft",
        target_type="SalesOrder" if updated_doc["orderType"] == "sales_order" else "PurchaseOrder",
        target_id=erp_id,
        status="OK",
        detail={"draftSaveResult": updated_doc["draftSaveResult"], "revision": updated_doc.get("revision"),
                "diffCount": len(human_diff), "grandTotal": updated_doc["grandTotal"]},
    )
    analysis, xlsx_path, pdf_path = finish_draft(
        updated_doc, analyze=build_approval_analysis, render=_render_order_templates, export_dir=export_dir,
        requested_mode=req_mode,
    )
    saved = store.save_order_record({**saved, "payload": updated_doc, "approvalMode": analysis["approvalMode"],
                                      "exportXlsxPath": xlsx_path, "exportPdfPath": pdf_path})
    pkg = store.save_order_approval_package(
        {
            "orderId": erp_id,
            "orderType": updated_doc["orderType"],
            "approvalMode": analysis["approvalMode"],
            "requireManagerApproval": policy["requireManagerApproval"],
            "stage": updated_doc["status"],
            "aiOriginal": ai_original,
            "humanDiff": human_diff,
            "advisory": analysis["advisory"],
            "decisionOptions": analysis["decisionOptions"],
            "selectedOptionId": payload.get("selectedOptionId", prev_pkg.get("selectedOptionId", "") if prev_pkg else ""),
            "amendmentHistory": prev_pkg.get("amendmentHistory", []) if prev_pkg else [],
        }
    )
    return _compose_order_response(saved=saved, pkg=pkg, erp_mode=erp.mode_name)


def submit_order_flow(
    *,
    order_id: str,
    submit_note: str,
    operator: str,
    role: str,
    erp: ErpAdapter,
    store: AgentStore,
    export_dir: Path,
) -> dict[str, Any]:
    existing = store.get_order_record(order_id)
    if not existing:
        raise ErpAdapterError(404, "NOT_FOUND", f"找不到订单记录：{order_id}")
    erp_id = existing["erpOrderId"]
    prev_pkg = store.get_order_approval_package(erp_id)
    doc = erp.submit_order_for_manager(operator=operator, role=role, order_id=erp_id, submit_note=submit_note)
    doc["approvalMode"] = prev_pkg["approvalMode"] if prev_pkg else existing["approvalMode"]
    xlsx_path, pdf_path = _render_order_templates(doc, export_dir)
    if doc["orderType"] == "sales_order":
        _persist_aliases_from_lines(customer_id=doc["partnerId"], lines=doc["lines"], operator=operator, store=store)
    saved = store.save_order_record(
        {**existing, "status": doc["status"], "submittedBy": operator, "payload": doc, "exportXlsxPath": str(xlsx_path), "exportPdfPath": str(pdf_path)}
    )
    pkg = store.save_order_approval_package(
        {
            **(prev_pkg or {"orderId": erp_id, "orderType": doc["orderType"], "aiOriginal": doc}),
            "stage": doc["status"],
            "submittedBy": operator,
            "submittedAt": utc_now_iso(),
            "rejectReason": "",
        }
    )
    store.record_audit(operator=operator, role=role, action="submit_order_for_manager", target_type=doc["orderType"], target_id=erp_id, status="OK", detail={"submitNote": submit_note})
    return _compose_order_response(saved=saved, pkg=pkg, erp_mode=erp.mode_name)


def reject_order_flow(
    *,
    order_id: str,
    reason: str,
    operator: str,
    role: str,
    erp: ErpAdapter,
    store: AgentStore,
    export_dir: Path,
) -> dict[str, Any]:
    existing = store.get_order_record(order_id)
    if not existing:
        raise ErpAdapterError(404, "NOT_FOUND", f"找不到订单记录：{order_id}")
    erp_id = existing["erpOrderId"]
    prev_pkg = store.get_order_approval_package(erp_id)
    doc = erp.reject_order_to_draft(operator=operator, role=role, order_id=erp_id, reason=reason)
    doc["approvalMode"] = prev_pkg["approvalMode"] if prev_pkg else existing["approvalMode"]
    xlsx_path, pdf_path = _render_order_templates(doc, export_dir)
    saved = store.save_order_record(
        {**existing, "status": doc["status"], "payload": doc, "exportXlsxPath": str(xlsx_path), "exportPdfPath": str(pdf_path)}
    )
    pkg = store.save_order_approval_package(
        {**(prev_pkg or {"orderId": erp_id, "orderType": doc["orderType"], "aiOriginal": doc}), "stage": doc["status"], "rejectReason": doc.get("rejectReason", reason)}
    )
    store.record_audit(operator=operator, role=role, action="reject_order_to_draft", target_type=doc["orderType"], target_id=erp_id, status="OK", detail={"reason": reason})
    return _compose_order_response(saved=saved, pkg=pkg, erp_mode=erp.mode_name)


def confirm_order_flow(
    *,
    order_id: str,
    confirm_note: str,
    operator: str,
    role: str,
    erp: ErpAdapter,
    store: AgentStore,
    export_dir: Path,
    require_submitted_stage: bool = True,
) -> dict[str, Any]:
    existing = store.get_order_record(order_id)
    if not existing:
        raise ErpAdapterError(404, "NOT_FOUND", f"找不到订单记录：{order_id}")
    erp_id = existing["erpOrderId"]
    prev_pkg = store.get_order_approval_package(erp_id)
    policy = store.get_approval_policy()
    require_mgr = bool(policy["requireManagerApproval"])

    if require_mgr and require_submitted_stage and existing["status"] != "pending_manager":
        raise ErpAdapterError(409, "SUBMIT_REQUIRED_FIRST", "当前策略要求先由经办人核对提交经理，再由经理批准确认。")

    doc = erp.confirm_order(
        operator=operator,
        role=role,
        order_id=erp_id,
        require_manager_approval=require_mgr,
        confirm_note=confirm_note,
    )
    doc["approvalMode"] = prev_pkg["approvalMode"] if prev_pkg else existing["approvalMode"]
    xlsx_path, pdf_path = _render_order_templates(doc, export_dir)
    if doc["orderType"] == "sales_order":
        _persist_aliases_from_lines(customer_id=doc["partnerId"], lines=doc["lines"], operator=operator, store=store)
    now = utc_now_iso()
    saved = store.save_order_record(
        {
            **existing,
            "status": doc["status"],
            "confirmedBy": operator,
            "confirmedAt": now,
            "payload": doc,
            "exportXlsxPath": str(xlsx_path),
            "exportPdfPath": str(pdf_path),
        }
    )
    pkg = store.save_order_approval_package(
        {
            **(prev_pkg or {"orderId": erp_id, "orderType": doc["orderType"], "aiOriginal": doc}),
            "requireManagerApproval": require_mgr,
            "stage": doc["status"],
            "confirmedBy": operator,
            "confirmedAt": now,
        }
    )
    store.record_audit(operator=operator, role=role, action="confirm_order", target_type=doc["orderType"], target_id=erp_id, status="OK", detail={"confirmNote": confirm_note, "requireManagerApproval": require_mgr})
    return _compose_order_response(saved=saved, pkg=pkg, erp_mode=erp.mode_name)


def get_order_detail_flow(*, order_id: str, erp: ErpAdapter, store: AgentStore) -> dict[str, Any]:
    existing = store.get_order_record(order_id)
    if not existing:
        raise ErpAdapterError(404, "NOT_FOUND", f"找不到订单记录：{order_id}")
    pkg = store.get_order_approval_package(existing["erpOrderId"])
    if not pkg:
        analysis = build_approval_analysis(existing["payload"], requested_mode=existing["approvalMode"])
        pkg = {
            "orderId": existing["erpOrderId"],
            "orderType": existing["orderType"],
            "approvalMode": existing["approvalMode"],
            "requireManagerApproval": store.get_approval_policy()["requireManagerApproval"],
            "stage": existing["status"],
            "aiOriginal": existing["payload"],
            "humanDiff": [],
            "advisory": analysis["advisory"],
            "decisionOptions": analysis["decisionOptions"],
            "selectedOptionId": "",
            "amendmentHistory": [],
        }
    return _compose_order_response(saved=existing, pkg=pkg, erp_mode=erp.mode_name)


def preview_order_amendment(
    *,
    order_id: str,
    proposed_lines: list[dict[str, Any]],
    erp: ErpAdapter,
    store: AgentStore,
) -> dict[str, Any]:
    existing = store.get_order_record(order_id)
    if not existing:
        raise ErpAdapterError(404, "NOT_FOUND", f"找不到订单记录：{order_id}")
    doc = erp.get_order(operator="system", role="System Manager", order_id=existing["erpOrderId"])

    old_by_pid = {ln["productId"]: ln for ln in doc["lines"]}
    new_by_pid = {ln["productId"]: ln for ln in proposed_lines}

    added: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    modified: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []

    for pid, old_ln in old_by_pid.items():
        shipped = Decimal(str(old_ln.get("shippedQty") or "0"))
        if pid not in new_by_pid:
            entry = {
                "productId": pid,
                "bilingualName": old_ln.get("bilingualName") or old_ln.get("productName", pid),
                "oldQty": old_ln["quantity"],
                "shippedQty": old_ln.get("shippedQty", "0"),
                "uom": old_ln["uom"],
            }
            if shipped > 0:
                blocked.append(
                    {
                        **entry,
                        "code": "DELETE_SHIPPED_LINE",
                        "message": f"商品 {pid} 已发货 {old_ln['shippedQty']}{old_ln['uom']}，禁止删除！",
                    }
                )
            else:
                removed.append(entry)
        else:
            nl = new_by_pid[pid]
            old_qty = Decimal(str(old_ln["quantity"]))
            new_qty = Decimal(str(nl["quantity"]))
            old_rate = str(old_ln["rate"])
            new_rate = str(nl.get("rate") or old_rate)
            if new_qty < shipped:
                blocked.append(
                    {
                        "productId": pid,
                        "bilingualName": old_ln.get("bilingualName") or old_ln.get("productName", pid),
                        "oldQty": old_ln["quantity"],
                        "newQty": str(nl["quantity"]),
                        "shippedQty": old_ln.get("shippedQty", "0"),
                        "code": "QTY_BELOW_SHIPPED",
                        "message": f"商品 {pid} 新数量（{new_qty}）小于已发货数量（{shipped}），已触发已发量锁定拦截！",
                    }
                )
            elif new_qty != old_qty or new_rate != old_rate:
                modified.append(
                    {
                        "productId": pid,
                        "bilingualName": old_ln.get("bilingualName") or old_ln.get("productName", pid),
                        "oldQty": old_ln["quantity"],
                        "newQty": str(nl["quantity"]),
                        "shippedQty": old_ln.get("shippedQty", "0"),
                        "oldRate": old_rate,
                        "newRate": new_rate,
                    }
                )

    for pid, nl in new_by_pid.items():
        if pid not in old_by_pid:
            added.append(
                {
                    "productId": pid,
                    "quantity": str(nl["quantity"]),
                    "uom": nl.get("uom", ""),
                    "rate": str(nl.get("rate") or ""),
                }
            )

    return {
        "orderId": doc["id"],
        "canApply": len(blocked) == 0,
        "added": added,
        "modified": modified,
        "removed": removed,
        "blocked": blocked,
        "proposedLines": proposed_lines,
    }


def apply_order_amendment_flow(
    *,
    order_id: str,
    proposed_lines: list[dict[str, Any]],
    reason: str,
    operator: str,
    role: str,
    erp: ErpAdapter,
    store: AgentStore,
    export_dir: Path,
) -> dict[str, Any]:
    existing = store.get_order_record(order_id)
    if not existing:
        raise ErpAdapterError(404, "NOT_FOUND", f"找不到订单记录：{order_id}")
    erp_id = existing["erpOrderId"]
    prev_pkg = store.get_order_approval_package(erp_id)

    diff_preview = preview_order_amendment(order_id=erp_id, proposed_lines=proposed_lines, erp=erp, store=store)
    updated_doc = erp.apply_order_amendment(
        operator=operator,
        role=role,
        order_id=erp_id,
        new_lines=proposed_lines,
        reason=reason,
    )
    updated_doc["approvalMode"] = prev_pkg["approvalMode"] if prev_pkg else existing["approvalMode"]
    xlsx_path, pdf_path = _render_order_templates(updated_doc, export_dir)

    history = list(prev_pkg.get("amendmentHistory", [])) if prev_pkg else []
    history.append(
        {
            "revision": updated_doc["revision"],
            "operator": operator,
            "reason": reason,
            "at": utc_now_iso(),
            "added": diff_preview["added"],
            "modified": diff_preview["modified"],
            "removed": diff_preview["removed"],
        }
    )

    saved = store.save_order_record(
        {
            **existing,
            "payload": updated_doc,
            "exportXlsxPath": str(xlsx_path),
            "exportPdfPath": str(pdf_path),
        }
    )
    pkg = store.save_order_approval_package(
        {
            **(prev_pkg or {"orderId": erp_id, "orderType": updated_doc["orderType"], "aiOriginal": updated_doc}),
            "amendmentHistory": history,
        }
    )
    store.record_audit(
        operator=operator,
        role=role,
        action="apply_order_amendment",
        target_type=updated_doc["orderType"],
        target_id=erp_id,
        status="OK",
        detail={"revision": updated_doc["revision"], "reason": reason, "modifiedCount": len(diff_preview["modified"])},
    )
    return _compose_order_response(saved=saved, pkg=pkg, erp_mode=erp.mode_name)
