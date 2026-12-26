# AStock Lens VPS 部署手册（本次上线实测版）

> 记录 2026-12-25 腾讯云轻量 tokyo-vps 真实上线全过程，照此可在新机一次重建。
> 与 `CLOUD_DEPLOY.md` 的关系：本文件是**落地操作手册**（含本次踩坑与修正）；`CLOUD_DEPLOY.md` 是架构说明与域名+Nginx 备选模板。

## 本次上线实测信息（重建时对照）

| 项 | 值 |
|---|---|
| 实例 | 腾讯云轻量应用服务器 `lhins-jjuhkqo3`（名称 tokyo-vps，地域 ap-tokyo） |
| 规格 | 2 核 1GB + 2GB swap，系统盘 40G（Ubuntu 24.04） |
| 公网 IP | `43.165.136.211` |
| 部署目录 | `/opt/astock-lens`（属主 ubuntu） |
| 运行版本 | `71e1a88`（main） |
| 依赖版本 | Docker 29.1.3（apt docker.io）、Docker Compose 2.40.3（apt docker-compose-v2）、Caddy 2.6.2（apt） |
| 容器名 | `astock-lens-astock-lens-1` |
| 客户入口 | `http://43.165.136.211/`（Caddy :80 → 127.0.0.1:8686） |
| 主理人入口 | 页脚「主理人入口」，口令 = `/opt/astock-lens/.env` 的 `ASTOCK_ADVISOR_TOKEN` |

## 仓库已就绪（重建时不用再改代码）

- **云模式双轨隔离**：`ASTOCK_DEPLOY_MODE=cloud` 时匿名访客=客户看盘端（免登录），主理人专属接口（`/api/settings*`、`/api/system*`、`/api/dakang*`、`/api/theses*`、`/api/ledger*`、`/api/periodic-reports*`、`/api/research*` 等）对客户 403；主理人输 `ASTOCK_ADVISOR_TOKEN` 解锁（HttpOnly Cookie 7 天）。
- **反馈通道**：客户页脚「体验建议」→ `POST /api/client/feedback`（白名单放行，500 条 FIFO、10 分钟去重）；主理人页脚「客户建议」→ `GET /api/advisor/feedback`（客户态 403）。
- **Dockerfile 单阶段**：前端 `dist` 已构建并**随 git 跟踪**，镜像不再跑 `npm run build`（1GB 内存上 Vite 会 OOM）。⚠️ 以后改了前端，必须先本地构建再提交：
  ```bash
  cd frontend && npm run build && cd ..
  git add -f frontend/dist && git commit -m "build: frontend dist" && git push
  ```
- **docker-compose.yml**：单容器 SQLite，端口只绑 `127.0.0.1:8686`，不设 `ASTOCK_DATABASE_URL`。
- **行业映射 CSV**：`data/ths_industry_stocks.csv` 已被 git 强制跟踪（`.gitignore` 的 `data/` 不影响已跟踪文件），clone 即带。
- **已修 bug**：`db.set_setting` 加写锁 + IntegrityError 回滚改 upsert（`71e1a88`），消除盘后快讯同步 `UNIQUE constraint failed: settings.key`。
- **LLM**：出厂为未配置（`default_provider=deepseek`，各 provider 无 Key，`ai_configured=false`）。AI 功能自动降级纯数据端；需要时主理人端「系统设置 → LLM」自行填写，**不要把 Key 写进仓库/镜像/文档**。

## 五步重建

### 1. 初始化（root 或 sudo）
```bash
sudo timedatectl set-timezone Asia/Shanghai
sudo apt-get update
sudo apt-get install -y docker.io docker-compose-v2 caddy git curl
sudo usermod -aG docker ubuntu     # 重新登录后生效；本次全部命令用 sudo docker 绕开
docker --version && docker compose version && caddy version
```
> 腾讯云防火墙/ufw 需放行 80（443 视情况，见第 4 步）：`sudo ufw allow 80/tcp`。

### 2. 拉代码到 /opt/astock-lens
`/opt` 属 root，先建目录并交给 ubuntu：
```bash
sudo mkdir -p /opt/astock-lens && sudo chown -R $USER:$USER /opt/astock-lens
```
仓库是**私有**，二选一：
- **A. 用 GitHub token（本次方式）**：`export GH_TOK=<有 repo 读权限的 PAT>`，然后
  ```bash
  git clone https://k15395578380:${GH_TOK}@github.com/k15395578380/AStock-Lens.git /opt/astock-lens
  unset GH_TOK
  ```
  ⚠️ 别把 token 写成字面量粘进命令（会留在 shell 历史和网页终端回放里）。本次是网页终端 OrcaTerm 操作，事后清理了 `~/.bash_history` 里含 token 的行；更稳妥是直接 `git clone` 后 `git remote set-url origin https://github.com/k15395578380/AStock-Lens.git` 去掉内嵌 token。
- **B. 临时公开仓库**：GitHub → Settings → Danger Zone 改 public → clone 完改回 private。

确认拉对：
```bash
cd /opt/astock-lens && git log -1 --format='%h %s' && ls data/ths_industry_stocks.csv frontend/dist/index.html Dockerfile docker-compose.yml
```
期望：`71e1a88` 或更新；四个文件都在；`Dockerfile` 首行是「单阶段…」，不含 `node:20` / `npm run build`。

