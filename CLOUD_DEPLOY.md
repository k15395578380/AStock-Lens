# AStock Lens 云端对客部署指南

## 架构说明（双轨隔离）
- **客户看盘端（公网默认）**：客户打开链接无需登录，直接进入纯净的「盘中看盘 / 盘后复盘 / 盘前速递 / 打新雷达（含北交资金计算器）/ 个股估值 / 行业透视 / 公开模拟盘」。
- **后端硬隔离**：云端模式下（`ASTOCK_DEPLOY_MODE=cloud`），所有主理人专属接口（系统设置与 API Key、AI 出稿与改稿、留稿确认、高净值客户档案、定时推送、模拟盘下单、主理人记忆 `/api/dakang*`、假设账本 `/api/theses`、验证账本 `/api/ledger`、周期研报 `/api/periodic-reports` 等）对未认证访客直接返回 `403`。
- **主理人端（本人专用）**：点击页面底部「主理人入口」输入 `ASTOCK_ADVISOR_TOKEN` 即可解锁对客长文、话术库、运营闭环与系统设置（写入 `HttpOnly` Cookie，7 天免重复输入）。

## VPS 初始化（Ubuntu 22.04/24.04）
```bash
sudo timedatectl set-timezone Asia/Shanghai
sudo apt update && sudo apt install -y docker.io
sudo usermod -aG docker $USER   # 重新登录后生效，或直接用 sudo docker
sudo ufw allow 80,443 && sudo ufw enable
```
上传代码（本机已有未提交改动时优先 rsync，排除数据与依赖）：
```bash
rsync -az --exclude .venv --exclude node_modules --exclude data/ --exclude frontend/dist/ --exclude .git ./ user@vps:/opt/astock-lens/
# 行业透视硬依赖文件（.gitignore 的 data/ 不会随 rsync 带上）：
rsync -az data/ths_industry_stocks.csv user@vps:/opt/astock-lens/data/
```
> `data/app.db`、`market.db` 不上传：VPS 上由服务首启自动建全新空库（`init_db` 建表 + 盘后同步回填行情）。

## 令牌与启动
```bash
cd /opt/astock-lens
mkdir -p data && [ -f data/ths_industry_stocks.csv ] || echo "缺行业映射 CSV，先 rsync"
openssl rand -hex 24                 # 生成主理人口令
cat > .env <<EOF
ASTOCK_ADVISOR_TOKEN=粘贴上面生成的64位十六进制
EOF
chmod 600 .env
docker compose up -d --build         # 首次构建约 5 分钟（node + python 两层）
docker compose logs -f astock-lens   # 看到 Uvicorn running + healthcheck 通过即可
```

## Caddy 反代（优先，自动 HTTPS）
```bash
sudo apt install -y caddy
```
`/etc/caddy/Caddyfile`：
```
your-domain.com {
    reverse_proxy 127.0.0.1:8686 {
        flush_interval -1          # SSE 实时推送必须，否则盘中推送被代理缓冲卡死
    }
    log
}
```
域名未解析前可先用 IP + `tls internal` 自签证书过渡；`certbot` 路线等价于 Nginx 模板：
```nginx
# Nginx 备选（/api/intraday/stream 与 /api/client/quotes/stream 两处都要关缓冲）
limit_req_zone $binary_remote_addr zone=api:10m rate=10r/s;

location / {
    limit_req zone=api burst=20 nodelay;
    proxy_pass http://127.0.0.1:8686;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}
location ~ ^/api/(intraday/stream|client/quotes/stream)$ {
    proxy_pass http://127.0.0.1:8686;
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_buffering off;
    proxy_cache off;
    proxy_read_timeout 3600s;
}
```
防火墙保持仅 80/443 对外；`127.0.0.1:8686` 已改绑回环（compose 不再发布公网端口）。

## 上线验证清单
1. `curl -s https://your-domain/api/health` → `ok: true`、`access.deploy_mode=cloud`、`role=client`；
2. 无痕浏览器开首页 → 默认看盘端，行情/K线正常，SSE 流约 3s 一帧；
3. 客户态 `curl https://your-domain/api/settings/llm`、`/api/dakang`、`/api/theses`、`/api/periodic-reports` → 均 403；
4. 页脚「主理人入口」输口令解锁，Cookie 7 天有效；
5. 交易日 15:35 后看 `/api/system/status` 的盘后同步记录，`data/market.db` 开始积累日线；
6. 每日备份（crontab）：`sqlite3 data/app.db ".backup /opt/backup/app-$(date +\%F).db" && cp data/market.db /opt/backup/`，保留 7 份。

## 已知取舍（体验期）
- 纯 SQLite 单容器：客户并发极低时最简；上 20 并发后切 PostgreSQL + 多 worker（当前 APScheduler 多 worker 会双跑调度器，切库时同步拆 worker）。
- 镜像内无 Chromium/weasyprint：周期研报 PDF 导出在云端不可用，客户看盘端不依赖，可忽略。
- LLM Key 一律在 VPS 主理人端「系统设置」里配，不写进镜像/仓库；不配 Key 时客户端 AI 功能自动降级为纯数据端。
- 主理人登录接口无应用层失败限流，公网靠 Nginx `limit_req`（上面模板已含）或 fail2ban 兜底。
- 客户自选股为服务端单键全局（`client_watchlist_v1`），多客户共用同一台实例时会互相覆盖；体验期建议 1-3 人，或后续开 `ASTOCK_MULTI_TENANT=1` 按租户隔离（`tenant.py` 底座已就绪，需前端带 `X-Tenant-ID`）。
