"""Batch 4 tests: partial shipment split, Backorder Pool, 1-to-N courier parcels isolated from SO print, reverse tracking lookup, exact conversational Q&A on dated backorders, packing list, and after-sales 0-cost reship."""

from __future__ import annotations

from pathlib import Path

import openpyxl
from fastapi.testclient import TestClient

from agent_service.app.config import Settings
from agent_service.app.erp.synthetic import SyntheticErpAdapter
from agent_service.app.main import create_app


def _make_settings(tmp_path: Path) -> Settings:
    export_dir = tmp_path / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    return Settings(
        data_dir=tmp_path,
        db_path=tmp_path / "agent_erp.db",
        export_dir=export_dir,
        key_file_path=tmp_path / ".master.key",
        erp_mode="synthetic",
        erpnext_base_url="http://localhost:8080",
        erpnext_api_key="",
        erpnext_api_secret="",
        master_key_env="",
        cors_origins=("http://localhost:5173",),
    )


def test_batch4_partial_ship_backorders_multi_parcels_isolation_and_qa(tmp_path: Path):
    app = create_app(settings=_make_settings(tmp_path), erp_adapter=SyntheticErpAdapter())
    client = TestClient(app)

    # 1. Create a Sales Order on 2026-12-03 where Wrench (150 ordered) exceeds stock (85) -> will split ship!
    so_resp = client.post(
        "/api/v1/orders/chat",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk", "Idempotency-Key": "b4-so-1203"},
        json={
            "orderType": "sales_order",
            "partnerId": "CUST-A",
            "transactionDate": "2026-12-03",
            "message": "客户A下单 200件 M8x30内六角螺栓，150把 14mm梅花扳手",
        },
    )
    assert so_resp.status_code == 200
    so_id = so_resp.json()["data"]["erpOrderId"]

    # 2. Auto-split Batch #1 by available stock: 200 bolts shipped (all), 85 wrenches shipped, 65 wrenches -> Backorder Pool!
    shp_resp = client.post(
        f"/api/v1/orders/{so_id}/shipments",
        headers={"X-Operator": "wh_clerk_01", "X-Role": "warehouse_clerk"},
        json={
            "autoSplitByStock": True,
            "shortageReason": "14mm梅花扳手库存仅剩85把，剩余65把已排补货准备后续再发",
            "expectedReshipDate": "2026-12-20",
            "parcels": [
                {"carrierName": "顺丰速运", "trackingNo": "SF1001888001", "packedItemsSummary": "螺栓200件"},
                {"carrierName": "顺丰速运", "trackingNo": "SF1001888002", "packedItemsSummary": "扳手50把"},
            ],
            "remark": "首批现货先发",
        },
    )
    assert shp_resp.status_code == 200
    shp_data = shp_resp.json()["data"]
    assert shp_data["shipment"]["batchNo"] == 1
    assert len(shp_data["openBackorders"]) == 1
    bo = shp_data["openBackorders"][0]
    assert bo["productId"] == "HW-WRENCH-14"
    assert bo["orderedQty"] == "150"
    assert bo["shippedQty"] == "85"
    assert bo["backorderQty"] == "65"
    assert bo["orderDate"] == "2026-12-03"

    # 3. Verify Packing List Excel & PDF contain BOTH shipped items and unshipped backorders
    pl_xlsx = client.get(shp_data["packingListXlsxUrl"])
    assert pl_xlsx.status_code == 200
    pl_path = tmp_path / "packing.xlsx"
    pl_path.write_bytes(pl_xlsx.content)
    wb_pl = openpyxl.load_workbook(str(pl_path))
    pl_text = "\n".join(str(c.value or "") for row in wb_pl.active.iter_rows() for c in row)
    assert "HW-WRENCH-14" in pl_text and "65" in pl_text and "2026-12-20" in pl_text
    pl_pdf = client.get(shp_data["packingListPdfUrl"])
    assert pl_pdf.status_code == 200 and pl_pdf.content.startswith(b"%PDF-")

    # 4. Add a 3rd courier tracking number (different carrier: 德邦快递) to the same Sales Order -> total 3 parcels!
    add_p = client.post(
        f"/api/v1/orders/{so_id}/parcels",
        headers={"X-Operator": "wh_clerk_01", "X-Role": "warehouse_clerk"},
        json={
            "shipmentId": shp_data["shipment"]["id"],
            "parcels": [{"carrierName": "德邦快递", "trackingNo": "DB99887766", "packedItemsSummary": "扳手35把"}],
        },
    )
    assert add_p.status_code == 200
    all_parcels = client.get(f"/api/v1/orders/{so_id}/parcels").json()["data"]["parcels"]
    assert len(all_parcels) == 3

    # 5. STRICT ISOLATION CHECK: Exported Sales Order Excel MUST NOT leak ANY courier tracking number!
    so_xlsx = client.get(f"/api/v1/orders/{so_id}/export.xlsx")
    assert so_xlsx.status_code == 200
    so_path = tmp_path / "so_check.xlsx"
    so_path.write_bytes(so_xlsx.content)
    wb_so = openpyxl.load_workbook(str(so_path))
    so_text = "\n".join(str(c.value or "") for row in wb_so.active.iter_rows() for c in row)
    for secret_trk in ("SF1001888001", "SF1001888002", "DB99887766", "顺丰速运", "德邦快递"):
        assert secret_trk not in so_text

    # 6. Reverse tracking lookup by tracking number -> locates Sales Order & Customer!
    rev = client.get("/api/v1/tracking/lookup?trackingNo=DB99887766")
    assert rev.status_code == 200
    assert rev.json()["data"]["count"] == 1
    assert rev.json()["data"]["matches"][0]["salesOrder"]["id"] == so_id
    assert rev.json()["data"]["matches"][0]["salesOrder"]["customerId"] == "CUST-A"

    # 7. Exact Conversational Q&A: "12月3号客户A那一笔里面有什么物品当时是没发货的，是准备后续再发货的？"
    qa = client.post(
        "/api/v1/chat/qa",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
        json={"question": "12月3号客户A那一笔里面有什么物品当时是没发货的，是准备后续再发货的？"},
    )
    assert qa.status_code == 200
    qa_data = qa.json()["data"]
    assert qa_data["intent"] == "query_backorders"
    assert len(qa_data["records"]) == 1
    assert qa_data["records"][0]["salesOrderId"] == so_id
    assert qa_data["records"][0]["productId"] == "HW-WRENCH-14"
    assert qa_data["records"][0]["backorderQty"] == "65"
    assert "铬钒钢棘轮梅花扳手" in qa_data["answer"]
    assert "65" in qa_data["answer"]
    assert "2026-12-20" in qa_data["answer"]

    # 8. Conversational Q&A reverse tracking lookup
    qa_trk = client.post(
        "/api/v1/chat/qa",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
        json={"question": "查一下快递单号 SF1001888002 是哪单的货？"},
    )
    assert qa_trk.status_code == 200
    assert qa_trk.json()["data"]["intent"] == "tracking_lookup"
    assert so_id in qa_trk.json()["data"]["answer"]

    # 9. Lightweight 0-cost after-sales replacement linked to original SO (also indexed into parcels!)
    afs = client.post(
        f"/api/v1/orders/{so_id}/after-sales",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
        json={
            "recordType": "free_reship",
            "productId": "HW-BOLT-M8X30",
            "quantity": "5",
            "reason": "快递破损免费补寄5件",
            "carrierName": "中通快递",
            "trackingNo": "ZTO55667788",
        },
    )
    assert afs.status_code == 200
    rev_afs = client.get("/api/v1/tracking/lookup?trackingNo=ZTO55667788")
    assert rev_afs.json()["data"]["count"] == 1
    assert rev_afs.json()["data"]["matches"][0]["salesOrder"]["id"] == so_id

    # 10. Closing backorder remaining qty moves status to closed_cancelled & clears open pool
    cls = client.post(
        f"/api/v1/backorders/{bo['id']}/close",
        headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
        json={"reason": "客户通知剩余65把不需要补发了"},
    )
    assert cls.status_code == 200
    assert cls.json()["data"]["status"] == "closed_cancelled"
    assert cls.json()["data"]["cancelledQty"] == "65"
    open_after = client.get(f"/api/v1/backorders?salesOrderId={so_id}&onlyOpen=true").json()["data"]["backorders"]
    assert open_after == []
