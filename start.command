#!/bin/zsh
# AStock Lens 一键启动/热重启脚本（双击即可运行最新服务并自动打开网页）

cd "$(dirname "$0")" || exit 1

PORT="${ASTOCK_PORT:-8686}"
HOST="${ASTOCK_HOST:-127.0.0.1}"
URL="http://${HOST}:${PORT}"

echo "======================================================"
echo "  ◈ AStock Lens · A股智能投研工作台"
echo "  访问地址: ${URL}"
echo "  关闭方式: 直接关闭本窗口或按 Ctrl + C 即可安全退出"
echo "======================================================"

# 若已有旧版后台进程占用端口，自动平滑重启以加载最新后端代码
if curl -s "${URL}/api/health" >/dev/null 2>&1; then
  echo "🔄 检测到旧服务正在运行，正在自动重启以加载最新功能..."
  pkill -f "uvicorn app.main:app" 2>/dev/null || true
  sleep 1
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

# 后台延迟检测端口就绪后自动打开默认浏览器
(
  for _ in {1..25}; do
    if curl -s "${URL}/api/health" >/dev/null 2>&1; then
      open "${URL}"
      break
    fi
    sleep 0.5
  done
) &

export PYTHONPATH="$(pwd)/backend"
# 使用 macOS 原生 caffeinate -i 防止屏幕熄灭/锁屏后系统挂起后台定时任务
exec caffeinate -i .venv/bin/uvicorn app.main:app --app-dir backend --host "${HOST}" --port "${PORT}" --reload --reload-dir backend
