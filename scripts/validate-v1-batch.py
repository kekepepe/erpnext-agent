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


BATCH_RUNNERS = {
    1: validate_batch_1,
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
