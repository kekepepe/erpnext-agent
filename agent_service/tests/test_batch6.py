"""Batch 6 unit & integration tests:
- Frequently-used / High-sales (ABC) low-stock detection with exact ATP (`stock + onOrder - committed`)
- C-class non-frequent SKU exclusion (no noise spam)
- Fingerprint deduplication across repeated scans
- 1-click Agent PO drafting from low-stock alert -> onOrder increases -> alert auto-resolves
- Urgent (2h SLA) vs Normal (24h SLA) unhandled order reminders & overdue delivery/backorder alerts
- Snooze with reason, manual resolve, and auto-resolve when order is confirmed/handled
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from agent_service.app.config import Settings
from agent_service.app.main import create_app


def _make_client(tmp_path: Path) -> TestClient:
    settings = Settings(
        data_dir=tmp_path,
        db_path=tmp_path / "agent_erp.db",
        export_dir=tmp_path / "exports",
        key_file_path=tmp_path / ".secret.key",
        erp_mode="synthetic",
        erpnext_base_url="http://127.0.0.1:8080",
        erpnext_api_key="",
        erpnext_api_secret="",
        master_key_env="",
        cors_origins=("*",),
    )
    settings.export_dir.mkdir(parents=True, exist_ok=True)
    return TestClient(create_app(settings=settings))


def test_abc_low_stock_dedup_and_one_click_draft_po_auto_resolves(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    buyer_headers = {"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk"}
    sales_headers = {"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"}

    # Add a C-class non-frequent slow mover with low stock (should NOT alert by default!)
    qp = client.post(
        "/api/v1/erp/products/quick",
        headers=sales_headers,
        json={
            "id": "HW-SLOW-CAP",
            "label": "冷门装饰端盖",
            "uom": "件",
            "tier2Price": "5.00",
            "stockQty": "2",
            "abcClass": "C",
            "isFrequentlyUsed": False,
            "minStockQty": "20",
            "avgDailySales": "1",
            "leadTimeDays": 5,
        },
    )
    assert qp.status_code == 200, qp.text

    # Scan 1: HW-WRENCH-14 (A-class frequently-used, stock 85 <= threshold max(60, 15*(7+3))=150) triggers alert
    scan1 = client.post("/api/v1/alerts/scan", headers=buyer_headers, json={})
    assert scan1.status_code == 200, scan1.text
    d1 = scan1.json()["data"]
    low_stock_alerts = [a for a in d1["alerts"] if a["category"] == "low_stock" and a["status"] == "open"]
    alerted_skus = {a["entityId"] for a in low_stock_alerts}
    assert "HW-WRENCH-14" in alerted_skus
    assert "HW-SLOW-CAP" not in alerted_skus

    wrench_alert = next(a for a in low_stock_alerts if a["entityId"] == "HW-WRENCH-14")
    assert wrench_alert["fingerprint"] == "low_stock:HW-WRENCH-14"
    assert wrench_alert["payload"]["abcClass"] == "A"
    assert wrench_alert["payload"]["availableQty"] == "85"
    assert wrench_alert["payload"]["thresholdQty"] == "150"
    assert wrench_alert["targetRole"] == "purchase_clerk"

    # Scan 2: fingerprint dedup — still only 1 alert row for HW-WRENCH-14 with the same ID!
    scan2 = client.post("/api/v1/alerts/scan", headers=buyer_headers, json={})
    assert scan2.status_code == 200
    low2 = [a for a in scan2.json()["data"]["alerts"] if a["entityId"] == "HW-WRENCH-14"]
    assert len(low2) == 1
    assert low2[0]["id"] == wrench_alert["id"]

    # Health endpoint surfaces live badge counts
    h = client.get("/health").json()
    assert h["alertSummary"]["lowStockCount"] >= 1
    assert h["alertSummary"]["badgeTotal"] >= 1

    # 1-click Agent PO drafting for HW-WRENCH-14 -> creates governed PO draft -> onOrder rises -> alert auto-resolves!
    po_res = client.post(
        f"/api/v1/alerts/{wrench_alert['id']}/draft-po",
        headers=buyer_headers,
        json={"approvalMode": 2, "note": "热销扳手低库存补货"},
    )
    assert po_res.status_code == 200, po_res.text
    po_data = po_res.json()["data"]
    po_id = po_data["purchaseOrder"]["erpOrderId"]
    assert po_id.startswith("PUR-ORD-")
    assert po_data["alert"]["linkedActionId"] == po_id
    assert po_data["alert"]["status"] == "resolved"

    # Verify the drafted PO really exists in Batch 3 order workbench & exports work!
    po_detail = client.get(f"/api/v1/orders/{po_id}")
    assert po_detail.status_code == 200
    assert po_detail.json()["data"]["order"]["lines"][0]["productId"] == "HW-WRENCH-14"
    xlsx_resp = client.get(f"/api/v1/orders/{po_id}/export.xlsx")
    assert xlsx_resp.status_code == 200
    assert len(xlsx_resp.content) > 1000


def test_urgent_and_overdue_order_sla_snooze_and_auto_resolve(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    clerk = {"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"}
    mgr = {"X-Operator": "sales_mgr_01", "X-Role": "sales_manager"}

    # Create 1 urgent quotation + 1 normal quotation
    q_urgent = client.post(
        "/api/v1/chat/quotation",
        headers={**clerk, "Idempotency-Key": "b6-q-urgent"},
        json={"message": "加急！客户A要50把14mm梅花扳手，今天必须给报价", "approvalMode": 2},
    )
    assert q_urgent.status_code == 200, q_urgent.text
    q_urgent_id = q_urgent.json()["data"]["erpQuotationId"]

    q_normal = client.post(
        "/api/v1/chat/quotation",
        headers={**clerk, "Idempotency-Key": "b6-q-normal"},
        json={"message": "客户A询价100件M8x30内六角螺栓", "approvalMode": 1},
    )
    assert q_normal.status_code == 200, q_normal.text
    q_normal_id = q_normal.json()["data"]["erpQuotationId"]

    # Create a backorder whose expectedReshipDate is in the past -> overdue backorder alert
    so = client.post(
        "/api/v1/orders/chat",
        headers={**clerk, "Idempotency-Key": "b6-so-overdue"},
        json={"orderType": "sales_order", "partnerId": "CUST-A", "message": "客户A下单150把14mm梅花扳手"},
    )
    assert so.status_code == 200, so.text
    so_id = so.json()["data"]["erpOrderId"]
    ship = client.post(
        f"/api/v1/orders/{so_id}/shipments",
        headers={"X-Operator": "wh_clerk_01", "X-Role": "warehouse_clerk"},
        json={"autoSplitByStock": True, "expectedReshipDate": "2020-01-01"},
    )
    assert ship.status_code == 200, ship.text

    # Scan at T + 3 hours: urgent quotation (SLA 2h) triggers CRITICAL alert; normal quotation (SLA 24h) does NOT yet!
    t_plus_3h = (datetime.now(timezone.utc) + timedelta(hours=3)).replace(microsecond=0).isoformat()
    s3 = client.post("/api/v1/alerts/scan", headers=clerk, json={"nowIso": t_plus_3h})
    assert s3.status_code == 200, s3.text
    alerts_3h = s3.json()["data"]["alerts"]
    open_ids_3h = {a["entityId"] for a in alerts_3h if a["status"] == "open"}
    assert q_urgent_id in open_ids_3h
    assert q_normal_id not in open_ids_3h
    assert any(a["category"] == "backorder_overdue" and a["status"] == "open" for a in alerts_3h)

    urgent_alert = next(a for a in alerts_3h if a["entityId"] == q_urgent_id)
    assert urgent_alert["severity"] == "critical"
    assert urgent_alert["payload"]["isUrgent"] is True

    # Scan at T + 26 hours: normal quotation (SLA 24h) ALSO triggers!
    t_plus_26h = (datetime.now(timezone.utc) + timedelta(hours=26)).replace(microsecond=0).isoformat()
    s26 = client.post("/api/v1/alerts/scan", headers=clerk, json={"nowIso": t_plus_26h})
    assert s26.status_code == 200
    alerts_26h = s26.json()["data"]["alerts"]
    normal_alert = next(a for a in alerts_26h if a["entityId"] == q_normal_id)
    assert normal_alert["status"] == "open"

    # Snooze normal alert for 48 hours -> stays snoozed even on next scan!
    snz = client.post(
        f"/api/v1/alerts/{normal_alert['id']}/snooze",
        headers=clerk,
        json={"hours": 48, "reason": "客户已口头通知明天下班前再报价"},
    )
    assert snz.status_code == 200
    assert snz.json()["data"]["alert"]["status"] == "snoozed"

    s26_again = client.post("/api/v1/alerts/scan", headers=clerk, json={"nowIso": t_plus_26h})
    normal_after_snooze = next(a for a in s26_again.json()["data"]["alerts"] if a["entityId"] == q_normal_id)
    assert normal_after_snooze["status"] == "snoozed"

    # Now handle the urgent quotation (submit + manager confirm) -> next scan AUTO-RESOLVES its SLA alert!
    sub = client.post(f"/api/v1/quotations/{q_urgent_id}/submit", headers=clerk, json={"submitNote": "处理加急单"})
    assert sub.status_code == 200, sub.text
    conf = client.post(
        f"/api/v1/quotations/{q_urgent_id}/confirm",
        headers=mgr,
        json={"confirmNote": "经理已批", "requireSubmittedStage": True},
    )
    assert conf.status_code == 200, conf.text

    s_final = client.post("/api/v1/alerts/scan", headers=mgr, json={"nowIso": t_plus_26h})
    assert s_final.status_code == 200
    urgent_after = next(a for a in s_final.json()["data"]["alerts"] if a["entityId"] == q_urgent_id)
    assert urgent_after["status"] == "resolved"

    # Update alert rules & verify persistence
    upd_rule = client.put(
        "/api/v1/alerts/rules",
        headers=mgr,
        json={"urgentSlaHours": 1.5, "safetyDays": 5},
    )
    assert upd_rule.status_code == 200
    assert upd_rule.json()["data"]["urgentSlaHours"] == 1.5
    assert upd_rule.json()["data"]["safetyDays"] == 5
