#!/usr/bin/env python3
"""AStock Lens 自托管 MCP Server（JSON-RPC 2.0 over stdio，兼容 MCP 2024-11-05）。

特性：
- 零第三方配额限制：直接复用 AStock Lens 自有行情多源通道与本地 SQLite WAL 台账，无需外部小程序 API Key。
- 零额外依赖：纯 Python 标准库实现 stdio JSON-RPC，启动即用。
- 全只读安全注解：全部 8 个工具均标注 `readOnlyHint: true`，支持 Claude Code / Cursor / OpenClaw 免弹窗自动调用。
- 内置 3 个投研 Prompt 模板：`pre-market-plan`、`post-market-review`、`theme-deep-dive`。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

# 确保可直接作为脚本执行：`python backend/mcp_server.py`
_BACKEND_DIR = Path(__file__).resolve().parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {
    "name": "astock-lens-mcp",
    "version": "1.0.0",
}

_READ_ONLY_ANNOTATIONS = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_a_share_realtime_quotes",
        "description": "批量获取 A 股/场内 ETF 实时或最新收盘行情（现价、涨跌幅、振幅、成交额、换手率），支持 6 位代码或中文股票简称。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "symbols": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "6 位代码或股票简称列表，如 ['600519', '招商银行', '510300']",
                },
            },
            "required": ["symbols"],
        },
        "annotations": _READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "screen_a_share_realtime_stocks",
        "description": "盘中多维实时异动选股筛选器：支持按预设策略（放量主升/强势冲板/放量低吸观察/高换手活跃/成交额风向标）或涨跌幅区间、成交额、换手率、振幅、板块筛选并排序。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "preset": {
                    "type": "string",
                    "description": "可选预设：main_up / limit_surge / pullback / high_turnover / turnover_top",
                },
                "keyword": {"type": "string", "description": "代码或简称关键词"},
                "board": {"type": "string", "description": "板块：all / main / cyb / kcb / bse"},
                "min_pct": {"type": "number", "description": "最小涨跌幅(%)"},
                "max_pct": {"type": "number", "description": "最大涨跌幅(%)"},
                "min_amount_yi": {"type": "number", "description": "最小成交额(亿元)"},
                "min_turnover": {"type": "number", "description": "最小换手率(%)"},
                "min_amp": {"type": "number", "description": "最小振幅(%)"},
                "exclude_st": {"type": "boolean", "description": "是否排除 ST/退市股，默认 true"},
                "sort_by": {
                    "type": "string",
                    "description": "排序字段：amount_yi / pct / turnover / amplitude_pct / vol_ratio",
                },
                "limit": {"type": "integer", "description": "返回数量上限（1-80，默认 20）"},
            },
        },
        "annotations": _READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "get_intraday_cockpit",
        "description": "获取盘中实时看盘驾驶舱核心摘要：6 大核心指数、两市涨跌家数与涨跌停广度、预测全天成交额、领涨/领跌行业板块。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "force": {"type": "boolean", "description": "是否强制绕过缓存刷新，默认 false"},
            },
        },
        "annotations": _READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "get_market_review",
        "description": "获取指定交易日（默认最新交易日）盘后全市场复盘数据：指数表现、两市成交额变化、市场情绪温度、领涨/领跌板块与涨停梯队摘要。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "可选交易日 YYYY-MM-DD，留空自动取最新交易日"},
            },
        },
        "annotations": _READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "get_stock_valuation",
        "description": "跨市场个股基本面与分行业估值白盒体检（支持 A 股、港股、美股代码或中文简称），返回核心财务质量、PE/PB/股息率与估值分位。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "股票代码或简称，多只可用逗号分隔，如 '600036,长江电力'"},
            },
            "required": ["query"],
        },
        "annotations": _READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "get_etf_flow",
        "description": "获取宽基 ETF（沪深300/中证500/科创50/创业板等）近期机构资金净申赎风向与最新单日变动。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "window": {"type": "string", "description": "窗口期：3m / 6m / 1y，默认 3m"},
            },
        },
        "annotations": _READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "get_ipo_radar",
        "description": "获取本周/下周 A 股新股、北交所打新与可转债日历及高净值现金测算方案。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "week_offset": {"type": "integer", "description": "0=本周，1=下周，不传自动判断"},
                "bse_budget_wan": {"type": "number", "description": "北交所可用现金测算基数（万元），默认 100"},
            },
        },
        "annotations": _READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "search_market_news",
        "description": "检索 7×24 财经快讯与重要标红电报（支持关键词过滤与重要级筛选）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "q": {"type": "string", "description": "可选搜索关键词"},
                "level": {"type": "string", "description": "级别过滤：all / high，默认 all"},
                "limit": {"type": "integer", "description": "返回条数上限（1-50，默认 20）"},
            },
        },
        "annotations": _READ_ONLY_ANNOTATIONS,
    },
]

PROMPTS: list[dict[str, Any]] = [
    {
        "name": "pre-market-plan",
        "description": "盘前作战计划：汇总最新重要电报、宽基 ETF 资金风向与本周打新日历，生成当日观察重点与防守纪律。",
        "arguments": [
            {"name": "focus", "description": "可选关注方向或持仓关键词", "required": False},
        ],
    },
    {
        "name": "post-market-review",
        "description": "盘后全市场复盘：拉取全市场复盘数据、ETF 资金流与放量异动主线，输出结构化复盘摘要。",
        "arguments": [
            {"name": "date", "description": "可选交易日 YYYY-MM-DD", "required": False},
        ],
    },
    {
        "name": "theme-deep-dive",
        "description": "行业主线与异动标的深挖：用实时选股器扫描指定主题或放量主升股，并对前排标的做估值白盒体检。",
        "arguments": [
            {"name": "theme", "description": "主题或关键词，如 '半导体'、'高息银行'", "required": True},
        ],
    },
]


def _resolve_codes(symbols: list[str]) -> list[str]:
    from app.market_store import market_store

    out: list[str] = []
    seen: set[str] = set()
    for raw in symbols or []:
        s = str(raw or "").strip()
        if not s:
            continue
        m = re.search(r"(\d{6})", s)
        code = m.group(1) if m else ""
        if not code:
            hits = market_store.search_stocks(s, limit=1)
            if hits:
                code = str(hits[0]["code"]).zfill(6)
        if code and code not in seen:
            seen.add(code)
            out.append(code)
        if len(out) >= 30:
            break
    return out


def execute_tool(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    args = arguments or {}

    if name == "get_a_share_realtime_quotes":
        from app.datasource.akshare_source import is_etf_code, source

        raw_syms = args.get("symbols") or []
        if isinstance(raw_syms, str):
            raw_syms = [x for x in re.split(r"[\s,，;；]+", raw_syms) if x]
        codes = _resolve_codes(list(raw_syms))
        if not codes:
            return {"ok": True, "items": [], "note": "未识别到有效的 6 位代码或股票简称"}
        df = source.spot_quotes(codes)
        items: list[dict[str, Any]] = []
        if df is not None and not df.empty:
            for _, r in df.iterrows():
                c = str(r.get("code") or "").zfill(6)
                px = float(r["price"]) if r.get("price") is not None else None
                pre = float(r["pre_close"]) if r.get("pre_close") is not None else None
                high = float(r["high"]) if r.get("high") is not None else None
                low = float(r["low"]) if r.get("low") is not None else None
                amt = float(r["amount"]) if r.get("amount") is not None else None
                items.append(
                    {
                        "code": c,
                        "name": str(r.get("name") or c).strip(),
                        "price": px,
                        "pct": float(r["pct"]) if r.get("pct") is not None else None,
                        "amount_yi": round(amt / 1e8, 2) if (amt and amt > 0) else None,
                        "amplitude_pct": round((high - low) / pre * 100.0, 2) if (high and low and pre and pre > 0) else None,
                        "turnover": float(r["turnover"]) if r.get("turnover") is not None else None,
                        "is_etf": is_etf_code(c),
                    }
                )
        return {"ok": True, "count": len(items), "items": items}

    if name == "screen_a_share_realtime_stocks":
        from app.services.client_screener_service import screen_a_share_stocks

        return screen_a_share_stocks(
            preset=str(args.get("preset") or ""),
            keyword=str(args.get("keyword") or ""),
            board=str(args.get("board") or "all"),
            min_pct=args.get("min_pct"),
            max_pct=args.get("max_pct"),
            min_amount_yi=args.get("min_amount_yi"),
            min_turnover=args.get("min_turnover"),
            min_amp=args.get("min_amp"),
            exclude_st=bool(args.get("exclude_st", True)),
            sort_by=str(args.get("sort_by") or "amount_yi"),
            limit=int(args.get("limit") or 20),
        )

    if name == "get_intraday_cockpit":
        from app.services.cockpit_snapshot_service import get_cockpit_snapshot

        snap = get_cockpit_snapshot(force=bool(args.get("force", False)))
        return {
            "ok": True,
            "curve_date": snap.get("curve_date"),
            "indices": (snap.get("indices") or [])[:6],
            "breadth_summary": snap.get("breadth_summary") or snap.get("breadth") or {},
            "volume_summary": snap.get("volume_summary") or {},
            "up_sectors": ((snap.get("leaders") or {}).get("up_sectors") or [])[:8],
            "down_sectors": ((snap.get("leaders") or {}).get("down_sectors") or [])[:8],
        }

    if name == "get_market_review":
        from app.services.review_service import build_market_review_data

        rev = build_market_review_data(target_date=args.get("date"), force=False)
        return {
            "ok": True,
            "date": rev.get("date"),
            "indices": (rev.get("indices") or [])[:6],
            "total_turnover_yi": rev.get("total_turnover_yi"),
            "turnover_diff_pct": rev.get("turnover_diff_pct"),
            "breadth": rev.get("breadth") or {},
            "sentiment": rev.get("sentiment") or {},
            "industry_top": (rev.get("industry_top") or [])[:8],
            "industry_bottom": (rev.get("industry_bottom") or [])[:6],
            "etf_flow_summary": rev.get("etf_flow_summary") or {},
        }

    if name == "get_stock_valuation":
        from app.services.stock_research_service import analyze_client_stock_list

        q = str(args.get("query") or "").strip()
        if not q:
            return {"ok": False, "error": "缺少 query 参数"}
        res = analyze_client_stock_list(raw_text=q, force=False)
        return {"ok": True, "items": res.get("items") or [], "summary": res.get("summary") or {}}

    if name == "get_etf_flow":
        from app.services.etf_flow_service import get_etf_flow_overview

        res = get_etf_flow_overview(window=str(args.get("window") or "3m"), force=False)
        return {"ok": True, "summary": res.get("summary") or {}, "latest": (res.get("series") or [])[-5:]}

    if name == "get_ipo_radar":
        from app.services.ipo_radar_service import get_ipo_radar_workspace

        res = get_ipo_radar_workspace(
            week_offset=args.get("week_offset"),
            force=False,
            bse_budget_wan=float(args.get("bse_budget_wan") or 100.0),
        )
        return {
            "ok": True,
            "week_range": res.get("week_range"),
            "ipo_list": res.get("ipo_list") or [],
            "bse_list": res.get("bse_list") or [],
            "bond_list": res.get("bond_list") or [],
            "bse_cash_plan": res.get("bse_cash_plan") or {},
        }

    if name == "search_market_news":
        from app.services.news_service import query_news_feed

        res = query_news_feed(
            q=str(args.get("q") or ""),
            level=str(args.get("level") or "all"),
            limit=max(1, min(int(args.get("limit") or 20), 50)),
        )
        return {"ok": True, "count": len(res.get("items") or []), "items": res.get("items") or []}

    raise ValueError(f"未知工具：{name}")


def build_prompt_messages(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    args = arguments or {}
    if name == "pre-market-plan":
        focus = str(args.get("focus") or "核心宽基与主线轮动").strip()
        return {
            "description": "盘前作战计划与关注清单",
            "messages": [
                {
                    "role": "user",
                    "content": {
                        "type": "text",
                        "text": (
                            f"请依次调用 `search_market_news(level='high', limit=15)`、`get_etf_flow(window='3m')` 与 `get_ipo_radar()`，"
                            f"围绕「{focus}」整理今日盘前计划：1) 隔夜/早盘核心催化；2) 机构资金风向；3) 本周打新/现金提醒；4) 开盘观察指标与风控纪律。"
                        ),
                    },
                }
            ],
        }
    if name == "post-market-review":
        dt = str(args.get("date") or "").strip()
        dt_hint = f"（日期：{dt}）" if dt else "（最新交易日）"
        return {
            "description": "盘后全市场复盘与主线拆解",
            "messages": [
                {
                    "role": "user",
                    "content": {
                        "type": "text",
                        "text": (
                            f"请调用 `get_market_review({f'date={dt!r}' if dt else ''})`、`get_etf_flow(window='3m')` 与 "
                            f"`screen_a_share_realtime_stocks(preset='main_up', limit=15)`，输出{dt_hint}结构化盘后复盘："
                            "指数与量能变化、市场广度与情绪温度、领涨/领跌板块与主线强度、次日关键观察位。"
                        ),
                    },
                }
            ],
        }
    if name == "theme-deep-dive":
        theme = str(args.get("theme") or "科技龙头").strip()
        return {
            "description": f"行业主线深挖：{theme}",
            "messages": [
                {
                    "role": "user",
                    "content": {
                        "type": "text",
                        "text": (
                            f"请针对主题「{theme}」执行深度扫描：1) 调用 `screen_a_share_realtime_stocks(keyword={theme!r}, min_amount_yi=3, limit=15)` "
                            "或 `preset='main_up'` 找活跃标的；2) 挑选前 3 只核心标的调用 `get_stock_valuation` 做基本面与估值白盒对比；"
                            "3) 结合 `search_market_news` 梳理催化逻辑与核心风险点。"
                        ),
                    },
                }
            ],
        }
    raise ValueError(f"未知 Prompt：{name}")


def handle_jsonrpc_message(msg: dict[str, Any]) -> dict[str, Any] | None:
    """处理单条 MCP JSON-RPC 2.0 消息；通知类消息返回 None。"""
    msg_id = msg.get("id")
    method = str(msg.get("method") or "")
    params = msg.get("params") or {}

    if method == "notifications/initialized":
        return None

    try:
        if method == "initialize":
            result = {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {
                    "tools": {"listChanged": False},
                    "prompts": {"listChanged": False},
                },
                "serverInfo": SERVER_INFO,
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            tool_name = str(params.get("name") or "")
            tool_args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
            payload = execute_tool(tool_name, tool_args)
            result = {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(payload, ensure_ascii=False, default=str),
                    }
                ],
                "isError": False,
            }
        elif method == "prompts/list":
            result = {"prompts": PROMPTS}
        elif method == "prompts/get":
            p_name = str(params.get("name") or "")
            p_args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
            result = build_prompt_messages(p_name, p_args)
        else:
            if msg_id is None:
                return None
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }

        if msg_id is None:
            return None
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}
    except Exception as exc:  # noqa: BLE001
        if msg_id is None:
            return None
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32000, "message": str(exc)},
        }


def run_stdio_loop() -> None:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            err = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            sys.stdout.write(json.dumps(err, ensure_ascii=False) + "\n")
            sys.stdout.flush()
            continue

        resp = handle_jsonrpc_message(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False, default=str) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    run_stdio_loop()
