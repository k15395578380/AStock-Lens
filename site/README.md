# dakang 高净值工具站（Cloudflare Pages 零成本部署）

本目录为纯静态站点，无需构建工具、无需服务器、零月费。

## 3 步上线（Cloudflare Pages + 你的免费域名）

1. 登录 Cloudflare Dashboard → 左侧 **Workers & Pages** → **Create** → **Pages** → **Connect to Git**，选择 `AStock-Lens` 仓库。
2. 构建配置：
   - **Production branch**：`feat/dakang-freeform-card`（或合并后的 `main`）
   - **Framework preset**：`None`
   - **Build command**：留空
   - **Build output directory**：`site`
3. 点 **Save and Deploy**（约 20 秒上线），随后在 **Custom domains** 里填入你的免费域名，因为域名已在 Cloudflare 托管，会自动配置 CNAME 与 HTTPS。

## 换上你自己的企微二维码与微信号

1. 把企微二维码图片保存为 `site/assets/wecom-qr.png`。
2. 编辑 `site/data/profile.json`，把 `wechat_id` 改成你的企微号或微信号。

## 每日从 AStock Lens 一键同步最新硬数据并发布

```bash
./.venv/bin/python scripts/publish_site.py --push
```
