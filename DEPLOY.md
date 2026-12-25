# AStock Lens 上传 VPS 开放客户体验 · 操作清单

## 已就绪（本地完成并验证）
- 云模式双轨隔离：匿名访客=客户看盘端（免登录），主理人入口输 `ASTOCK_ADVISOR_TOKEN` 解锁；主理人专属接口（设置/AI出稿/记忆/账本/周期研报/系统）对客户 403。
- `docker-compose.yml` 已简化为单容器 SQLite（去 Postgres），端口仅绑 127.0.0.1，公网走反代。
- 反馈通道：客户页脚「体验建议」弹窗 → `POST /api/client/feedback`（白名单放行，上限 500 条 FIFO、10 分钟去重）；主理人页脚「客户建议」查看（`/api/advisor/feedback`，客户态 403）。
- 前端已重新构建 dist（含反馈弹窗与双轨工作台）；后端全部模块 import 通过，云模式访问隔离 12 项断言 PASS。

## VPS 上线五步（Ubuntu 22.04/24.04，2C4G 起步）

### 1. 初始化
```bash
sudo timedatectl set-timezone Asia/Shanghai
sudo apt update && sudo apt install -y docker.io caddy
sudo usermod -aG docker $USER   # 重新登录生效
sudo ufw allow 80,443 && sudo ufw enable
```

### 2. 传代码（本地有未提交改动，rsync 全量同步，排除本地数据与依赖）
```bash
rsync -az --exclude .venv --exclude node_modules --exclude data/ --exclude .git ./ user@vps:/opt/astock-lens/
# 行业透视硬依赖（data/ 被 gitignore，单独带上）：
rsync -az data/ths_industry_stocks.csv user@vps:/opt/astock-lens/data/
# 不传 data/app.db（含 LLM Key/同花顺Cookie/客户档案）与 data/market.db（服务端自会回填）。
```

### 3. 令牌与启动
```bash
cd /opt/astock-lens
openssl rand -hex 24          # 生成主理人口令
echo 'ASTOCK_ADVISOR_TOKEN=<粘贴64位hex>' > .env && chmod 600 .env
docker compose up -d --build  # 首建约 5 分钟
docker compose logs -f astock-lens
```

### 4. 反代 + HTTPS（Caddy 自动签发，SSE 必须 flush_interval -1）
```
# /etc/caddy/Caddyfile
your-domain.com {
    reverse_proxy 127.0.0.1:8686 {
        flush_interval -1
    }
    log
}
```
```bash
sudo systemctl reload caddy
# 域名未解析时可先用 IP + tls internal 自签过渡
```

### 5. 验证
```bash
curl -s https://your-domain/api/health    # role=client, deploy_mode=cloud
```
- 无痕浏览器开首页 → 默认看盘端，行情/SSE 正常 3s 一帧；
- 客户态 `curl /api/settings/llm`、`/api/dakang`、`/api/theses`、`/api/periodic-reports` → 均 403；
- 页脚「主理人入口」输口令 → 解锁；页脚「体验建议」提交一条 → 主理人端「客户建议」可见；
- 交易日 15:35 后看 `/api/system/status` 盘后同步，`data/market.db` 开始积累。

## 运维备忘
- 升级：`git pull && docker compose up -d --build`（前端随构建自动重编）。
- 每日备份 crontab：`cd /opt/astock-lens && sqlite3 data/app.db ".backup /opt/backup/app-$(date +%F).db" && cp data/market.db /opt/backup/`（保留 7 份）。
- LLM Key 在 VPS 主理人端「系统设置」里配，不写进镜像/仓库；不配则客户端 AI 功能自动降级纯数据端。
- 已知取舍（`CLOUD_DEPLOY.md` 详述）：单容器 SQLite 并发上限约 20 客户，超了再切 PostgreSQL + 多 worker；镜像无 Chromium，周期研报 PDF 导出云端不可用（客户看盘端不依赖）；主理人登录无应用层限流，靠反代 `limit_req`/fail2ban。
