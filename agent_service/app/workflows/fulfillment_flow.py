"""Batch 4 workflows: Partial Shipment Split, Backorder Pool, Multi-Tracking Parcels (strictly isolated from SO templates), and Lightweight After-Sales Reship/Return."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from ..erp.port import ErpAdapter, ErpAdapterError
from ..storage import AgentStore
from ..templates.packing_list import render_packing_list_pdf, render_packing_list_xlsx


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


def create_partial_shipment_flow(
    *,
    sales_order_id: str,
    ship_quantities: dict[str, str] | None,
    auto_split_by_stock: bool,
    shortage_reason: str,
    expected_reship_date: str,
    parcels: list[dict[str, Any]] | None,
    remark: str,
    operator: str,
    role: str,
    erp: ErpAdapter,
    store: AgentStore,
    export_dir: Path,
) -> dict[str, Any]:
    """Create a partial/full shipment batch, update SO shippedQty, push unshipped shortage lines to Backorder Pool, attach parcels, and generate Packing List."""
    order_rec = store.get_order_record(sales_order_id)
    if not order_rec or order_rec["orderType"] != "sales_order":
        raise ErpAdapterError(404, "SALES_ORDER_NOT_FOUND", f"未找到销售订单：{sales_order_id}")

    erp_id = order_rec["erpOrderId"]
    order_doc = erp.get_order(operator=operator, role=role, order_id=erp_id)
    opts = erp.get_order_options(operator=operator, role=role, order_type="sales_order")
    stock_by_pid = {p["id"]: _d(p.get("stockQty")) for p in (opts.get("products") or [])}

    existing_batches = store.list_shipments(sales_order_id=erp_id)
    batch_no = len(existing_batches) + 1
    ship_date = date.today().isoformat()
    default_reship = expected_reship_date.strip() or (date.today() + timedelta(days=7)).isoformat()
    reason_text = shortage_reason.strip() or "现货不足，准备后续补货再发"

    shipped_items: list[dict[str, Any]] = []
    updated_shipped_map: dict[str, str] = {}
    new_backorders: list[dict[str, Any]] = []

    for ln in order_doc["lines"]:
        pid = ln["productId"]
        ordered = _d(ln["quantity"])
        already_shipped = _d(ln.get("shippedQty"))
        remaining = max(Decimal("0"), ordered - already_shipped)
        conv = _d(ln.get("conversionFactor") or "1")
        avail_in_uom = (stock_by_pid.get(pid, Decimal("0")) // conv) if conv > 0 else stock_by_pid.get(pid, Decimal("0"))

        if ship_quantities is not None and pid in ship_quantities:
            req_ship = _d(ship_quantities[pid])
        elif auto_split_by_stock:
            req_ship = min(remaining, max(Decimal("0"), avail_in_uom))
        else:
            req_ship = remaining

        if req_ship < 0 or req_ship > remaining:
            raise ErpAdapterError(
                422,
                "INVALID_SHIP_QTY",
                f"商品 {pid} 本批发货数（{req_ship}）不能小于 0 或超过剩余待发数（{remaining}）。",
            )

        new_total_shipped = already_shipped + req_ship
        new_remaining = max(Decimal("0"), ordered - new_total_shipped)
        updated_shipped_map[pid] = _fmt_qty(new_total_shipped)

        if req_ship > 0:
            if hasattr(erp, "adjust_product_stock"):
                erp.adjust_product_stock(pid, -(req_ship * conv))  # type: ignore[attr-defined]
            shipped_items.append(
                {
                    "productId": pid,
                    "productName": ln["productName"],
                    "englishName": ln.get("englishName", ""),
                    "specification": ln.get("specification", ""),
                    "uom": ln["uom"],
                    "orderedQty": _fmt_qty(ordered),
                    "shipQty": _fmt_qty(req_ship),
                    "totalShippedQty": _fmt_qty(new_total_shipped),
                    "remainingQty": _fmt_qty(new_remaining),
                }
            )

        # Sync Backorder Pool entry for every line with remaining shortage (or mark fulfilled when cleared!)
        existing_bo = store.query_backorders(sales_order_id=erp_id, product_id=pid)
        if new_remaining > 0:
            bo = store.upsert_backorder(
                {
                    "id": f"BO-{uuid.uuid4().hex[:8].upper()}",
                    "salesOrderId": erp_id,
                    "orderDate": order_doc["transactionDate"],
                    "customerId": order_doc["partnerId"],
                    "customerName": order_doc["partnerName"],
                    "productId": pid,
                    "productName": ln["productName"],
                    "englishName": ln.get("englishName", ""),
                    "specification": ln.get("specification", ""),
                    "uom": ln["uom"],
                    "orderedQty": _fmt_qty(ordered),
                    "shippedQty": _fmt_qty(new_total_shipped),
                    "backorderQty": _fmt_qty(new_remaining),
                    "cancelledQty": existing_bo[0]["cancelledQty"] if existing_bo else "0",
                    "status": "waiting_restock",
                    "shortageReason": reason_text,
                    "expectedReshipDate": default_reship,
                    "linkedPoId": existing_bo[0]["linkedPoId"] if existing_bo else "",
                    "updatedBy": operator,
                }
            )
            new_backorders.append(bo)
        elif existing_bo:
            store.upsert_backorder(
                {
                    **existing_bo[0],
                    "shippedQty": _fmt_qty(new_total_shipped),
                    "backorderQty": "0",
                    "status": "fulfilled",
                    "updatedBy": operator,
                }
            )

    if not shipped_items and not new_backorders:
        raise ErpAdapterError(422, "NOTHING_TO_SHIP", "该销售单已无待发数量。")

    updated_order = erp.set_order_line_shipped_qty(
        operator=operator,
        role=role,
        order_id=erp_id,
        shipped_by_product=updated_shipped_map,
    )
    store.save_order_record({**order_rec, "payload": updated_order})

    shipment_id = f"SHP-{ship_date.replace('-', '')}-{uuid.uuid4().hex[:6].upper()}"
    shipment_type = "partial_initial" if batch_no == 1 else "backorder_reship"
    shipment_record = {
        "id": shipment_id,
        "salesOrderId": erp_id,
        "batchNo": batch_no,
        "shipmentType": shipment_type,
        "shipDate": ship_date,
        "operator": operator,
        "items": shipped_items,
        "remark": remark,
    }

    open_backorders = store.query_backorders(sales_order_id=erp_id, only_open=True)
    pl_xlsx = export_dir / f"{shipment_id}_packing_list.xlsx"
    pl_pdf = export_dir / f"{shipment_id}_packing_list.pdf"
    render_packing_list_xlsx(
        order=updated_order,
        shipment=shipment_record,
        open_backorders=open_backorders,
        output_path=pl_xlsx,
    )
    render_packing_list_pdf(
        order=updated_order,
        shipment=shipment_record,
        open_backorders=open_backorders,
        output_path=pl_pdf,
    )
    shipment_record["packingListXlsxPath"] = str(pl_xlsx)
    shipment_record["packingListPdfPath"] = str(pl_pdf)
    saved_shipment = store.save_shipment(shipment_record)

    saved_parcels: list[dict[str, Any]] = []
    if parcels:
        saved_parcels = add_parcels_flow(
            sales_order_id=erp_id,
            shipment_id=shipment_id,
            parcels=parcels,
            operator=operator,
            role=role,
            store=store,
        )

    store.record_audit(
        operator=operator,
        role=role,
        action="create_partial_shipment",
        target_type="SalesOrder",
        target_id=erp_id,
        status="OK",
        detail={
            "shipmentId": shipment_id,
            "batchNo": batch_no,
            "shippedLineCount": len(shipped_items),
            "openBackorderCount": len(open_backorders),
            "parcelCount": len(saved_parcels),
        },
    )

    return {
        "shipment": saved_shipment,
        "order": updated_order,
        "openBackorders": open_backorders,
        "parcels": saved_parcels,
        "packingListXlsxUrl": f"/api/v1/shipments/{shipment_id}/packing-list.xlsx",
        "packingListPdfUrl": f"/api/v1/shipments/{shipment_id}/packing-list.pdf",
    }


def close_backorder_remaining_flow(
    *,
    backorder_id: str,
    reason: str,
    operator: str,
    role: str,
    store: AgentStore,
) -> dict[str, Any]:
    bo = store.get_backorder(backorder_id)
    if not bo:
        raise ErpAdapterError(404, "BACKORDER_NOT_FOUND", f"找不到欠货记录：{backorder_id}")
    if bo["status"] in ("fulfilled", "closed_cancelled"):
        raise ErpAdapterError(409, "BACKORDER_ALREADY_CLOSED", "该欠货记录已结案，无需重复关闭。")

    prev_cancelled = _d(bo.get("cancelledQty"))
    rem_backorder = _d(bo.get("backorderQty"))
    updated = store.upsert_backorder(
        {
            **bo,
            "backorderQty": "0",
            "cancelledQty": _fmt_qty(prev_cancelled + rem_backorder),
            "status": "closed_cancelled",
            "shortageReason": f"{bo.get('shortageReason', '')} | 余量已取消：{reason.strip() or '客户确认不再补发'}".strip(" |"),
            "updatedBy": operator,
        }
    )
    store.record_audit(
        operator=operator,
        role=role,
        action="close_backorder_remaining",
        target_type="Backorder",
        target_id=backorder_id,
        status="OK",
        detail={"salesOrderId": bo["salesOrderId"], "cancelledQty": _fmt_qty(rem_backorder), "reason": reason},
    )
    return updated


def add_parcels_flow(
    *,
    sales_order_id: str,
    shipment_id: str,
    parcels: list[dict[str, Any]],
    operator: str,
    role: str,
    store: AgentStore,
) -> list[dict[str, Any]]:
    order_rec = store.get_order_record(sales_order_id)
    if not order_rec or order_rec["orderType"] != "sales_order":
        raise ErpAdapterError(404, "SALES_ORDER_NOT_FOUND", f"未找到销售订单：{sales_order_id}")
    erp_id = order_rec["erpOrderId"]
    if not parcels:
        raise ErpAdapterError(422, "EMPTY_PARCELS", "请至少填写一条快递单号记录。")

    existing = store.list_parcels(sales_order_id=erp_id)
    total_after = len(existing) + len(parcels)
    created: list[dict[str, Any]] = []
    for idx, p in enumerate(parcels, start=len(existing) + 1):
        carrier = (p.get("carrierName") or "").strip()
        tracking_no = (p.get("trackingNo") or "").strip()
        if not carrier or not tracking_no:
            raise ErpAdapterError(422, "INVALID_PARCEL", "快递公司与快递单号均为必填。")
        saved = store.add_parcel(
            {
                "id": f"PCL-{uuid.uuid4().hex[:8].upper()}",
                "salesOrderId": erp_id,
                "shipmentId": shipment_id or p.get("shipmentId", ""),
                "carrierName": carrier,
                "trackingNo": tracking_no,
                "parcelSeq": p.get("parcelSeq") or f"{idx}/{total_after}",
                "packedItemsSummary": p.get("packedItemsSummary", ""),
                "shippingFee": str(p.get("shippingFee") or "0.00"),
                "shippedAt": p.get("shippedAt") or date.today().isoformat(),
                "remark": p.get("remark", ""),
                "createdBy": operator,
            }
        )
        created.append(saved)

    store.record_audit(
        operator=operator,
        role=role,
        action="add_order_parcels",
        target_type="SalesOrder",
        target_id=erp_id,
        status="OK",
        detail={"trackingNumbers": [c["trackingNo"] for c in created]},
    )
    return created


def lookup_tracking_flow(*, tracking_no: str, store: AgentStore) -> dict[str, Any]:
    if not (tracking_no or "").strip():
        raise ErpAdapterError(422, "EMPTY_TRACKING_NO", "请输入要反查的快递单号。")
    parcels = store.list_parcels(tracking_no=tracking_no)
    matches: list[dict[str, Any]] = []
    for pcl in parcels:
        so = store.get_order_record(pcl["salesOrderId"])
        shp = store.get_shipment(pcl["shipmentId"]) if pcl.get("shipmentId") else None
        matches.append(
            {
                "parcel": pcl,
                "salesOrder": {
                    "id": so["erpOrderId"],
                    "customerId": so["partnerId"],
                    "customerName": so["partnerName"],
                    "externalPoNo": so["externalPoNo"],
                    "orderDate": so["payload"].get("transactionDate", ""),
                    "grandTotal": so["payload"].get("grandTotal", ""),
                    "status": so["status"],
                }
                if so
                else None,
                "shipment": shp,
            }
        )
    return {"query": tracking_no.strip(), "count": len(matches), "matches": matches}


def create_after_sales_flow(
    *,
    sales_order_id: str,
    record_type: str,
    product_id: str,
    quantity: str,
    reason: str,
    carrier_name: str,
    tracking_no: str,
    original_shipment_id: str,
    operator: str,
    role: str,
    store: AgentStore,
) -> dict[str, Any]:
    if record_type not in ("free_reship", "sales_return"):
        raise ErpAdapterError(422, "INVALID_AFTER_SALES_TYPE", "售后类型须为 free_reship（0元补损）或 sales_return（退货）。")
    order_rec = store.get_order_record(sales_order_id)
    if not order_rec or order_rec["orderType"] != "sales_order":
        raise ErpAdapterError(404, "SALES_ORDER_NOT_FOUND", f"未找到销售订单：{sales_order_id}")
    line = next((ln for ln in order_rec["payload"]["lines"] if ln["productId"] == product_id), None)
    if not line:
        raise ErpAdapterError(422, "PRODUCT_NOT_IN_ORDER", f"原销售单中不存在商品：{product_id}")
    qty_dec = _d(quantity)
    if qty_dec <= 0:
        raise ErpAdapterError(422, "INVALID_QTY", "售后数量必须大于 0。")

    saved = store.add_after_sales_record(
        {
            "id": f"AFS-{uuid.uuid4().hex[:8].upper()}",
            "salesOrderId": order_rec["erpOrderId"],
            "originalShipmentId": original_shipment_id,
            "recordType": record_type,
            "productId": product_id,
            "productName": line["productName"],
            "quantity": _fmt_qty(qty_dec),
            "uom": line["uom"],
            "reason": reason.strip() or ("运输损坏0元补发" if record_type == "free_reship" else "客户售后退货"),
            "carrierName": carrier_name.strip(),
            "trackingNo": tracking_no.strip(),
            "operator": operator,
        }
    )
    # If free reship includes a tracking number, also index it into shipment_parcels for bidirectional lookup!
    if record_type == "free_reship" and carrier_name.strip() and tracking_no.strip():
        store.add_parcel(
            {
                "id": f"PCL-{uuid.uuid4().hex[:8].upper()}",
                "salesOrderId": order_rec["erpOrderId"],
                "shipmentId": original_shipment_id,
                "carrierName": carrier_name.strip(),
                "trackingNo": tracking_no.strip(),
                "parcelSeq": "售后补件",
                "packedItemsSummary": f"[0元补损] {line['productName']} × {_fmt_qty(qty_dec)}{line['uom']}",
                "shippingFee": "0.00",
                "shippedAt": date.today().isoformat(),
                "remark": saved["reason"],
                "createdBy": operator,
            }
        )
    store.record_audit(
        operator=operator,
        role=role,
        action=f"after_sales_{record_type}",
        target_type="SalesOrder",
        target_id=order_rec["erpOrderId"],
        status="OK",
        detail={"afterSalesId": saved["id"], "productId": product_id, "quantity": _fmt_qty(qty_dec)},
    )
    return saved
