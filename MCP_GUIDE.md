# AStock Lens 自托管 MCP Server 接入指南

`backend/mcp_server.py` 将 **AStock Lens** 自身的实时行情通道、多维选股器、盘中驾驶舱、盘后复盘、跨市场估值体检、宽基 ETF 资金流、打新雷达与 7×24 快讯封装为标准 **MCP Server（stdio / JSON-RPC 2.0）**。

与依赖第三方小程序网关的方案不同，本服务 **100% 本地自托管、零每日调用配额限制、零额外依赖**，且全部工具均标注 `readOnlyHint: true`（在 Claude Code / Cursor / OpenClaw 中可免弹窗自动执行）。

## 1. 客户端配置（即拷即用）

在 Claude Code (`~/.claude.json`)、Cursor (`~/.cursor/mcp.json`) 或 OpenClaw 的 `mcpServers` 中加入：

```json
{
  "mcpServers": {
    "astock-lens": {
      "command": "/Users/taikangkang/Desktop/astock-lens_副本/.venv/bin/python",
      "args": [
        "/Users/taikangkang/Desktop/astock-lens_副本/backend/mcp_server.py"
      ]
    }
  }
}
```

## 2. 内置只读工具（8 个）

| 工具名 | 说明 |
| :--- | :--- |
| `get_a_share_realtime_quotes` | 批量查 A 股 / 场内 ETF 实时或收盘行情（支持代码或中文简称） |
| `screen_a_share_realtime_stocks` | 盘中多维实时异动选股器（支持预设策略、涨跌幅区间、成交额、换手率、振幅、板块过滤） |
| `get_intraday_cockpit` | 大盘 6 大核心指数、涨跌广度、量能预测与领涨/领跌行业 |
| `get_market_review` | 指定交易日盘后完整复盘数据与情绪温度 |
| `get_stock_valuation` | 跨市场个股基本面与分行业白盒估值体检（A 股 / 港股 / 美股） |
| `get_etf_flow` | 宽基 ETF 近期机构资金净申赎风向 |
| `get_ipo_radar` | 本周/下周新股、北交所打新与可转债日历及现金测算 |
| `search_market_news` | 7×24 财经快讯与重要标红电报检索 |

## 3. 内置 Prompt 模板（3 个）

- `/pre-market-plan`：盘前作战计划（隔夜催化 + ETF 资金风向 + 打新日历）
- `/post-market-review`：盘后全市场复盘（指数量能 + 情绪温度 + 放量主线）
- `/theme-deep-dive`：行业主题与异动标的深挖（选股扫描 + 前排估值对比 + 快讯催化）
