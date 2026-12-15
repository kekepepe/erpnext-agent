"""Batch 5 workflow: Taobao/1688/JD/PDD purchase screenshot ingestion -> duplicate guard -> arithmetic verification -> inline edit -> approval & stock-in -> automatic backorder wakeup & one-click reship."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from ..erp.port import ErpAdapter, ErpAdapterError
from ..erp.synthetic import ALLOWED_PO_APPROVER_ROLES, ALLOWED_PO_CREATOR_ROLES, normalize_role
from ..ingestion.screenshot_parser import parse_purchase_screenshot, verify_screenshot_math
from ..llm.gateway import BYOKGateway
from ..matching.sku_matcher import match_inquiry_item
from ..security import SecretVault
from ..storage import AgentStore, utc_now_iso
from .fulfillment_flow import create_partial_shipment_flow


def _d(val: Any) -> Decimal:
    try:
        return Decimal(str(val or "0"))
    except Exception:
        return Decimal("0")


def _fmt_qty(val: Decimal) -> str:
    norm = val.normalize()
    if norm == norm.to_integral():
        return str(norm.quantize(Decimal("1")))
    text = format(norm, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _compose_screenshot_view(rec: dict[str, Any], store: AgentStore) -> dict[str, Any]:
    policy = store.get_approval_policy()
    return {
        **rec,
        "requireManagerApproval": policy["requireManagerApproval"],
        "imageUrl": f"/api/v1/screenshot-purchases/{rec['id']}/image" if rec.get("imagePath") else "",
    }


def ingest_screenshot_purchase_flow(
    *,
    image_filename: str,
    image_bytes: bytes | None,
    fallback_text: str,
    target_mode: str,
    operator: str,
    role: str,
    erp: ErpAdapter,
    store: AgentStore,
    vault: SecretVault,
    gateway: BYOKGateway,
    attachments_dir: Path,
) -> dict[str, Any]:
    if not image_bytes and not fallback_text.strip():
        raise ErpAdapterError(422, "EMPTY_SCREENSHOT_INPUT", "请上传淘宝/1688 采购截图或粘贴订单文本。")
    if target_mode not in ("po_only", "po_and_receipt"):
        raise ErpAdapterError(422, "INVALID_TARGET_MODE", "targetMode 须为 po_only 或 po_and_receipt。")
    if normalize_role(role) not in (ALLOWED_PO_CREATOR_ROLES | {"R1库存经办"}):
        raise ErpAdapterError(403, "FORBIDDEN", "当前身份无权录入电商采购截图。")

    active_provider = store.get_active_provider()
    parsed = parse_purchase_screenshot(
        image_bytes=image_bytes,
        fallback_text=fallback_text,
        active_provider=active_provider,
        vault=vault,
        gateway=gateway,
    )

    platform = parsed.get("platform") or "taobao"
    ext_order_no = (parsed.get("externalOrderNo") or "").strip()
    if ext_order_no:
        dup = store.find_screenshot_by_external_order(platform, ext_order_no)
        if dup is not None:
            raise ErpAdapterError(
                409,
                "DUPLICATE_PLATFORM_ORDER",
                f"重复订单拦截：{platform} 平台单号 {ext_order_no} 已存在记录（{dup['id']}，状态：{dup['status']}），禁止重复建单/入库！",
            )
    else:
        ext_order_no = f"UNPARSED-{uuid.uuid4().hex[:8].upper()}"

    saved_image_path = ""
    if image_bytes and image_filename:
        attachments_dir.mkdir(parents=True, exist_ok=True)
        safe_name = f"tb_{uuid.uuid4().hex[:8]}_{Path(image_filename).name}"
        img_path = attachments_dir / safe_name
        img_path.write_bytes(image_bytes)
        saved_image_path = str(img_path)

    opts = erp.get_order_options(operator=operator, role=role, order_type="purchase_order")
    products = opts.get("products") or []

    matched_lines: list[dict[str, Any]] = []
    for idx, it in enumerate(parsed.get("items") or [], start=1):
        clean_title = it.get("cleanTitle") or it.get("rawTitle") or ""
        mres = match_inquiry_item(
            raw_text=clean_title,
            customer_id=f"SHOP:{parsed.get('shopName') or platform}",
            products=products,
            store=store,
        )
        sel = mres.get("selected")
        prod = next((p for p in products if sel and p["id"] == sel["productId"]), None)
        matched_lines.append(
            {
                "lineNo": idx,
                "rawTitle": it.get("rawTitle") or "",
                "cleanTitle": clean_title,
                "productId": sel["productId"] if sel else "",
                "productName": prod["label"] if prod else "",
                "uom": it.get("uom") or (prod["uom"] if prod else "件"),
                "quantity": str(it.get("quantity") or "1"),
                "unitPrice": str(it.get("unitPrice") or "0.00"),
                "matchConfidence": sel["confidence"] if sel else 0.0,
                "matchReason": sel["reason"] if sel else "未自动匹配，请人工选择库存 SKU",
                "needsReview": bool(mres.get("needsReview", True) or not sel),
            }
        )

    rec_id = f"TB-{date.today().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
    saved = store.save_screenshot_purchase(
        {
            "id": rec_id,
            "platform": platform,
            "externalOrderNo": ext_order_no,
            "shopName": parsed.get("shopName") or "",
            "supplierId": "SUP-TAOBAO",
            "orderTime": parsed.get("orderTime") or date.today().isoformat(),
            "carrierName": parsed.get("carrierName") or "",
            "trackingNo": parsed.get("trackingNo") or "",
            "subtotalAmount": parsed["subtotalAmount"],
            "freightAmount": parsed["freightAmount"],
            "discountAmount": parsed["discountAmount"],
            "paidAmount": parsed["paidAmount"],
            "mathBalanced": parsed["mathBalanced"],
            "mathDiff": parsed["mathDiff"],
            "mathWarning": parsed["mathWarning"],
            "parseTrack": parsed["parseTrack"],
            "ocrText": parsed["ocrText"],
            "imageFilename": image_filename,
            "imagePath": saved_image_path,
            "targetMode": target_mode,
            "status": "draft",
            "approvalMode": 3 if (not parsed["mathBalanced"] or any(l["needsReview"] for l in matched_lines)) else 2,
            "lines": matched_lines,
            "createdBy": operator,
        }
    )

    store.record_audit(
        operator=operator,
        role=role,
        action="ingest_screenshot_purchase",
        target_type="ScreenshotPurchase",
        target_id=rec_id,
        status="OK",
        detail={
            "platform": platform,
            "externalOrderNo": ext_order_no,
            "mathBalanced": parsed["mathBalanced"],
            "parseTrack": parsed["parseTrack"],
            "lineCount": len(matched_lines),
        },
    )
    return _compose_screenshot_view(saved, store)


def update_screenshot_purchase_flow(
    *,
    record_id: str,
    payload: dict[str, Any],
    operator: str,
    role: str,
    erp: ErpAdapter,
    store: AgentStore,
) -> dict[str, Any]:
    existing = store.get_screenshot_purchase(record_id)
    if not existing:
        raise ErpAdapterError(404, "NOT_FOUND", f"找不到截图采购记录：{record_id}")
    if existing["status"] != "draft":
        raise ErpAdapterError(409, "DRAFT_LOCKED", "记录已提交或已入库，无法直接修改。")

    new_platform = (payload.get("platform") or existing["platform"]).strip()
    new_ext_no = (payload.get("externalOrderNo") or existing["externalOrderNo"]).strip()
    if (new_platform.lower(), new_ext_no.upper()) != (existing["platform"].lower(), existing["externalOrderNo"].upper()):
        dup = store.find_screenshot_by_external_order(new_platform, new_ext_no)
        if dup and dup["id"] != record_id:
            raise ErpAdapterError(409, "DUPLICATE_PLATFORM_ORDER", f"平台单号 {new_ext_no} 已存在于记录 {dup['id']}。")

    opts = erp.get_order_options(operator=operator, role=role, order_type="purchase_order")
    prod_map = {p["id"]: p for p in (opts.get("products") or [])}

    updated_lines: list[dict[str, Any]] = []
    for idx, ln in enumerate(payload.get("lines") or existing["lines"], start=1):
        pid = (ln.get("productId") or "").strip()
        prod = prod_map.get(pid)
        updated_lines.append(
            {
                "lineNo": idx,
                "rawTitle": ln.get("rawTitle") or "",
                "cleanTitle": ln.get("cleanTitle") or ln.get("rawTitle") or "",
                "productId": pid,
                "productName": prod["label"] if prod else ln.get("productName", ""),
                "uom": ln.get("uom") or (prod["uom"] if prod else "件"),
                "quantity": str(ln.get("quantity") or "1"),
                "unitPrice": str(ln.get("unitPrice") or "0.00"),
                "matchConfidence": 1.0 if pid else 0.0,
                "matchReason": "人工核对确认" if pid else "未选择商品",
                "needsReview": not bool(pid),
            }
        )
        # Write back ecommerce shop title alias into SKU alias flywheel!
        if pid and (ln.get("rawTitle") or "").strip():
            store.upsert_sku_alias(
                raw_text=ln["rawTitle"],
                product_id=pid,
                customer_id=f"SHOP:{payload.get('shopName') or existing.get('shopName') or new_platform}",
                uom=ln.get("uom") or "",
                confirmed_by=operator,
            )

    freight = payload.get("freightAmount", existing["freightAmount"])
    discount = payload.get("discountAmount", existing["discountAmount"])
    paid = payload.get("paidAmount", existing["paidAmount"])
    math_res = verify_screenshot_math(
        lines=updated_lines,
        freight_amount=freight,
        discount_amount=discount,
        paid_amount=paid,
    )

    saved = store.save_screenshot_purchase(
        {
            **existing,
            "platform": new_platform,
            "externalOrderNo": new_ext_no,
            "shopName": payload.get("shopName", existing["shopName"]),
            "trackingNo": payload.get("trackingNo", existing["trackingNo"]),
            "carrierName": payload.get("carrierName", existing["carrierName"]),
            "targetMode": payload.get("targetMode", existing["targetMode"]),
            **math_res,
            "lines": updated_lines,
        }
    )
    store.record_audit(
        operator=operator,
        role=role,
        action="update_screenshot_purchase",
        target_type="ScreenshotPurchase",
        target_id=record_id,
        status="OK",
        detail={"mathBalanced": math_res["mathBalanced"], "paidAmount": math_res["paidAmount"]},
    )
    return _compose_screenshot_view(saved, store)


def submit_screenshot_purchase_flow(
    *,
    record_id: str,
    operator: str,
    role: str,
    store: AgentStore,
) -> dict[str, Any]:
    existing = store.get_screenshot_purchase(record_id)
    if not existing:
        raise ErpAdapterError(404, "NOT_FOUND", f"找不到截图采购记录：{record_id}")
    if existing["status"] != "draft":
        raise ErpAdapterError(409, "INVALID_TRANSITION", "仅草稿态可提交审批。")
    if not existing["mathBalanced"]:
        raise ErpAdapterError(422, "MATH_UNBALANCED", existing["mathWarning"] or "金额算术未平账，请人工核对修正后再提交。")
    if not existing["lines"] or any(not l.get("productId") for l in existing["lines"]):
        raise ErpAdapterError(422, "UNMATCHED_SKU", "存在尚未匹配到库存标准 SKU 的明细行，请先选择商品。")

    saved = store.save_screenshot_purchase(
        {**existing, "status": "pending_manager", "submittedBy": operator, "rejectReason": ""}
    )
    store.record_audit(operator=operator, role=role, action="submit_screenshot_purchase", target_type="ScreenshotPurchase", target_id=record_id, status="OK", detail={})
    return _compose_screenshot_view(saved, store)


def reject_screenshot_purchase_flow(
    *,
    record_id: str,
    reason: str,
    operator: str,
    role: str,
    store: AgentStore,
) -> dict[str, Any]:
    existing = store.get_screenshot_purchase(record_id)
    if not existing:
        raise ErpAdapterError(404, "NOT_FOUND", f"找不到截图采购记录：{record_id}")
    if existing["status"] != "pending_manager":
        raise ErpAdapterError(409, "INVALID_TRANSITION", "仅待审核状态可退回草稿。")
    if normalize_role(role) not in ALLOWED_PO_APPROVER_ROLES:
        raise ErpAdapterError(403, "FORBIDDEN", "无权退回截图采购单。")
    if operator == existing.get("submittedBy") or operator == existing.get("createdBy"):
        raise ErpAdapterError(403, "SELF_APPROVAL_BLOCKED", "制单/提交人不可替代经理退回或审批。")

    saved = store.save_screenshot_purchase(
        {**existing, "status": "draft", "rejectReason": reason.strip() or "经理退回核对截图金额与商品。"}
    )
    return _compose_screenshot_view(saved, store)


def confirm_and_receive_screenshot_flow(
    *,
    record_id: str,
    confirm_note: str,
    operator: str,
    role: str,
    erp: ErpAdapter,
    store: AgentStore,
    require_submitted_stage: bool = True,
) -> dict[str, Any]:
    """Approve screenshot purchase -> create ERP PO -> post stock-in receipt -> AUTOMATICALLY WAKE UP matching open Backorder Pool rows!"""
    existing = store.get_screenshot_purchase(record_id)
    if not existing:
        raise ErpAdapterError(404, "NOT_FOUND", f"找不到截图采购记录：{record_id}")
    if existing["status"] == "confirmed_received":
        raise ErpAdapterError(409, "ALREADY_CONFIRMED", "该截图采购单已确认入库，禁止重复入库！")
    if not existing["mathBalanced"]:
        raise ErpAdapterError(422, "MATH_UNBALANCED", existing["mathWarning"] or "算术未平账，禁止确认入库！")
    if not existing["lines"] or any(not l.get("productId") for l in existing["lines"]):
        raise ErpAdapterError(422, "UNMATCHED_SKU", "存在未匹配库存 SKU 的明细行，禁止确认入库！")

    policy = store.get_approval_policy()
    require_mgr = bool(policy["requireManagerApproval"])
    canonical = normalize_role(role)
    if require_mgr:
        if require_submitted_stage and existing["status"] != "pending_manager":
            raise ErpAdapterError(409, "SUBMIT_REQUIRED_FIRST", "当前策略要求先由经办核对提交，再由经理审批入库。")
        if canonical not in ALLOWED_PO_APPROVER_ROLES:
            raise ErpAdapterError(403, "FORBIDDEN", f"角色 {canonical} 无权审批入库。")
        if operator == existing["createdBy"] or (existing.get("submittedBy") and operator == existing["submittedBy"]):
            raise ErpAdapterError(403, "SELF_APPROVAL_BLOCKED", "创建人/提交人不得审批自己的采购入库单。")

    # 1. Create linked ERP Purchase Order under SUP-TAOBAO (avoiding vendor master pollution!)
    po_lines = [
        {
            "productId": ln["productId"],
            "quantity": ln["quantity"],
            "uom": ln.get("uom", "件"),
            "rate": ln["unitPrice"],
            "priceSource": f"{existing['platform']} 截图实付价",
            "remark": f"店铺:{existing.get('shopName', '')} | 原标题:{ln.get('rawTitle', '')[:40]}",
        }
        for ln in existing["lines"]
    ]
    opts = erp.get_order_options(operator="system", role="System Manager", order_type="purchase_order")
    po_doc = erp.create_order_draft(
        operator="system",
        role="System Manager",
        order_type="purchase_order",
        idempotency_key=f"tb-po-{existing['id']}",
        payload={
            "companyId": opts["defaults"]["companyId"],
            "partnerId": existing.get("supplierId") or "SUP-TAOBAO",
            "externalPoNo": existing["externalOrderNo"],
            "transactionDate": date.today().isoformat(),
            "remarks": f"电商零星采购({existing['platform']}) | 店铺：{existing.get('shopName', '-')} | 单号：{existing['externalOrderNo']} | 运费：¥{existing['freightAmount']} | 优惠：¥{existing['discountAmount']}",
            "lines": po_lines,
        },
    )
    erp.confirm_order(
        operator="system",
        role="System Manager",
        order_id=po_doc["id"],
        require_manager_approval=False,
        confirm_note=f"来自电商截图 {existing['id']} 确认",
    )

    receipt_id = ""
    woken_todos: list[dict[str, Any]] = []

    # 2. If po_and_receipt -> post stock receipt, increment stock, AND auto-wake up matching Backorder Pool rows!
    if existing.get("targetMode", "po_and_receipt") == "po_and_receipt":
        receipt_id = f"PR-TB-{date.today().strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
        prod_map = {p["id"]: p for p in (opts.get("products") or [])}

        for ln in existing["lines"]:
            pid = ln["productId"]
            qty = _d(ln["quantity"])
            prod = prod_map.get(pid)
            uom = ln.get("uom") or (prod["uom"] if prod else "件")
            conv_map = (prod.get("uomConversions") or {}) if prod else {}
            conv = _d(conv_map.get(uom, "1"))
            stock_delta = qty * conv
            if hasattr(erp, "adjust_product_stock"):
                erp.adjust_product_stock(pid, stock_delta)  # type: ignore[attr-defined]

            # Scan Backorder Pool for open rows waiting for this exact SKU!
            waiting_rows = store.query_backorders(product_id=pid, only_open=True)
            for bo in waiting_rows:
                updated_bo = store.upsert_backorder(
                    {
                        **bo,
                        "status": "ready_to_reship",
                        "linkedPoId": po_doc["id"],
                        "shortageReason": f"{bo['shortageReason']} | 已随入库单 {receipt_id} 到货 {_fmt_qty(stock_delta)}，待补发",
                        "updatedBy": operator,
                    }
                )
                todo = store.save_wakeup_todo(
                    {
                        "id": f"WAKE-{uuid.uuid4().hex[:8].upper()}",
                        "backorderId": updated_bo["id"],
                        "salesOrderId": updated_bo["salesOrderId"],
                        "customerId": updated_bo["customerId"],
                        "customerName": updated_bo["customerName"],
                        "productId": updated_bo["productId"],
                        "productName": updated_bo["productName"],
                        "backorderQty": updated_bo["backorderQty"],
                        "restockedQty": _fmt_qty(stock_delta),
                        "sourceReceiptId": receipt_id,
                        "status": "open",
                        "message": (
                            f"【到货唤醒】{updated_bo['customerName']}（下单日 {updated_bo['orderDate']}，单号 {updated_bo['salesOrderId']}）"
                            f"欠发的 {updated_bo['backorderQty']}{updated_bo['uom']}「{updated_bo['productName']}」"
                            f"已随电商入库单 {receipt_id} 到货（本次入库 {_fmt_qty(stock_delta)}），可一键生成补发出库单！"
                        ),
                    }
                )
                woken_todos.append(todo)

    saved = store.save_screenshot_purchase(
        {
            **existing,
            "status": "confirmed_received",
            "linkedPoId": po_doc["id"],
            "receiptId": receipt_id,
            "wokenBackorders": woken_todos,
            "confirmedBy": operator,
            "confirmedAt": utc_now_iso(),
        }
    )
    store.record_audit(
        operator=operator,
        role=role,
        action="confirm_screenshot_purchase",
        target_type="ScreenshotPurchase",
        target_id=record_id,
        status="OK",
        detail={
            "linkedPoId": po_doc["id"],
            "receiptId": receipt_id,
            "wokenBackorderCount": len(woken_todos),
            "confirmNote": confirm_note,
        },
    )
    return _compose_screenshot_view(saved, store)


def reship_from_wakeup_todo_flow(
    *,
    todo_id: str,
    carrier_name: str,
    tracking_no: str,
    operator: str,
    role: str,
    erp: ErpAdapter,
    store: AgentStore,
    export_dir: Path,
) -> dict[str, Any]:
    """One-click generate Batch #N reshipment + Packing List directly from a restock wakeup todo!"""
    todo = store.get_wakeup_todo(todo_id)
    if not todo:
        raise ErpAdapterError(404, "WAKEUP_NOT_FOUND", f"找不到唤醒待办：{todo_id}")
    if todo["status"] != "open":
        raise ErpAdapterError(409, "WAKEUP_ALREADY_HANDLED", "该到货唤醒待办已处理完毕。")

    parcels = [{"carrierName": carrier_name or "顺丰速运", "trackingNo": tracking_no}] if tracking_no.strip() else []
    res = create_partial_shipment_flow(
        sales_order_id=todo["salesOrderId"],
        ship_quantities={todo["productId"]: todo["backorderQty"]},
        auto_split_by_stock=False,
        shortage_reason="",
        expected_reship_date="",
        parcels=parcels,
        remark=f"由入库单 {todo['sourceReceiptId']} 到货唤醒一键补发",
        operator=operator,
        role=role,
        erp=erp,
        store=store,
        export_dir=export_dir,
    )
    updated_todo = store.save_wakeup_todo({**todo, "status": "reshipped"})
    return {"todo": updated_todo, "shipmentResult": res}
