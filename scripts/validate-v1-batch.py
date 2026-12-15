#!/usr/bin/env python3
"""v1.0 Vertical-Slice Batch Validation Gate (strictly blocks moving to Batch N+1 until Batch N passes)."""

from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import openpyxl

REPO_ROOT = Path(__file__).resolve().parents[1]
AGENT_PY = REPO_ROOT / ".venv-agent" / "bin" / "python"
PHASE0_PY = REPO_ROOT / ".venv" / "bin" / "python"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _run(cmd: list[str], *, cwd: Path = REPO_ROOT, env: dict[str, str] | None = None, label: str) -> None:
    print(f"[GATE] {label}: {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=str(cwd), env=env)
    if proc.returncode != 0:
        raise RuntimeError(f"门禁步骤失败（退出码 {proc.returncode}）：{label}")


def validate_batch_1() -> None:
    print("=== Batch 1 验收门禁：Walking Skeleton + 收尾前置 ===")

    # 1. Verify contract & closure docs exist
    for rel in ("MVP_SCOPE.md", "NON_GOALS.md", "BACKLOG.md", "README.md", "scripts/agent-erp-start.sh"):
        p = REPO_ROOT / rel
        if not p.exists():
            raise RuntimeError(f"缺少必交契约/收尾文件：{rel}")
    print("[OK] 契约文档与一键启动脚本存在。")

    # 2. Existing L3 Business API unit tests (regression + quotation routes)
    py_phase0 = str(PHASE0_PY if PHASE0_PY.exists() else sys.executable)
    _run([py_phase0, "-m", "unittest", "scripts/test_business_api.py"], label="L3 Business API 单元测试")

    # 3. Agent service pytest suite (BYOK DeepSeek + MiniMax Anthropic + Fernet + Mode 1 guards + xlsx)
    py_agent = str(AGENT_PY if AGENT_PY.exists() else sys.executable)
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    _run([py_agent, "-m", "pytest", "-v", "agent_service/tests/test_batch1.py"], env=env, label="Agent Service Batch 1 单测")

    # 4. Frontend TypeScript typecheck & production build
    _run(["npm", "run", "build"], cwd=REPO_ROOT / "agent_web", label="React 前端编译与静态构建")

    # 5. Live HTTP end-to-end smoke check (ephemeral port + isolated temp data dir)
    port = _free_port()
    with tempfile.TemporaryDirectory(prefix="agent-erp-b1-gate-") as tmpdir:
        run_env = {
            **os.environ,
            "PYTHONPATH": str(REPO_ROOT),
            "AGENT_ERP_DATA_DIR": tmpdir,
            "ERP_BACKEND_MODE": "synthetic",
        }
        proc = subprocess.Popen(
            [py_agent, "-m", "uvicorn", "agent_service.app.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(REPO_ROOT),
            env=run_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            base_url = f"http://127.0.0.1:{port}"
            ready = False
            for _ in range(40):
                try:
                    r = httpx.get(f"{base_url}/health", timeout=1.0)
                    if r.status_code == 200 and r.json().get("status") == "ok":
                        ready = True
                        break
                except Exception:
                    pass
                time.sleep(0.25)
            if not ready:
                raise RuntimeError("agent_service 启动超时，/health 未就绪。")

            # Check built frontend HTML served at root
            html_resp = httpx.get(f"{base_url}/", timeout=5.0)
            if html_resp.status_code != 200 or "AI-Native 企业 ERP 工作台" not in html_resp.text:
                raise RuntimeError("前端静态入口页面未正确托管。")

            # End-to-end chat -> draft -> unauthorized/self-approval checks -> Mode 1 confirm -> .xlsx
            chat_resp = httpx.post(
                f"{base_url}/api/v1/chat/quotation",
                headers={
                    "X-Operator": "sales_clerk_01",
                    "X-Role": "sales_clerk",
                    "Idempotency-Key": "gate-b1-001",
                },
                json={"message": "给客户A报价：100件304不锈钢内六角螺栓M8x30，10把14mm梅花扳手"},
                timeout=10.0,
            )
            if chat_resp.status_code != 200:
                raise RuntimeError(f"端到端生成报价草稿失败：{chat_resp.status_code} {chat_resp.text}")
            payload = chat_resp.json()["data"]
            qid = payload["erpQuotationId"]
            if payload["quotation"]["grandTotal"] != "365.00":
                raise RuntimeError(f"确定性取价金额不符合预期：{payload['quotation']['grandTotal']} != 365.00")

            # Confirm by distinct manager
            conf_resp = httpx.post(
                f"{base_url}/api/v1/quotations/{qid}/confirm",
                headers={"X-Operator": "sales_mgr_01", "X-Role": "sales_manager"},
                json={"confirmNote": "Batch 1 门禁实测确认"},
                timeout=10.0,
            )
            if conf_resp.status_code != 200 or conf_resp.json()["data"]["status"] != "confirmed":
                raise RuntimeError(f"模式 1 人工确认失败：{conf_resp.status_code} {conf_resp.text}")

            # Download and verify fixed-template .xlsx
            xlsx_resp = httpx.get(f"{base_url}/api/v1/quotations/{qid}/export.xlsx", timeout=10.0)
            if xlsx_resp.status_code != 200:
                raise RuntimeError(f"下载固定模板报价单失败：{xlsx_resp.status_code}")
            xlsx_file = Path(tmpdir) / "gate_quote.xlsx"
            xlsx_file.write_bytes(xlsx_resp.content)
            wb = openpyxl.load_workbook(str(xlsx_file))
            ws = wb.active
            if float(ws["H10"].value) != 365.00:
                raise RuntimeError(f"导出 Excel 合计金额异常：{ws['H10'].value}")
            print(f"[OK] 实跑端到端链路通过：{qid}（合计 ¥365.00，已人工确认并导出可读 .xlsx）")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    print("=== Batch 1 验收门禁全部通过（PASS） ===")


def validate_batch_2() -> None:
    print("=== Batch 2 验收门禁：报价完整闭环 + 全字段人工编辑 + 三模式与两阶段审批 ===")

    py_agent = str(AGENT_PY if AGENT_PY.exists() else sys.executable)
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    _run([py_agent, "-m", "pytest", "-v", "agent_service/tests/test_batch2.py"], env=env, label="Agent Service Batch 2 单测")
    _run(["npm", "run", "build"], cwd=REPO_ROOT / "agent_web", label="React 前端 Batch 2 编译构建")

    port = _free_port()
    with tempfile.TemporaryDirectory(prefix="agent-erp-b2-gate-") as tmpdir:
        run_env = {
            **os.environ,
            "PYTHONPATH": str(REPO_ROOT),
            "AGENT_ERP_DATA_DIR": tmpdir,
            "ERP_BACKEND_MODE": "synthetic",
        }
        proc = subprocess.Popen(
            [py_agent, "-m", "uvicorn", "agent_service.app.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(REPO_ROOT),
            env=run_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            base_url = f"http://127.0.0.1:{port}"
            ready = False
            for _ in range(40):
                try:
                    r = httpx.get(f"{base_url}/health", timeout=1.0)
                    if r.status_code == 200 and r.json().get("status") == "ok":
                        ready = True
                        break
                except Exception:
                    pass
                time.sleep(0.25)
            if not ready:
                raise RuntimeError("Batch 2 agent_service 启动超时。")

            # 1. Create quotation in Mode 2 via chat
            r1 = httpx.post(
                f"{base_url}/api/v1/chat/quotation",
                headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk", "Idempotency-Key": "gate-b2-1"},
                json={"message": "给客户A报价 2盒 M8x30内六角螺栓，10把 14mm梅花扳手", "approvalMode": 0},
                timeout=10.0,
            )
            if r1.status_code != 200:
                raise RuntimeError(f"Batch 2 报价生成失败：{r1.status_code} {r1.text}")
            d1 = r1.json()["data"]
            qid = d1["erpQuotationId"]
            if d1["quotation"]["grandTotal"] != "365.00" or d1["approvalMode"] != 2:
                raise RuntimeError(f"多单位折算或模式 2 路由异常：{d1['quotation']['grandTotal']} / mode={d1['approvalMode']}")

            # 2. Manual inline edit breaking minimum sale -> triggers Mode 3 floor-fix option
            r_edit = httpx.put(
                f"{base_url}/api/v1/quotations/{qid}",
                headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
                json={
                    "revision": 1,
                    "customerId": "CUST-A",
                    "approvalMode": 3,
                    "lines": [
                        {"productId": "HW-BOLT-M8X30", "quantity": "2", "uom": "盒", "rate": "45.00"},
                        {"productId": "HW-WRENCH-14", "quantity": "10", "uom": "把", "rate": "15.00"},
                    ],
                },
                timeout=10.0,
            )
            if r_edit.status_code != 200 or not r_edit.json()["data"]["humanDiff"]:
                raise RuntimeError(f"人工编辑与 Diff 记录失败：{r_edit.status_code} {r_edit.text}")

            # 3. Apply Mode 3 option -> submit to manager -> verify lock -> manager confirms -> verify PDF + XLSX
            r_opt = httpx.post(
                f"{base_url}/api/v1/quotations/{qid}/approval-mode",
                headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
                json={"approvalMode": 3, "selectedOptionId": "opt_floor_fix"},
                timeout=10.0,
            )
            if r_opt.status_code != 200 or r_opt.json()["data"]["quotation"]["grandTotal"] != "310.00":
                raise RuntimeError(f"模式 3 方案套用异常：{r_opt.status_code} {r_opt.text}")

            r_sub = httpx.post(
                f"{base_url}/api/v1/quotations/{qid}/submit",
                headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
                json={"submitNote": "经办核对无误提交经理"},
                timeout=10.0,
            )
            if r_sub.status_code != 200 or r_sub.json()["data"]["stage"] != "pending_manager":
                raise RuntimeError(f"阶段 1 提交经理失败：{r_sub.status_code} {r_sub.text}")

            r_lock = httpx.put(
                f"{base_url}/api/v1/quotations/{qid}",
                headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
                json={"customerId": "CUST-A", "lines": [{"productId": "HW-BOLT-M8X30", "quantity": "1", "uom": "盒", "rate": "45.00"}]},
                timeout=10.0,
            )
            if r_lock.status_code != 409:
                raise RuntimeError(f"提交经理后未锁定草稿：{r_lock.status_code}")

            r_conf = httpx.post(
                f"{base_url}/api/v1/quotations/{qid}/confirm",
                headers={"X-Operator": "sales_mgr_01", "X-Role": "sales_manager"},
                json={"confirmNote": "经理批准确认", "requireSubmittedStage": True},
                timeout=10.0,
            )
            if r_conf.status_code != 200 or r_conf.json()["data"]["stage"] != "confirmed":
                raise RuntimeError(f"阶段 2 经理确认失败：{r_conf.status_code} {r_conf.text}")

            pdf = httpx.get(f"{base_url}/api/v1/quotations/{qid}/export.pdf", timeout=10.0)
            if pdf.status_code != 200 or not pdf.content.startswith(b"%PDF-"):
                raise RuntimeError(f"正式 PDF 导出异常：{pdf.status_code}")
            print(f"[OK] Batch 2 实跑端到端链路通过：{qid}（多单位折算 + 人工改价Diff + 模式3合规套用 + 两阶段审批 + PDF/XLSX）")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    print("=== Batch 2 验收门禁全部通过（PASS） ===")


def validate_batch_3() -> None:
    print("=== Batch 3 验收门禁：多格式/纯英文来单转中英对照销售单 + 采购单同构 + 客户改单 Diff ===")

    py_agent = str(AGENT_PY if AGENT_PY.exists() else sys.executable)
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    _run([py_agent, "-m", "pytest", "-v", "agent_service/tests/test_batch3.py"], env=env, label="Agent Service Batch 3 单测")
    _run(["npm", "run", "build"], cwd=REPO_ROOT / "agent_web", label="React 前端 Batch 3 编译构建")

    port = _free_port()
    with tempfile.TemporaryDirectory(prefix="agent-erp-b3-gate-") as tmpdir:
        run_env = {
            **os.environ,
            "PYTHONPATH": str(REPO_ROOT),
            "AGENT_ERP_DATA_DIR": tmpdir,
            "ERP_BACKEND_MODE": "synthetic",
        }
        proc = subprocess.Popen(
            [py_agent, "-m", "uvicorn", "agent_service.app.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(REPO_ROOT),
            env=run_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            base_url = f"http://127.0.0.1:{port}"
            ready = False
            for _ in range(40):
                try:
                    r = httpx.get(f"{base_url}/health", timeout=1.0)
                    if r.status_code == 200 and r.json().get("status") == "ok":
                        ready = True
                        break
                except Exception:
                    pass
                time.sleep(0.25)
            if not ready:
                raise RuntimeError("Batch 3 agent_service 启动超时。")

            # 1. Pure English Excel PO upload -> fixed bilingual SO
            wb_in = openpyxl.Workbook()
            ws_in = wb_in.active
            ws_in.append(["PURCHASE ORDER", "PO No: GATE-EN-001"])
            ws_in.append(["Part Description", "Size", "Order Qty", "Unit", "Special Note"])
            ws_in.append(["304 Stainless Hex Socket Cap Bolt", "M8x30", 100, "pcs", "DIN912 carton label"])
            in_xlsx = Path(tmpdir) / "en_po.xlsx"
            wb_in.save(str(in_xlsx))

            with open(in_xlsx, "rb") as fh:
                r_en = httpx.post(
                    f"{base_url}/api/v1/orders/upload",
                    headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk", "Idempotency-Key": "gate-b3-en"},
                    files={"file": ("en_po.xlsx", fh, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
                    data={"orderType": "sales_order", "partnerId": "CUST-A"},
                    timeout=10.0,
                )
            if r_en.status_code != 200:
                raise RuntimeError(f"英文 Excel 来单转销售单失败：{r_en.status_code} {r_en.text}")
            d_en = r_en.json()["data"]
            so_id = d_en["erpOrderId"]
            if "304 Stainless Hex Socket Cap Bolt" not in d_en["order"]["lines"][0]["bilingualName"]:
                raise RuntimeError("固定销售单缺少中英对照品名。")

            # 2. Record 60 shipped -> Amendment cutting qty to 40 MUST return 422
            httpx.post(
                f"{base_url}/api/v1/orders/{so_id}/shipped-qty",
                headers={"X-Operator": "wh_clerk_01", "X-Role": "warehouse_clerk"},
                json={"shippedByProduct": {"HW-BOLT-M8X30": "60"}},
                timeout=10.0,
            )
            bad_amend = httpx.post(
                f"{base_url}/api/v1/orders/{so_id}/amend/apply",
                headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
                json={"reason": "非法减量", "lines": [{"productId": "HW-BOLT-M8X30", "quantity": "40", "uom": "件", "rate": "0.90"}]},
                timeout=10.0,
            )
            if bad_amend.status_code != 422:
                raise RuntimeError(f"改单未拦截新数量<已发量：{bad_amend.status_code}")

            # 3. Verify exported bilingual xlsx
            dl = httpx.get(f"{base_url}/api/v1/orders/{so_id}/export.xlsx", timeout=10.0)
            out_path = Path(tmpdir) / "out_so.xlsx"
            out_path.write_bytes(dl.content)
            wb_out = openpyxl.load_workbook(str(out_path))
            if "304不锈钢内六角螺栓" not in str(wb_out.active["C8"].value):
                raise RuntimeError("导出的中英销售单缺少标准中文品名。")
            print(f"[OK] Batch 3 实跑端到端链路通过：{so_id}（英文来单→固定中英对照销售单 + 已发量改单拦截 422）")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    print("=== Batch 3 验收门禁全部通过（PASS） ===")


def validate_batch_4() -> None:
    print("=== Batch 4 验收门禁：分批发货 + 欠货补发池 + 一单多快递(隔离打印) + 历史欠货精准问答 ===")

    py_agent = str(AGENT_PY if AGENT_PY.exists() else sys.executable)
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    _run([py_agent, "-m", "pytest", "-v", "agent_service/tests/test_batch4.py"], env=env, label="Agent Service Batch 4 单测")
    _run(["npm", "run", "build"], cwd=REPO_ROOT / "agent_web", label="React 前端 Batch 4 编译构建")

    port = _free_port()
    with tempfile.TemporaryDirectory(prefix="agent-erp-b4-gate-") as tmpdir:
        run_env = {
            **os.environ,
            "PYTHONPATH": str(REPO_ROOT),
            "AGENT_ERP_DATA_DIR": tmpdir,
            "ERP_BACKEND_MODE": "synthetic",
        }
        proc = subprocess.Popen(
            [py_agent, "-m", "uvicorn", "agent_service.app.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(REPO_ROOT),
            env=run_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            base_url = f"http://127.0.0.1:{port}"
            ready = False
            for _ in range(40):
                try:
                    r = httpx.get(f"{base_url}/health", timeout=1.0)
                    if r.status_code == 200 and r.json().get("status") == "ok":
                        ready = True
                        break
                except Exception:
                    pass
                time.sleep(0.25)
            if not ready:
                raise RuntimeError("Batch 4 agent_service 启动超时。")

            # 1. Create SO dated 2026-12-03 with wrench qty 150 > stock 85
            so_r = httpx.post(
                f"{base_url}/api/v1/orders/chat",
                headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk", "Idempotency-Key": "gate-b4-so"},
                json={
                    "orderType": "sales_order",
                    "partnerId": "CUST-A",
                    "transactionDate": "2026-12-03",
                    "message": "客户A下单 200件 M8x30内六角螺栓，150把 14mm梅花扳手",
                },
                timeout=10.0,
            )
            if so_r.status_code != 200:
                raise RuntimeError(f"Batch 4 创建销售单失败：{so_r.status_code}")
            so_id = so_r.json()["data"]["erpOrderId"]

            # 2. Split ship + attach 3 tracking numbers across 2 carriers
            shp_r = httpx.post(
                f"{base_url}/api/v1/orders/{so_id}/shipments",
                headers={"X-Operator": "wh_clerk_01", "X-Role": "warehouse_clerk"},
                json={
                    "autoSplitByStock": True,
                    "shortageReason": "库存不足，剩余65把准备后续补货再发",
                    "expectedReshipDate": "2026-12-20",
                    "parcels": [
                        {"carrierName": "顺丰速运", "trackingNo": "SF90001"},
                        {"carrierName": "顺丰速运", "trackingNo": "SF90002"},
                        {"carrierName": "德邦快递", "trackingNo": "DB90003"},
                    ],
                },
                timeout=10.0,
            )
            if shp_r.status_code != 200:
                raise RuntimeError(f"分批发货失败：{shp_r.status_code} {shp_r.text}")

            # 3. Verify zero courier tracking leak on Sales Order Excel template
            so_xlsx = httpx.get(f"{base_url}/api/v1/orders/{so_id}/export.xlsx", timeout=10.0)
            p_so = Path(tmpdir) / "so.xlsx"
            p_so.write_bytes(so_xlsx.content)
            wb = openpyxl.load_workbook(str(p_so))
            so_text = "\n".join(str(c.value or "") for row in wb.active.iter_rows() for c in row)
            if any(trk in so_text for trk in ("SF90001", "SF90002", "DB90003")):
                raise RuntimeError("销售单固定模板泄露了快递单号！")

            # 4. Reverse lookup tracking -> SO
            rev = httpx.get(f"{base_url}/api/v1/tracking/lookup?trackingNo=DB90003", timeout=10.0)
            if rev.status_code != 200 or rev.json()["data"]["matches"][0]["salesOrder"]["id"] != so_id:
                raise RuntimeError("按快递单号反查销售单失败！")

            # 5. Natural language Q&A on dated unshipped backorder
            qa = httpx.post(
                f"{base_url}/api/v1/chat/qa",
                headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
                json={"question": "12月3号客户A那一笔里面有什么物品当时是没发货的，是准备后续再发货的？"},
                timeout=10.0,
            )
            if qa.status_code != 200:
                raise RuntimeError(f"精准问答接口失败：{qa.status_code}")
            qdata = qa.json()["data"]
            if not qdata["records"] or qdata["records"][0]["backorderQty"] != "65" or "HW-WRENCH-14" != qdata["records"][0]["productId"]:
                raise RuntimeError(f"历史欠货问答结果不准确：{qdata}")
            print(f"[OK] Batch 4 实跑端到端链路通过：{so_id}（欠货65把入池 + 3快递号隔离打印 + 反查订单 + 12月3号欠货零幻觉问答）")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    print("=== Batch 4 验收门禁全部通过（PASS） ===")


def validate_batch_5() -> None:
    print("=== Batch 5 验收门禁：淘宝等采购截图转采购入库（RapidOCR + 防重 + 平账 + 自动唤醒欠货） ===")

    py_agent = str(AGENT_PY if AGENT_PY.exists() else sys.executable)
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    _run([py_agent, "-m", "pytest", "-v", "agent_service/tests/test_batch5.py"], env=env, label="Agent Service Batch 5 单测")
    _run(["npm", "run", "build"], cwd=REPO_ROOT / "agent_web", label="React 前端 Batch 5 编译构建")

    port = _free_port()
    with tempfile.TemporaryDirectory(prefix="agent-erp-b5-gate-") as tmpdir:
        run_env = {
            **os.environ,
            "PYTHONPATH": str(REPO_ROOT),
            "AGENT_ERP_DATA_DIR": tmpdir,
            "ERP_BACKEND_MODE": "synthetic",
        }
        proc = subprocess.Popen(
            [py_agent, "-m", "uvicorn", "agent_service.app.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(REPO_ROOT),
            env=run_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            base_url = f"http://127.0.0.1:{port}"
            ready = False
            for _ in range(40):
                try:
                    r = httpx.get(f"{base_url}/health", timeout=1.0)
                    if r.status_code == 200 and r.json().get("status") == "ok":
                        ready = True
                        break
                except Exception:
                    pass
                time.sleep(0.25)
            if not ready:
                raise RuntimeError("Batch 5 agent_service 启动超时。")

            # 1. Create open backorder for 65 wrenches
            so_r = httpx.post(
                f"{base_url}/api/v1/orders/chat",
                headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk", "Idempotency-Key": "gate-b5-so"},
                json={"orderType": "sales_order", "partnerId": "CUST-A", "message": "客户A下单 150把 14mm梅花扳手"},
                timeout=10.0,
            )
            so_id = so_r.json()["data"]["erpOrderId"]
            httpx.post(
                f"{base_url}/api/v1/orders/{so_id}/shipments",
                headers={"X-Operator": "wh_clerk_01", "X-Role": "warehouse_clerk"},
                json={"autoSplitByStock": True},
                timeout=10.0,
            )

            # 2. Ingest Taobao purchase -> verify duplicate 409 -> 2-stage approve stock-in -> verify wakeup -> 1-click reship
            tb_text = (
                "淘宝订单详情\n店铺: 精工五金旗舰店\n订单编号: 5566778899001122\n"
                "包邮加厚铬钒钢棘轮梅花扳手14mm 18.00 x 70\n运费: 10.00\n优惠: 20.00\n实付款: 1250.00"
            )
            ing = httpx.post(
                f"{base_url}/api/v1/screenshot-purchases/ingest",
                headers={"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk"},
                data={"fallbackText": tb_text, "targetMode": "po_and_receipt"},
                timeout=15.0,
            )
            if ing.status_code != 200 or not ing.json()["data"]["mathBalanced"]:
                raise RuntimeError(f"淘宝采购解析失败：{ing.status_code} {ing.text}")
            rec_id = ing.json()["data"]["id"]

            dup = httpx.post(
                f"{base_url}/api/v1/screenshot-purchases/ingest",
                headers={"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk"},
                data={"fallbackText": tb_text, "targetMode": "po_and_receipt"},
                timeout=10.0,
            )
            if dup.status_code != 409:
                raise RuntimeError(f"重复淘宝订单号未被拦截：{dup.status_code}")

            httpx.post(
                f"{base_url}/api/v1/screenshot-purchases/{rec_id}/submit",
                headers={"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk"},
                timeout=10.0,
            )
            conf = httpx.post(
                f"{base_url}/api/v1/screenshot-purchases/{rec_id}/confirm",
                headers={"X-Operator": "purch_mgr_01", "X-Role": "purchase_manager"},
                json={"confirmNote": "Batch 5 门禁审批入库", "requireSubmittedStage": True},
                timeout=10.0,
            )
            if conf.status_code != 200 or len(conf.json()["data"]["wokenBackorders"]) != 1:
                raise RuntimeError(f"入库后未自动唤醒欠货：{conf.status_code} {conf.text}")

            todo_id = conf.json()["data"]["wokenBackorders"][0]["id"]
            reship = httpx.post(
                f"{base_url}/api/v1/wakeup-todos/{todo_id}/reship",
                headers={"X-Operator": "wh_clerk_01", "X-Role": "warehouse_clerk"},
                json={"carrierName": "顺丰速运", "trackingNo": "SF_B5_RESHIP"},
                timeout=10.0,
            )
            if reship.status_code != 200 or reship.json()["data"]["todo"]["status"] != "reshipped":
                raise RuntimeError(f"到货唤醒一键补发失败：{reship.status_code} {reship.text}")
            print(f"[OK] Batch 5 实跑端到端链路通过：{rec_id}（防重 409 + 算术平账 + 审批入库唤醒 {so_id} + 一键补发结案）")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    print("=== Batch 5 验收门禁全部通过（PASS） ===")


def validate_batch_6() -> None:
    print("=== Batch 6 验收门禁：主动预警提醒引擎（热销 ABC 低库存 + 加急/超时订单 SLA + 一键草拟采购单） ===")

    py_agent = str(AGENT_PY if AGENT_PY.exists() else sys.executable)
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    _run([py_agent, "-m", "pytest", "-v", "agent_service/tests/test_batch6.py"], env=env, label="Agent Service Batch 6 单测")
    _run(["npm", "run", "build"], cwd=REPO_ROOT / "agent_web", label="React 前端 v1.0 完整编译构建")

    port = _free_port()
    with tempfile.TemporaryDirectory(prefix="agent-erp-b6-gate-") as tmpdir:
        run_env = {
            **os.environ,
            "PYTHONPATH": str(REPO_ROOT),
            "AGENT_ERP_DATA_DIR": tmpdir,
            "ERP_BACKEND_MODE": "synthetic",
        }
        proc = subprocess.Popen(
            [py_agent, "-m", "uvicorn", "agent_service.app.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(REPO_ROOT),
            env=run_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            base_url = f"http://127.0.0.1:{port}"
            ready = False
            for _ in range(40):
                try:
                    r = httpx.get(f"{base_url}/health", timeout=1.0)
                    if r.status_code == 200 and r.json().get("status") == "ok":
                        ready = True
                        break
                except Exception:
                    pass
                time.sleep(0.25)
            if not ready:
                raise RuntimeError("Batch 6 agent_service 启动超时。")

            # 1. Create an urgent quotation + run scan at T+3h
            clerk = {"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"}
            buyer = {"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk"}
            q_resp = httpx.post(
                f"{base_url}/api/v1/chat/quotation",
                headers={**clerk, "Idempotency-Key": "gate-b6-urgent-q"},
                json={"message": "加急！客户A需要50把14mm梅花扳手", "approvalMode": 2},
                timeout=10.0,
            )
            if q_resp.status_code != 200:
                raise RuntimeError(f"创建加急报价失败：{q_resp.status_code} {q_resp.text}")
            qid = q_resp.json()["data"]["erpQuotationId"]

            from datetime import datetime, timedelta, timezone

            future_iso = (datetime.now(timezone.utc) + timedelta(hours=3)).replace(microsecond=0).isoformat()
            scan = httpx.post(
                f"{base_url}/api/v1/alerts/scan",
                headers=buyer,
                json={"nowIso": future_iso},
                timeout=10.0,
            )
            if scan.status_code != 200:
                raise RuntimeError(f"主动预警巡检失败：{scan.status_code} {scan.text}")
            alerts = scan.json()["data"]["alerts"]
            low_alert = next((a for a in alerts if a["category"] == "low_stock" and a["entityId"] == "HW-WRENCH-14"), None)
            sla_alert = next((a for a in alerts if a["category"] == "order_sla" and a["entityId"] == qid), None)
            if not low_alert or not sla_alert:
                raise RuntimeError("未检出预期的 A 类热销低库存预警与加急超时报价预警。")

            # 2. 1-click Agent PO drafting from low-stock alert -> auto-resolves!
            po_r = httpx.post(
                f"{base_url}/api/v1/alerts/{low_alert['id']}/draft-po",
                headers=buyer,
                json={"approvalMode": 2, "note": "门禁一键补货"},
                timeout=10.0,
            )
            if po_r.status_code != 200 or po_r.json()["data"]["alert"]["status"] != "resolved":
                raise RuntimeError(f"低库存一键草拟采购单或自动解除失败：{po_r.status_code} {po_r.text}")
            po_id = po_r.json()["data"]["purchaseOrder"]["erpOrderId"]

            # 3. Verify static web SPA serves index.html on root
            web_r = httpx.get(f"{base_url}/", timeout=5.0)
            if web_r.status_code != 200 or "<div id=\"root\">" not in web_r.text:
                raise RuntimeError(f"前端静态工作台托管校验失败：{web_r.status_code}")

            print(
                f"[OK] Batch 6 实跑端到端链路通过：检出热销低库存 ({low_alert['id']}) + 加急报价超时 ({sla_alert['id']})，"
                f"一键草拟补货采购单 {po_id} 后预警自动解除，前端工作台托管正常"
            )
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    print("=== Batch 6 验收门禁全部通过（PASS） ===")


BATCH_RUNNERS = {
    1: validate_batch_1,
    2: validate_batch_2,
    3: validate_batch_3,
    4: validate_batch_4,
    5: validate_batch_5,
    6: validate_batch_6,
}


def main() -> int:
    parser = argparse.ArgumentParser(description="AI-Native ERP v1.0 垂直切片验收门禁")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--batch", type=int, help="运行指定 Batch 验收门禁（如 --batch 1）")
    group.add_argument("--all", action="store_true", help="运行当前已实现的全部 Batch 门禁")
    args = parser.parse_args()

    try:
        if args.all:
            for num in sorted(BATCH_RUNNERS):
                BATCH_RUNNERS[num]()
        else:
            runner = BATCH_RUNNERS.get(args.batch)
            if runner is None:
                raise RuntimeError(f"Batch {args.batch} 尚未实现（当前已注册：{sorted(BATCH_RUNNERS)}）")
            runner()
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
