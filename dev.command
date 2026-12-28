#!/bin/zsh
# AStock Lens 开发调试脚本（开启后端代码热重载 --reload）

cd "$(dirname "$0")" || exit 1
ulimit -n 65536 2>/dev/null || ulimit -n 16384 2>/dev/null || true

PORT="${ASTOCK_PORT:-8686}"
HOST="${ASTOCK_HOST:-127.0.0.1}"
URL="http://${HOST}:${PORT}"

if curl -s "${URL}/api/health" >/dev/null 2>&1; then
  echo "🔄 检测到已有服务运行，正在切换至开发热重载模式..."
  pkill -f "uvicorn app.main:app" 2>/dev/null || true
  sleep 1
fi

export PYTHONPATH="$(pwd)/backend"
exec .venv/bin/uvicorn app.main:app --app-dir backend --host "${HOST}" --port "${PORT}" --reload --reload-dir backend
