#!/bin/zsh
# AStock Lens 一键启动/热重启脚本（双击即可运行最新服务并自动打开网页）

cd "$(dirname "$0")" || exit 1
ulimit -n 65536 2>/dev/null || ulimit -n 16384 2>/dev/null || true

PORT="${ASTOCK_PORT:-8686}"
HOST="${ASTOCK_HOST:-127.0.0.1}"
URL="http://${HOST}:${PORT}"

echo "======================================================"
echo "  ◈ AStock Lens · A股智能投研工作台"
echo "  访问地址: ${URL}"
echo "  关闭方式: 直接关闭本窗口或按 Ctrl + C 即可安全退出"
echo "======================================================"

# 若已有旧版后台进程占用端口，自动平滑重启并等待旧端口彻底释放后再拉起新服务
if curl --noproxy '*' -fsS --max-time 2 "${URL}/api/health" >/dev/null 2>&1 || pgrep -f "uvicorn app.main:app" >/dev/null 2>&1; then
  echo "🔄 检测到旧服务正在运行，正在自动重启以加载最新功能..."
  pkill -f "uvicorn app.main:app" 2>/dev/null || true
  for _ in {1..12}; do
    if ! pgrep -f "uvicorn app.main:app" >/dev/null 2>&1; then
      break
    fi
    sleep 0.5
  done
  if pgrep -f "uvicorn app.main:app" >/dev/null 2>&1; then
    pkill -9 -f "uvicorn app.main:app" 2>/dev/null || true
    sleep 0.5
  fi
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "⚙️ 未找到虚拟环境 .venv，正在自动创建并安装依赖..."
  python3 -m venv .venv
  .venv/bin/pip install -r backend/requirements.txt
fi

if [ ! -f "frontend/dist/index.html" ]; then
  echo "📦 首次运行，正在编译前端界面..."
  npm --prefix frontend run build
fi

# 后台延迟检测端口真正就绪后再自动打开默认浏览器（绕过系统代理，最多等 30 秒）
(
  sleep 1
  for _ in {1..60}; do
    if curl --noproxy '*' -fsS --max-time 2 "${URL}/api/health" >/dev/null 2>&1; then
      open "${URL}/?v=$(date +%s)"
      break
    fi
    sleep 0.5
  done
) &

export PYTHONPATH="$(pwd)/backend"
# 日常稳态运行默认关闭 --reload（避免热重载瞬间触发 DuckDB 文件锁或 APScheduler 双实例竞争；开发调试请用 ./dev.command）
exec caffeinate -i .venv/bin/uvicorn app.main:app --app-dir backend --host "${HOST}" --port "${PORT}"