### 3. 令牌、构建、启动
```bash
cd /opt/astock-lens && mkdir -p data
echo "ASTOCK_ADVISOR_TOKEN=$(openssl rand -hex 24)" > .env && chmod 600 .env
cat .env                          # 记下 64 位 hex 口令，登录主理人端要用
sudo docker compose up -d --build # 单阶段 pip 安装，约 1~3 分钟
sudo docker compose ps            # astock-lens-astock-lens-1  Running
curl -s http://127.0.0.1:8686/api/health
```
> `docker compose` 一定要 `sudo`（ubuntu 用户不在 docker 组，`usermod` 需重新登录才生效）。
> 容器里没有 node 构建，所以不需要传 `frontend/node_modules`；`data/app.db`、`data/market.db` 不传，服务首启自动建空库。

期望 health（匿名=client，云模式，LLM 未配）：
```json
{"ok":true,"version":"5.0.0","access":{"deploy_mode":"cloud","role":"client","advisor_auth_required":true,"can_switch_preview":false},"ai_configured":false,"notify_configured":false,"in_dnd":false}
```

### 4. Caddy 反代（本次实测可用版）

**本次环境没有域名**，且 **443 端口被腾讯云轻量自带的 `xray-linux-amd64`（pid 1339）占用**，Caddy 一绑 :443 就 `bind: address already in use`。所以本次**只监听 :80**，HTTP 过渡：

```bash
sudo tee /etc/caddy/Caddyfile >/dev/null <<'EOF'
:80 {
	reverse_proxy 127.0.0.1:8686 {
		flush_interval -1
	}
}
EOF
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl enable --now caddy && sudo systemctl restart caddy
sudo systemctl is-active caddy
```
`flush_interval -1` 必填：不缓冲 SSE，盘中 `/api/intraday/stream`、`/api/client/quotes/stream` 才能实时推送。

> 写 Caddyfile 的坑（本次踩过）：在网页终端 OrcaTerm 里，长 base64 / 长 `printf` 会被终端折行截坏（出现过 `log` 变 `logs`、`reverse_proxy` 被截断、`:80{` 缺空格），**务必用上方 heredoc 逐行短文本写入并 `caddy validate` 验证**。

**以后有域名要上 HTTPS**（二选一）：
- 停掉占 443 的 xray 再让 Caddy 自动签证书（注意 xray 可能是腾讯云加速组件，停前确认影响）：
  ```bash
  sudo systemctl stop xray && sudo systemctl disable xray
  ```
  Caddyfile 换成：
  ```
  your-domain.com {
  	reverse_proxy 127.0.0.1:8686 {
  		flush_interval -1
  	}
  }
  ```
  `sudo systemctl reload caddy` 即自动申请 Let's Encrypt 证书（需域名解析到 43.165.136.211、80/443 放行）。
- 不便停 xray：Caddy 改用高位端口（如 `:8443 { tls internal ... }`）自签过渡，或按 `CLOUD_DEPLOY.md` 的 Nginx 模板走。

### 5. 验证清单
```bash
# 公网入口（80 反代）
curl -s http://43.165.136.211/api/health
# 容器直连备用入口（compose 只绑本机回环，公网 8686 不通属正常；本机 curl 127.0.0.1:8686 可用）
curl -s http://127.0.0.1:8686/api/health
```
- 无痕浏览器开 `http://43.165.136.211/` → 默认「私募看盘端 · 护眼版」，看盘大厅/ETF热度有数据，SSE 实时刷新；
- 客户态访问主理人接口应 403：
  ```bash
  TOK=$(grep ASTOCK_ADVISOR_TOKEN /opt/astock-lens/.env | cut -d= -f2)
  for p in /api/settings/llm /api/dakang /api/theses /api/ledger/scorecard /api/periodic-reports /api/research/overview /api/advisor/feedback; do
    echo "$p -> $(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8686$p)"; done   # 全部 403
  # 主理人态（带令牌）应 200
  curl -s -H "X-Advisor-Token: $TOK" http://127.0.0.1:8686/api/settings/llm | head -c 120
  ```
- 页脚「主理人入口」输口令解锁；「体验建议」提交一条 → 主理人端「客户建议」可见；
- 交易日 15:35 后 `/api/system/status` 有盘后同步记录，`data/market.db` 开始积累。

## 运维备忘
- 升级：`cd /opt/astock-lens && sudo docker compose up -d --build`（先 `git pull`；前端改动需按上文先本地构建并提交 dist）。
- 日志：`sudo docker logs astock-lens-astock-lens-1 --tail 80`；重启：`sudo docker compose restart`。
- 备份（crontab，保留 7 份）：`cd /opt/astock-lens && sqlite3 data/app.db ".backup /opt/backup/app-$(date +\%F).db" && cp data/market.db /opt/backup/`（`sqlite3` 需 `sudo apt install -y sqlite3`）。
- LLM：主理人端「系统设置 → LLM」配 Key（OpenAI 兼容网关选 custom，填 base_url/model/api_key）；不改镜像、不写仓库。不配则 `ai_configured:false`，客户 AI 功能降级纯数据端、零 Token 消耗。
- 已知取舍：单容器 SQLite 适合 ~20 客户以内，再大切 PostgreSQL + 多 worker（`CLOUD_DEPLOY.md`）；2C1G 靠 2GB swap 跑，内存再吃紧优先升配；镜像无 Chromium，周期研报 PDF 云端不可用（客户看盘端不依赖）；主理人登录无应用层失败限流，公网靠腾讯云防火墙/安全组或 fail2ban 兜底。
- 密码/令牌痕迹：`.env` 只在 VPS `chmod 600`；不要在文档、终端历史、GitHub 里写任何真实 token 或 API Key。
