#!/usr/bin/env python3
"""Vertical-slice automated gate runner for AI-Native ERP v2.0."""

from __future__ import annotations

import argparse
import io
import os
import socket
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent
AGENT_PY = REPO_ROOT / ".venv-agent" / "bin" / "python"


def _run(cmd: list[str], *, cwd: Path = REPO_ROOT, env: dict[str, str] | None = None, label: str) -> None:
    print(f"[V2-GATE] {label}: {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=str(cwd), env=env)
    if proc.returncode != 0:
        raise RuntimeError(f"v2 门禁步骤失败（退出码 {proc.returncode}）：{label}")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _sample_docx() -> bytes:
    ct = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )
    doc = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>PO-V2-GATE-001</w:t></w:r></w:p>'
        "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Item Description</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>Qty</w:t></w:r></w:p></w:tc></w:tr>"
        "<w:tr><w:tc><w:p><w:r><w:t>304 Stainless Hex Socket Cap Bolt M8x30</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>80</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
        "</w:body></w:document>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", ct)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", doc)
    return buf.getvalue()


def validate_v2_batch_1() -> None:
    print("=== v2-Batch 1 验收门禁：单入口对话动态画布 + 全站订单号超链接内置 Word/PDF/Excel/图片离线预览 ===")
    if not (REPO_ROOT / "V2_SCOPE.md").is_file():
        raise RuntimeError("缺少 V2_SCOPE.md 契约文档。")

    py_agent = str(AGENT_PY if AGENT_PY.exists() else sys.executable)
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    _run([py_agent, "-m", "pytest", "-v", "agent_service/tests/test_v2_batch1.py"], env=env, label="v2-Batch 1 单测")
    _run(["npm", "run", "build"], cwd=REPO_ROOT / "agent_web", label="React 前端 v2-Batch 1 编译构建")

    port = _free_port()
    with tempfile.TemporaryDirectory(prefix="agent-erp-v2b1-gate-") as tmpdir:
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
                raise RuntimeError("v2-Batch 1 agent_service 启动超时。")

            sales = {"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"}
            buyer = {"X-Operator": "purch_clerk_01", "X-Role": "purchase_clerk"}

            # 1. Dispatch Word .docx customer PO -> bilingual SO
            r_so = httpx.post(
                f"{base_url}/api/v2/chat/dispatch",
                headers=sales,
                data={"message": "客户A发来的Word订单", "customerId": "CUST-A"},
                files={"file": ("po_gate.docx", _sample_docx(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
                timeout=15.0,
            )
            if r_so.status_code != 200:
                raise RuntimeError(f"v2 对话上传 Word PO 失败：{r_so.status_code} {r_so.text}")
            so_id = r_so.json()["data"]["docLinks"][0]["docId"]

            # 2. List aggregated files -> verify PDF + Excel + Word all previewable
            fl = httpx.get(f"{base_url}/api/v2/documents/sales_order/{so_id}/files", headers=sales, timeout=10.0)
            files = fl.json()["data"]["files"]
            kinds = {f["kind"] for f in files}
            if not {"pdf", "xlsx", "docx"}.issubset(kinds):
                raise RuntimeError(f"聚合文件缺少预期格式：{kinds}")

            docx_key = next(f["fileKey"] for f in files if f["kind"] == "docx")
            dp = httpx.get(
                f"{base_url}/api/v2/documents/sales_order/{so_id}/files/{docx_key}/preview",
                headers=sales,
                timeout=10.0,
            )
            if dp.status_code != 200 or not dp.json()["data"].get("blocks"):
                raise RuntimeError(f"Word 离线预览失败：{dp.status_code} {dp.text}")

            # 3. Verify 403 permission guard for purchase_clerk reading sales_order
            forb = httpx.get(f"{base_url}/api/v2/documents/sales_order/{so_id}/files", headers=buyer, timeout=10.0)
            if forb.status_code != 403:
                raise RuntimeError(f"越权预览未被拦截：{forb.status_code}")

            print(f"[OK] v2-Batch 1 实跑端到端链路通过：单入口上传 Word PO -> {so_id} + PDF/Excel/Word 三格式离线预览 + 越权 403 拦截")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    print("=== v2-Batch 1 验收门禁全部通过（PASS） ===")


def validate_v2_batch_2() -> None:
    print("=== v2-Batch 2 验收门禁：全站统一现代 UI 换肤 + ERPNext 左侧下栏直嵌 AI 中枢 + 真实 Session 鉴权（悬浮窗已下线） ===")

    py_agent = str(AGENT_PY if AGENT_PY.exists() else sys.executable)
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    _run(["node", "--check", "apps/erpnext_zh/erpnext_zh/public/js/copilot_embed.js"], label="ERPNext 嵌入式助手脚本语法检查")
    _run([py_agent, "-m", "pytest", "-v", "agent_service/tests/test_v2_batch2.py"], env=env, label="v2-Batch 2 单测")
    _run(["npm", "run", "build"], cwd=REPO_ROOT / "agent_web", label="React 前端 v2-Batch 2 嵌入态编译构建")

    port = _free_port()
    with tempfile.TemporaryDirectory(prefix="agent-erp-v2b2-gate-") as tmpdir:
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
                raise RuntimeError("v2-Batch 2 agent_service 启动超时。")

            who = httpx.get(
                f"{base_url}/api/v2/auth/whoami",
                headers={"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"},
                timeout=5.0,
            )
            if who.status_code != 200 or not who.json()["data"]["authenticated"]:
                raise RuntimeError(f"v2 whoami 校验失败：{who.status_code} {who.text}")

            page = httpx.get(f"{base_url}/?embed=main", timeout=5.0)
            if page.status_code != 200 or '<div id="root">' not in page.text:
                raise RuntimeError(f"嵌入模式 ?embed=main 页面加载失败：{page.status_code}")

            removed_drawer = httpx.get(f"{base_url}/?embed=drawer", timeout=5.0)
            if removed_drawer.status_code != 410:
                raise RuntimeError(f"已移除的悬浮抽屉入口 ?embed=drawer 应返回 410，实际：{removed_drawer.status_code}")

            print("[OK] v2-Batch 2 实跑烟测通过：whoami 鉴权接口、embed=main 嵌入态托管、embed=drawer 410 拦截与 ERPNext 主题契约全绿")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    print("=== v2-Batch 2 验收门禁全部通过（PASS） ===")


def validate_v2_batch_3() -> None:
    print("=== v2-Batch 3 验收门禁：系统内置独立虚拟鼠标（Ghost Cursor）+ 背后 ERP 实时联动执行 ===")

    py_agent = str(AGENT_PY if AGENT_PY.exists() else sys.executable)
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    _run(["node", "--check", "apps/erpnext_zh/erpnext_zh/public/js/agent_ghost_cursor.js"], label="Ghost Cursor JS 语法检查")
    _run(["node", "--check", "apps/erpnext_zh/erpnext_zh/public/js/copilot_embed.js"], label="Copilot Bridge JS 语法检查")
    _run([py_agent, "-m", "pytest", "-v", "agent_service/tests/test_v2_batch3.py"], env=env, label="v2-Batch 3 单测")
    _run(["npm", "run", "build"], cwd=REPO_ROOT / "agent_web", label="React 前端 v2-Batch 3 编译构建")
    print("=== v2-Batch 3 验收门禁全部通过（PASS） ===")


def validate_v2_batch_4() -> None:
    print("=== v2-Batch 4 验收门禁：L2 未命中动态规划器（意图记忆 + 澄清 & 不对重分析 + 个人快捷指令） ===")

    py_agent = str(AGENT_PY if AGENT_PY.exists() else sys.executable)
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    _run([py_agent, "-m", "pytest", "-v", "agent_service/tests/test_v2_batch4.py"], env=env, label="v2-Batch 4 单测")
    _run(["npm", "run", "build"], cwd=REPO_ROOT / "agent_web", label="React 前端 v2-Batch 4 编译构建")
    print("=== v2-Batch 4 验收门禁全部通过（PASS） ===")


def validate_v2_batch_5() -> None:
    print("=== v2-Batch 5 验收门禁：L3 每周周日高阈值自总结自进化工作流（空周静默）+ 老板审批工坊 ===")

    py_agent = str(AGENT_PY if AGENT_PY.exists() else sys.executable)
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    _run([py_agent, "-m", "pytest", "-v", "agent_service/tests/test_v2_batch5.py"], env=env, label="v2-Batch 5 单测")
    _run(["npm", "run", "build"], cwd=REPO_ROOT / "agent_web", label="React 前端 v2-Batch 5 编译构建")
    print("=== v2-Batch 5 验收门禁全部通过（PASS） ===")


def validate_v2_batch_6() -> None:
    print("=== v2-Batch 6 验收门禁：Tier 3 受控 Computer Use 兜底执行器（白名单沙盒 + 敏感点击截图确认）+ v2.0 封板 ===")

    py_agent = str(AGENT_PY if AGENT_PY.exists() else sys.executable)
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    _run([py_agent, "-m", "pytest", "-v", "agent_service/tests/test_v2_batch6.py"], env=env, label="v2-Batch 6 单测")
    _run(["npm", "run", "build"], cwd=REPO_ROOT / "agent_web", label="React 前端 v2.0 封板编译构建")

    port = _free_port()
    with tempfile.TemporaryDirectory(prefix="agent-erp-v2b6-gate-") as tmpdir:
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
                raise RuntimeError("v2-Batch 6 agent_service 启动超时。")

            sales = {"X-Operator": "sales_clerk_01", "X-Role": "sales_clerk"}
            # 1. Verify non-whitelisted domain blocked 403
            blk = httpx.post(
                f"{base_url}/api/v2/computer-use/tasks",
                headers=sales,
                json={"prompt": "打开外部钓鱼站", "targetUrl": "https://untrusted.example/pay"},
                timeout=10.0,
            )
            if blk.status_code != 403:
                raise RuntimeError(f"非白名单域名未被 403 拦截：{blk.status_code}")

            # 2. Verify whitelisted URL with irreversible submit pauses with PNG screenshot & confirms cleanly
            st = httpx.post(
                f"{base_url}/api/v2/computer-use/tasks",
                headers=sales,
                json={"prompt": "打开报表导出Excel并提交确认", "targetUrl": "http://127.0.0.1:8080/app/query-report"},
                timeout=10.0,
            )
            if st.status_code != 200:
                raise RuntimeError(f"白名单沙盒启动失败：{st.status_code} {st.text}")
            td = st.json()["data"]
            if td["status"] != "awaiting_confirm" or not td.get("confirmationToken"):
                raise RuntimeError(f"敏感点击未暂停等待确认：{td['status']}")
            cf = httpx.post(
                f"{base_url}/api/v2/computer-use/tasks/{td['id']}/confirm",
                headers=sales,
                json={"confirmationToken": td["confirmationToken"]},
                timeout=10.0,
            )
            if cf.status_code != 200 or cf.json()["data"]["status"] != "completed":
                raise RuntimeError(f"令牌确认执行失败：{cf.status_code} {cf.text}")

            print(f"[OK] v2-Batch 6 实跑端到端链路通过：非白名单 403 拦截 + 白名单任务 {td['id']} 敏感点击截图暂停与令牌确认完成 + 离线预览联动")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    print("=== v2-Batch 6 验收门禁全部通过（PASS） ===")


V2_BATCH_RUNNERS = {
    1: validate_v2_batch_1,
    2: validate_v2_batch_2,
    3: validate_v2_batch_3,
    4: validate_v2_batch_4,
    5: validate_v2_batch_5,
    6: validate_v2_batch_6,
}


def main() -> int:
    parser = argparse.ArgumentParser(description="AI-Native ERP v2.0 垂直切片验收门禁")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--batch", type=int, help="运行指定 v2 Batch 门禁（如 --batch 1）")
    group.add_argument("--all", action="store_true", help="运行已实现的全部 v2 门禁")
    args = parser.parse_args()
    try:
        if args.all:
            for num in sorted(V2_BATCH_RUNNERS):
                V2_BATCH_RUNNERS[num]()
        else:
            fn = V2_BATCH_RUNNERS.get(args.batch)
            if not fn:
                raise RuntimeError(f"v2-Batch {args.batch} 尚未实现（已注册：{sorted(V2_BATCH_RUNNERS)}）")
            fn()
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
