# 单阶段：前端 dist 已在本地构建并随仓库携带，跳过 node 构建阶段（避免 1GB 内存 VPS 上 Vite OOM）
FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai \
    ASTOCK_HOST=0.0.0.0 \
    ASTOCK_PORT=8686

WORKDIR /app
COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt psycopg[binary]

COPY backend/ ./backend/
COPY frontend/dist/ ./frontend/dist/

VOLUME ["/app/data"]
EXPOSE 8686

ENV PYTHONPATH=/app/backend
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8686"]
