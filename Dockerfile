# 阶段一：构建前端静态产物
FROM node:20-alpine AS web-builder
WORKDIR /build/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# 阶段二：运行 Python FastAPI + APScheduler 统一服务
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
COPY --from=web-builder /build/frontend/dist ./frontend/dist

VOLUME ["/app/data"]
EXPOSE 8686

ENV PYTHONPATH=/app/backend
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8686"]
