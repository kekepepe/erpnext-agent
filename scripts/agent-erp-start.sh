#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

BACKEND_PORT="${AGENT_ERP_PORT:-8096}"
WEB_PORT="${AGENT_ERP_WEB_PORT:-5173}"
DEV_MODE="${AGENT_ERP_DEV:-0}"

if [ ! -x ".venv-agent/bin/python" ]; then
  echo "[agent-erp] 正在初始化 Python 3.12 虚拟环境 (.venv-agent)..."
  PY_BIN="$(command -v python3.12 || command -v python3)"
  "$PY_BIN" -m venv .venv-agent
  .venv-agent/bin/pip install -q -r agent_service/requirements.txt
fi

if [ ! -d "agent_web/node_modules" ]; then
  echo "[agent-erp] 正在安装前端依赖 (agent_web)..."
  (cd agent_web && npm install --no-audit --no-fund)
fi

if [ "$DEV_MODE" = "1" ]; then
  echo "[agent-erp] 开发热重载模式启动中..."
  PYTHONPATH="$ROOT_DIR" .venv-agent/bin/uvicorn agent_service.app.main:app --host 127.0.0.1 --port "$BACKEND_PORT" --reload &
  BACK_PID=$!
  trap 'kill $BACK_PID 2>/dev/null || true' EXIT
  echo "[agent-erp] 后端 API: http://127.0.0.1:${BACKEND_PORT}/health"
  echo "[agent-erp] 前端开发入口: http://127.0.0.1:${WEB_PORT}"
  (cd agent_web && VITE_API_TARGET="http://127.0.0.1:${BACKEND_PORT}" npm run dev -- --port "$WEB_PORT")
else
  echo "[agent-erp] 正在构建前端静态包..."
  (cd agent_web && npm run build)
  echo "[agent-erp] 启动单入口 AI-Native ERP 工作台: http://127.0.0.1:${BACKEND_PORT}"
  echo "[agent-erp] 按 Ctrl+C 停止服务。"
  exec env PYTHONPATH="$ROOT_DIR" .venv-agent/bin/uvicorn agent_service.app.main:app --host 127.0.0.1 --port "$BACKEND_PORT"
fi
