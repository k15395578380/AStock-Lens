"""每日盘前对客沟通工作台与『盘前速递』早间自动推送服务。

设计原则（严格执行『内外有别 · 事实/解读/未验证分离 · 合规稳健』）：
1. 隐私物理隔离：绝不读取或暴露用户的个人持仓成本、私人备注或游资短线黑话，全部转化为专业买方投顾书面语言。
2. 全维盘前客观底座：
   - 隔夜全球与跨资产锚点（道指/纳指/标普/恒生科技/黄金/美元兑人民币汇率/10Y中美国债）；
   - 昨夜今晨核心政策与行业电报精选（支持用户勾选/剔除要放入今日晨报的条目）；
   - 前一交易日 A 股收盘量价定格 + 今日重要宏观财经日历。
3. 三种即拿即用对客形态：
   - 📱 微信群/朋友圈精炼早报（350~450字清爽排版，一键纯文本复制）；
   - 🗣️ 分层客户 1对1 沟通口径（稳健收息型客户 vs 进取成长型客户专属话术）；
   - 🖼️ 一页式『盘前速递』高清视觉卡片（支持随时自定义栏目标题，默认『盘前速递』）。
4. 交易日 08:25 自动发邮件开关：开启后每个交易日早间自动生成对客晨报草稿直达邮箱（穿透免打扰）。
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import logging
from datetime import datetime
from typing import Any

import akshare as ak
from .http_pool import get_http_client
import pandas as pd
from sqlalchemy import desc, select

from ..datasource.akshare_source import parse_cn_num, source
from . import market_facts
from ..db import NewsItem, SessionLocal, get_setting, set_setting
from . import cache, llm, notifier
from .anti_ai_slop import ANTI_AI_SLOP_PROMPT_BLOCK, HUMAN_COMPLIANCE_FOOTER, audit_anti_ai_slop
from .data_watchdog import audit_morning_brief
from .market_calendar import is_trade_date, latest_trade_date
from .news_service import poll_telegraph_news
from .review_service import build_market_review_data
from .scenario_tracker_service import (
    build_review_verification,
    get_saved_morning_scenarios,
    record_morning_scenarios,
)
from .style_memory_service import build_few_shot_style_prompt
from .utils import clean_json, safe_round

log = logging.getLogger(__name__)

CFG_KEY = "morning_brief_config"

DEFAULT_BRIEF_CONFIG: dict[str, Any] = {
    "column_title": "盘前速递",
    "subtitle": "晨间客观资讯 · 盘面阶段定调与关键观察",
    "author_tag": "投研服务专席",
    "auto_email_enabled": False,
    "auto_email_time": "08:25",
    "compliance_footer": HUMAN_COMPLIANCE_FOOTER,
    "last_sent_date": "",
}


def get_morning_brief_config() -> dict[str, Any]:
    saved = get_setting(CFG_KEY, {}) or {}
    return {**DEFAULT_BRIEF_CONFIG, **saved}


def save_morning_brief_config(payload: dict[str, Any]) -> dict[str, Any]:
    cur = get_morning_brief_config()
    for k in ("column_title", "subtitle", "author_tag", "auto_email_time", "compliance_footer"):
        if k in payload and payload[k] is not None:
            val = str(payload[k]).strip()
            if k == "column_title" and not val:
                val = "盘前速递"
            cur[k] = val
    if "auto_email_enabled" in payload:
        cur["auto_email_enabled"] = bool(payload["auto_email_enabled"])
    set_setting(CFG_KEY, cur)
    return cur


def _custom_news_key(today_str: str | None = None) -> str:
    d = today_str or datetime.now().strftime("%Y-%m-%d")
    return f"morning_custom_news:{d}"


def list_custom_morning_news(today_str: str | None = None) -> list[dict[str, Any]]:
    items = get_setting(_custom_news_key(today_str), []) or []
    return items if isinstance(items, list) else []


def add_custom_morning_news(payload: dict[str, Any]) -> list[dict[str, Any]]:
    headline = str(payload.get("headline") or payload.get("title") or "").strip()
    detail = str(payload.get("detail") or payload.get("content") or "").strip()
    if not headline and not detail:
        raise ValueError("请输入自备线索标题或内容")
    if not headline:
        headline = detail[:42] + ("..." if len(detail) > 42 else "")
    if not detail:
        detail = headline

    today_str = datetime.now().strftime("%Y-%m-%d")
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    existing = list_custom_morning_news(today_str)
    next_id = -(len(existing) + 1)
    entry = {
        "id": next_id,
        "pub_time": str(payload.get("pub_time") or now_str).strip(),
        "source": str(payload.get("source") or "手工补充线索").strip(),
        "level": "P1",
        "sentiment": str(payload.get("sentiment") or "中性").strip() or "中性",
        "focus_category": str(payload.get("focus_category") or "产业催化与前瞻").strip(),
        "tags": [],
        "headline": headline,
        "detail": detail,
        "watchpoint": str(payload.get("watchpoint") or "").strip(),
        "sector": str(payload.get("sector") or _infer_news_sector(f"{headline} {detail}")).strip(),
        "raw_body": detail,
        "default_selected": True,
        "is_custom": True,
    }
    updated = [entry] + existing
    set_setting(_custom_news_key(today_str), updated)
    return updated


def clear_custom_morning_news(today_str: str | None = None) -> list[dict[str, Any]]:
    set_setting(_custom_news_key(today_str), [])
    return []


def distill_long_memo_to_morning_news(payload: dict[str, Any]) -> dict[str, Any]:
    """将粘贴的长篇纪要/研报或整篇公众号早报一键 AI 脱水拆条为多条合规对客资讯入池，并提取定调提示。"""
    raw_text = str(payload.get("raw_text") or "").strip()
    source_name = str(payload.get("source") or "早报/纪要脱水").strip() or "早报/纪要脱水"
    if len(raw_text) < 25:
        raise ValueError("粘贴内容过短（建议至少 25 字），短线索可直接用手工标题添加")

    sys_prompt = (
        "你是一位严谨的买方投研编辑。用户粘贴了一段电话会纪要、卖方研报，或整篇财经公众号早报（可能包含多条编号资讯、作者观点、星标引导、二维码、点赞留言等噪音）。\n"
        "请将其**清洗去噪并拆条脱水**为客观、专业、严守证券合规底线的对客晨报资讯。\n"
        "【硬性准则】：\n"
        "1. 彻底剥离公众号广告/星标提示/免责声明/留言区、卖方吹票词、游资黑话、具体个股代码及『空仓/满仓/做空/抄底』等个人喊单口吻；\n"
        "2. 若原文仅讲 1 件事，输出 1 条；若原文是包含多条要闻的整篇早报，按事件拆分为 2~8 条最具盘前价值的核心资讯（保留硬数据、会议/法案前瞻节点与产业链映射）；\n"
        "3. 100% 忠于原文事实，严禁编造原文没有的数字；\n"
        "4. 严格输出 JSON 对象（不要输出多余解释），格式如下：\n"
        '{"viewpoint_hint": "若原文含作者盘前大盘/仓位观点，转译为1句客观合规的盘面核心矛盾定调（25~65字，不含喊单词）；否则留空字符串", '
        '"items": [{"headline": "客观简明标题（14~38字，含核心主体与数据）", "detail": "客观事实与核心数据摘要（2~3句，约55~140字）", '
        '"watchpoint": "1句客观克制的盘前观察点（18~45字，讲清看什么信号或防什么误区）", '
        '"sector": "涉及行业/产业链方向", "focus_category": "产业催化与前瞻|宏观与政策|海外与大类资产", "sentiment": "利好|中性|利空"}]}'
    )
    reply, model_name = llm.chat(
        messages=[
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": f"待脱水原文：\n{raw_text[:8500]}"},
        ],
        scene="morning_client_brief",
        temperature=0.15,
    )
    cleaned = reply.strip()
    if "```" in cleaned:
        cleaned = cleaned.split("```json")[-1].split("```")[0].strip() if "```json" in cleaned else cleaned.split("```")[1].strip()
    parsed = json.loads(cleaned)

    raw_items: list[dict[str, Any]] = []
    viewpoint_hint = ""
    if isinstance(parsed, dict):
        viewpoint_hint = str(parsed.get("viewpoint_hint") or "").strip()
        if isinstance(parsed.get("items"), list):
            raw_items = [x for x in parsed["items"] if isinstance(x, dict) and x.get("headline")]
        elif parsed.get("headline"):
            raw_items = [parsed]
    elif isinstance(parsed, list):
        raw_items = [x for x in parsed if isinstance(x, dict) and x.get("headline")]

    if not raw_items:
        raise ValueError("AI 脱水解析异常，未提取到有效资讯条目，请重试")

    added_entries: list[dict[str, Any]] = []
    items_after: list[dict[str, Any]] = []
    # 逆序插入，保证原顺序排在最前
    for it in reversed(raw_items[:8]):
        sentiment = str(it.get("sentiment") or "中性").strip()
        if sentiment not in ("利好", "中性", "利空"):
            sentiment = "中性"
        items_after = add_custom_morning_news({
            "headline": str(it.get("headline") or "").strip(),
            "detail": str(it.get("detail") or "").strip(),
            "watchpoint": str(it.get("watchpoint") or "").strip(),
            "sector": str(it.get("sector") or "").strip(),
            "focus_category": str(it.get("focus_category") or "产业催化与前瞻").strip(),
            "sentiment": sentiment,
            "source": source_name,
        })
        if items_after:
            added_entries.insert(0, items_after[0])

    return clean_json({
        "ok": True,
        "model": model_name,
        "added_count": len(added_entries),
        "viewpoint_hint": viewpoint_hint,
        "distilled": added_entries[0] if added_entries else None,
        "added_items": added_entries,
        "items": items_after,
    })


def _fetch_global_overnight_anchors() -> list[dict[str, Any]]:
    """获取隔夜外盘与跨市场关键锚点（东财全球指数 + 人民币汇率 + 场内跨市场ETF兜底）。"""
    anchors: list[dict[str, Any]] = []
    wanted_global = [
        ("道琼斯", "隔夜道指"),
        ("纳斯达克", "隔夜纳指"),
        ("标普500", "标普500"),
        ("恒生指数", "香港恒指"),
        ("恒生科技", "恒生科技"),
        ("富时中国A50", "富时A50期指"),
    ]
    try:
        gdf = cache.cached("morning:global_spot", ttl=300, fn=ak.index_global_spot_em)
        if gdf is not None and not gdf.empty:
            c_nm = next((c for c in gdf.columns if "名称" in str(c)), "名称")
            c_px = next((c for c in gdf.columns if "最新价" in str(c)), "最新价")
            c_pct = next((c for c in gdf.columns if "涨跌幅" in str(c)), "涨跌幅")
            for kw, label in wanted_global:
                hit = gdf[gdf[c_nm].astype(str).str.contains(kw, na=False)]
                if not hit.empty:
                    r0 = hit.iloc[0]
                    anchors.append({
                        "name": label,
                        "value": safe_round(parse_cn_num(r0.get(c_px)), 2),
                        "pct": safe_round(parse_cn_num(r0.get(c_pct)), 2),
                        "category": "global_index",
                    })
    except Exception as e:
        log.debug("全球指数获取降级至跨市场ETF代理: %s", e)

    # 若全球指数未返回，使用场内跨市场ETF快照优雅兜底
    if not anchors:
        try:
            q_df = cache.cached("morning:proxy_etf", ttl=300, fn=lambda: source.spot_quotes(["513100", "513180", "518880", "511260"]))
            label_map = {"513100": "纳指100映射", "513180": "恒生科技映射", "518880": "国内黄金锚", "511260": "十年国债ETF"}
            if q_df is not None and not q_df.empty:
                for r in q_df.to_dict("records"):
                    c = str(r["code"]).zfill(6)
                    anchors.append({
                        "name": label_map.get(c, c),
                        "value": safe_round(r.get("price"), 3),
                        "pct": safe_round(r.get("pct"), 2),
                        "category": "proxy_etf",
                    })
        except Exception:
            pass

    # 补充人民币汇率与10Y中债基准
    try:
        fx = cache.cached("morning:fx_usdcny", ttl=900, fn=source.macro_fx_usdcny)
        if fx:
            anchors.append({"name": "USD/CNY 汇率", "value": fx, "pct": None, "category": "fx"})
    except Exception:
        pass

    try:
        yd_df = cache.cached("morning:cn_bond_10y", ttl=1800, fn=source.macro_bond_yields)
        if yd_df is not None and not yd_df.empty:
            cn10 = safe_round(yd_df.iloc[-1].get("cn_10y"), 3)
            us10 = safe_round(yd_df.iloc[-1].get("us_10y"), 3)
            if cn10:
                anchors.append({"name": "10Y中债收益率", "value": f"{cn10}%", "pct": None, "category": "rate"})
            if us10:
                anchors.append({"name": "10Y美债收益率", "value": f"{us10}%", "pct": None, "category": "rate"})
    except Exception:
        pass

    return anchors[:8]


OVERSEAS_TENCENT_TARGETS: list[dict[str, str]] = [
    {"name": "纳斯达克", "code": "us.IXIC", "url": "https://web.ifzq.gtimg.cn/appstock/app/UsMinute/query?code=us.IXIC"},
    {"name": "标普500", "code": "us.INX", "url": "https://web.ifzq.gtimg.cn/appstock/app/UsMinute/query?code=us.INX"},
    {"name": "道琼斯", "code": "us.DJI", "url": "https://web.ifzq.gtimg.cn/appstock/app/UsMinute/query?code=us.DJI"},
    {"name": "恒生指数", "code": "hkHSI", "url": "https://web.ifzq.gtimg.cn/appstock/app/hkMinute/query?code=hkHSI"},
    {"name": "恒生科技", "code": "hkHSTECH", "url": "https://web.ifzq.gtimg.cn/appstock/app/hkMinute/query?code=hkHSTECH"},
]


def _fetch_tx_overseas_minute(item: dict[str, str]) -> dict[str, Any] | None:
    """通过腾讯极速接口获取美股三大指数与港股恒指/恒科真实 1 分钟级分时走势（零东财限流）。"""
    code = item["code"]
    resp = get_http_client().get(item["url"], headers={"User-Agent": "Mozilla/5.0"}, timeout=8.0)
    resp.raise_for_status()
    payload = resp.json()

    node = (payload.get("data") or {}).get(code) or {}
    m_data = (node.get("data") or {}).get("data") or []
    raw_dt = str((node.get("data") or {}).get("date") or "")
    qt = (node.get("qt") or {}).get(code) or []
    if not m_data:
        return None

    last_px = parse_cn_num(qt[3]) if len(qt) > 3 else None
    pre_close = parse_cn_num(qt[4]) if len(qt) > 4 else None
    pct_qt = parse_cn_num(qt[32]) if len(qt) > 32 else None
    high_px = parse_cn_num(qt[33]) if len(qt) > 33 else None
    low_px = parse_cn_num(qt[34]) if len(qt) > 34 else None

    parsed_rows: list[tuple[str, float]] = []
    for line in m_data:
        parts = str(line).strip().split(" ")
        if len(parts) < 2:
            continue
        hm = parts[0].zfill(4)
        px = parse_cn_num(parts[1])
        if px is not None:
            parsed_rows.append((f"{hm[:2]}:{hm[2:4]}", float(px)))

    if not parsed_rows:
        return None

    if not pre_close or pre_close <= 0:
        pre_close = parsed_rows[0][1]
    if not last_px:
        last_px = parsed_rows[-1][1]

    step = max(1, len(parsed_rows) // 130)
    sampled = parsed_rows[::step]
    if sampled[-1][0] != parsed_rows[-1][0]:
        sampled.append(parsed_rows[-1])

    pts = [
        {
            "t": t_str,
            "v": round(v, 2),
            "pct": round((v - pre_close) / pre_close * 100.0, 2) if pre_close else 0.0,
        }
        for t_str, v in sampled
    ]
    calc_pct = pct_qt if pct_qt is not None else (round((last_px - pre_close) / pre_close * 100.0, 2) if pre_close else 0.0)
    fmt_date = f"{raw_dt[:4]}-{raw_dt[4:6]}-{raw_dt[6:8]}" if len(raw_dt) == 8 else raw_dt

    res_obj = {
        "name": item["name"],
        "code": code,
        "session_date": fmt_date,
        "prev_close": round(float(pre_close), 2),
        "last": round(float(last_px), 2),
        "high": safe_round(high_px, 2),
        "low": safe_round(low_px, 2),
        "pct": safe_round(calc_pct, 2),
        "points": pts,
    }

    if code.startswith("hk"):
        hk_key = f"hk_last_valid_curve:{code}"
        if len(pts) >= 5 and any(abs(p.get("pct") or 0) > 0.005 for p in pts):
            set_setting(hk_key, res_obj)
        elif len(pts) < 5:
            saved_hk = get_setting(hk_key)
            if isinstance(saved_hk, dict) and len(saved_hk.get("points") or []) >= 5:
                return saved_hk
    return res_obj


def _fetch_tx_overseas_quotes_batch() -> dict[str, dict[str, Any]]:
    codes = [item["code"] for item in OVERSEAS_TENCENT_TARGETS]
    response = get_http_client().get("https://qt.gtimg.cn/q=" + ",".join(codes), timeout=8.0)
    response.raise_for_status()
    quotes = {}
    for line in response.content.decode("gbk", errors="replace").split(";"):
        key, _, value = line.strip().partition("=")
        code = key.removeprefix("v_")
        fields = value.strip('"').split("~")
        if code in codes and len(fields) >= 35:
            quotes[code] = {
                "last": parse_cn_num(fields[3]), "prev_close": parse_cn_num(fields[4]),
                "pct": parse_cn_num(fields[32]), "high": parse_cn_num(fields[33]),
                "low": parse_cn_num(fields[34]), "quote_time": fields[30],
            }
    return quotes


def _load_saved_overseas_curve(code: str):
    saved = get_setting(f"hk_last_valid_curve:{code}") if code.startswith("hk") else None
    if isinstance(saved, dict) and len(saved.get("points") or []) >= 5:
        return dict(saved, source="saved", stale=True)
    return None


def _synthesize_curve_from_quote(item, quote):
    """Display the two quoted prices without inventing intraday timestamps."""
    prev, last = quote.get("prev_close"), quote.get("last")
    if not prev or prev <= 0 or not last or last <= 0:
        return None
    pct = quote.get("pct")
    if pct is None:
        pct = round((last - prev) * 100 / prev, 2)
    return {
        **quote, "code": item["code"], "name": item["name"], "pct": pct,
        "source": "tencent_quote", "session_date": str(quote.get("quote_time") or "")[:10],
        "points": [{"t": "前收", "v": prev, "pct": 0}, {"t": "最新", "v": last, "pct": pct}],
    }


def _fetch_overseas_intraday() -> list[dict[str, Any]]:
    def _run() -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            futs = [pool.submit(_fetch_tx_overseas_minute, it) for it in OVERSEAS_TENCENT_TARGETS]
            for fut in futs:
                try:
                    r = fut.result(timeout=9)
                    if r:
                        out.append(r)
                except Exception as e:
                    log.debug("外盘分时子项异常: %s", e)
        present = {row["code"] for row in out}
        missing = [item for item in OVERSEAS_TENCENT_TARGETS if item["code"] not in present]
        if missing:
            try:
                quotes = cache.cached("morning:overseas_quotes:tx_v1", ttl=300, fn=_fetch_tx_overseas_quotes_batch)
            except Exception as exc:
                log.warning("腾讯外盘批量报价失败: %s", exc)
                quotes = {}
            for item in missing:
                code = item["code"]
                curve = _synthesize_curve_from_quote(item, (quotes or {}).get(code, {}))
                curve = curve or _load_saved_overseas_curve(code)
                if curve:
                    out.append(curve)
        order = {it["code"]: idx for idx, it in enumerate(OVERSEAS_TENCENT_TARGETS)}
        out.sort(key=lambda x: order.get(x["code"], 99))
        return out

    try:
        res = cache.cached("morning:overseas_intraday:tx_v2", ttl=300, fn=_run) or []
        if any(x.get("code", "").startswith("hk") and len(x.get("points") or []) < 2 for x in res):
            cache.set("morning:overseas_intraday:tx_v2", None, -1)
        return res
    except Exception:
        return []


def _yesterday_industry_rank(rev: dict[str, Any] | None = None) -> dict[str, list[dict[str, Any]]]:
    """优先读取上一交易日盘后复盘定格的行业涨跌榜，避免早盘 09:15~09:25 实时接口清零为 0.00%。"""
    if isinstance(rev, dict):
        rev_top = rev.get("industry_top") or []
        rev_bot = rev.get("industry_bottom") or []
        if rev_top or rev_bot:
            top_rows = [
                {"name": str(x.get("name") or ""), "pct": safe_round(x.get("pct"), 2)}
                for x in rev_top[:5]
                if x.get("name")
            ]
            bot_rows = [
                {"name": str(x.get("name") or ""), "pct": safe_round(x.get("pct"), 2)}
                for x in rev_bot[:5]
                if x.get("name")
            ]
            if top_rows and any(abs(r.get("pct") or 0) > 0.01 for r in top_rows):
                return {"top": top_rows, "bottom": bot_rows}

    try:
        df = market_facts.Fact("industry_boards").read(600, stale_on_error=False)
        if df is None or df.empty or "pct" not in df.columns:
            return {"top": [], "bottom": []}
        d = df[["name", "pct"]].dropna().sort_values("pct", ascending=False)
        rows = [{"name": str(n), "pct": safe_round(p, 2)} for n, p in zip(d["name"], d["pct"])]
        if not any(abs(r.get("pct") or 0) > 0.01 for r in rows):
            return {"top": [], "bottom": []}
        res = {"top": rows[:5], "bottom": list(reversed(rows[-5:]))}
        return res
    except Exception:
        return {"top": [], "bottom": []}


def _build_key_points(
    intraday: list[dict[str, Any]],
    anchors: list[dict[str, Any]],
    news: list[dict[str, Any]],
    rev: dict[str, Any],
    ind_rank: dict[str, list[dict[str, Any]]],
) -> list[dict[str, str]]:
    """自动提炼『今日 3 大看点』（全部基于客观数据，不做方向性承诺）。"""
    pts: list[dict[str, str]] = []
    movers = [x for x in intraday if x.get("pct") is not None] or [a for a in anchors if a.get("pct") is not None]
    if movers:
        big = max(movers, key=lambda x: abs(x["pct"]))
        avg = sum(x["pct"] for x in movers) / len(movers)
        tone = "整体偏强" if avg > 0.3 else "整体偏弱" if avg < -0.3 else "整体平稳"
        pts.append({
            "tag": "外盘",
            "title": f"隔夜外盘{tone}，{big['name']} {'+' if big['pct'] > 0 else ''}{big['pct']}% 波动最大",
            "hint": "关注对 A 股同类资产（科技 / 港股映射）的开盘情绪传导",
        })
    top_news = next((n for n in news if n.get("level") == "P1"), None) or (news[0] if news else None)
    if top_news:
        pts.append({
            "tag": "要闻",
            "title": top_news["headline"][:60],
            "hint": f"消息性质：{top_news.get('sentiment') or '中性'}，盘中观察相关板块是否有资金确认",
        })
    turnover = rev.get("total_turnover_yi")
    top_ind = (ind_rank.get("top") or [{}])[0]
    if turnover or top_ind.get("name"):
        pts.append({
            "tag": "A股",
            "title": (f"上一交易日成交约 {turnover} 亿元" if turnover else "上一交易日量能平稳")
            + (f"，{top_ind['name']} 领涨 +{top_ind['pct']}%" if top_ind.get("name") else ""),
            "hint": "今日观察领涨方向能否延续、量能是否同步放大",
        })
    return pts[:3]


def _infer_news_sector(text: str, tags: list[str] | None = None) -> str:
    """优先根据新闻正文关键词客观识别涉及行业或宏观方向，避免带出“短线题材”等内部标签。"""
    sector_rules = [
        ("半导体 / 芯片 / AI算力", ("半导体", "芯片", "集成电路", "算力", "人工智能", "AI", "大模型", "光模块", "服务器", "GPU", "AlphaSense")),
        ("新能源 / 储能 / 光伏", ("新能源", "光伏", "锂电", "储能", "风电", "电动车", "新能源汽车")),
        ("银行 / 保险 / 高股息红利", ("银行", "国有大行", "保险", "分红", "股息", "红利", "高股息")),
        ("电力 / 公用事业 / 能源", ("电力", "水电", "核电", "电网", "煤炭", "天然气", "公用事业", "Vernova")),
        ("医药生物 / 创新药", ("医药", "创新药", "医疗器械", "集采", "医保")),
        ("消费 / 汽车 / 家电", ("消费", "以旧换新", "家电", "汽车", "白酒", "零售", "文旅")),
        ("地产 / 基建 / 顺周期", ("房地产", "楼市", "基建", "建材", "钢铁", "有色", "化工", "黄金", "白银", "干散货")),
        ("宏观政策 / 货币流动性", ("央行", "降准", "降息", "LPR", "MLF", "财政", "发改委", "国务院", "证监会", "金融监管", "GDP", "CPI", "PMI", "国债", "稳定币")),
        ("海外市场 / 汇率与利率", ("美联储", "美债", "美股", "纳指", "道指", "美元", "人民币", "汇率", "关税")),
    ]
    matched: list[str] = []
    for label, kws in sector_rules:
        if any(k in text for k in kws):
            matched.append(label)
            if len(matched) >= 2:
                break
    if matched:
        return "；".join(matched)

    # 仅在正文未命中时参考公开标签，严格屏蔽内部策略/自选标签
    blocked_prefixes = ("自选:", "P1", "短线")
    blocked_exact = {"电报", "快讯", "重要", "短线题材", "核心关注", "银行/红利"}
    clean_tags = [
        str(t).strip()
        for t in (tags or [])
        if str(t).strip()
        and str(t).strip() not in blocked_exact
        and not any(str(t).strip().startswith(p) for p in blocked_prefixes)
    ]
    return " / ".join(clean_tags[:2]) if clean_tags else "宏观与市场综合"


def _is_vip_teaser_flash(headline: str, body: str) -> bool:
    """识别财联社早知道、风口研报等不点名公司的付费 VIP 引流电报。"""
    txt = f"{headline} {body}"
    vip_markers = (
        "【财联社早知道】",
        "【风口研报",
        "【盘中宝】",
        "【九点特供】",
        "【狙击龙虎榜】",
        "【电报解读】",
        "【财联社VIP",
        "【公告全知道】",
    )
    if any(m in txt for m in vip_markers):
        return True
    if "这家公司" in txt or "这家电子元器件公司" in txt:
        return True
    return False


def _is_isolated_company_flash(headline: str, body: str, tags: list[str] | None = None) -> bool:
    """识别仅涉及单一公司琐碎公告、缺乏政策/产业上下文的孤立快讯，避免客户看得莫名其妙。"""
    if tags:
        return False
    txt = f"{headline} {body}"
    macro_or_ind_kws = (
        "央行", "证监会", "发改委", "财政", "国务院", "工信部", "商务部", "部委",
        "行业", "产业", "板块", "政策", "通知", "意见", "规划", "美联储", "关税", "汇率",
        "GDP", "CPI", "PMI", "半导体", "人工智能", "新能源", "银行", "电力", "消费",
    )
    if any(k in txt for k in macro_or_ind_kws):
        return False
    company_noise_kws = ("股份有限公司", "有限公司", "股东", "减持", "增持", "质押", "辞职", "聘任", "中标", "签署合同", "回复函")
    if any(k in txt for k in company_noise_kws) and len(body) < 120:
        return True
    return False


def _extract_news_detail(headline: str, body: str) -> str:
    """保留完整的政策/事件具体内容，不强行截断成半句话。"""
    import re

    txt = (body or "").strip()
    if not txt:
        return ""
    txt = re.sub(r"^【[^】]{4,80}】\s*", "", txt)
    txt = re.sub(r"^(?:财联社|证券时报|上证报|中证报|央视新闻|新华社)?\s*\d{0,2}月?\d{0,2}日?电[，,:：]?\s*", "", txt)
    txt = txt.strip()
    if not txt or txt == headline.strip():
        return ""
    if headline and txt.startswith(headline[:12]) and len(txt) > len(headline) + 12:
        rest = txt[len(headline):].lstrip("，,。.:：;； ")
        if len(rest) >= 10:
            txt = rest
    if len(txt) <= 220:
        return txt
    sents = [s.strip() for s in re.split(r"[。；]", txt) if s.strip()]
    picked: list[str] = []
    total = 0
    for s in sents:
        if total + len(s) > 220 and picked:
            break
        picked.append(s)
        total += len(s) + 1
    out = "。".join(picked)
    if out and not out.endswith(("。", "！", "？")):
        out += "。"
    return out or txt[:220]


def _is_low_value_tick_flash(headline: str, body: str) -> bool:
    """识别纯报价跳动、单句口水话等低信息量快讯，避免顶掉重点政策与产业新闻。"""
    txt = f"{headline} {body}".strip()
    tick_kws = (
        "现货黄金", "现货白银", "纽约期金", "纽约期银", "COMEX", "WTI原油", "布伦特原油",
        "波罗的海干散货", "美元指数", "富时中国A50", "日内涨", "日内跌", "现报", "失守", "站上",
    )
    if any(k in txt for k in tick_kws) and len(body) < 110:
        return True
    if len(body) < 48 and not any(k in txt for k in ("央行", "证监会", "发改委", "国务院", "财政", "工信部", "商务部", "美联储", "降准", "降息", "政策")):
        return True
    return False


def _score_news_importance(headline: str, body: str, level: str) -> int:
    """综合评级、政策/产业含金量与正文完整度打分，保证重点资讯不被普通快讯冲掉。"""
    score = 100 if level == "P1" else 60 if level == "P2" else 20
    txt = f"{headline} {body}"
    policy_kws = (
        "央行", "证监会", "发改委", "财政", "国务院", "工信部", "商务部", "金融监管",
        "美联储", "降准", "降息", "LPR", "MLF", "政策", "规划", "意见", "通知", "实施方案",
        "产业", "行业", "半导体", "芯片", "人工智能", "AI", "算力", "新能源", "储能",
        "银行", "保险", "高股息", "电力", "消费", "以旧换新", "地产", "GDP", "CPI", "PMI",
    )
    if any(k in txt for k in policy_kws):
        score += 25
    if len(body) >= 90:
        score += 10
    if _is_low_value_tick_flash(headline, body):
        score -= 50
    return score


def _fetch_overnight_public_news(limit: int = 30, force: bool = False, allow_sync_ai: bool = False) -> tuple[list[dict[str, Any]], bool]:
    """委托独立精选与质检模块返回适合对客的重点政策与产业资讯。"""
    from .morning_news_curator import get_curated_morning_news_with_status

    return get_curated_morning_news_with_status(limit=limit, force=force, allow_sync_ai=allow_sync_ai)


def _fetch_today_macro_events(today_str: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    try:
        df = cache.cached(f"morning:econ_cal:{today_str}", ttl=3600, fn=lambda: source.economic_calendar_baidu(today_str))
        if df is not None and not df.empty:
            c_tm = next((c for c in df.columns if "时间" in str(c)), None)
            c_area = next((c for c in df.columns if "地区" in str(c) or "国家" in str(c)), None)
            c_ev = next((c for c in df.columns if "事件" in str(c) or "指标" in str(c)), None)
            c_imp = next((c for c in df.columns if "重要" in str(c)), None)
            for r in df.to_dict("records"):
                area = str(r.get(c_area) or "") if c_area else ""
                if area and not any(k in area for k in ("中国", "美国", "欧元")):
                    continue
                ev_txt = str(r.get(c_ev) or "").strip() if c_ev else ""
                if not ev_txt or ev_txt == "nan":
                    continue
                events.append({
                    "time": str(r.get(c_tm) or "")[:5] if c_tm else "",
                    "region": area,
                    "event": ev_txt,
                    "importance": str(r.get(c_imp) or "") if c_imp else "",
                })
                if len(events) >= 6:
                    break
    except Exception:
        pass
    return events


def _build_rule_morning_verdict(
    temp: int,
    turnover_yi: float | None,
    diff_pct: float | None,
    sh_pct: float,
    themes: list[str],
    anchors: list[dict[str, Any]],
    selected_news: list[dict[str, Any]],
    today_events: list[dict[str, Any]],
) -> tuple[str, str, list[str], str]:
    """生成黄金三段式（当前盘面定调 + 今日核心变量 + 关键观察路标），不凑绿黄红三态、不两头和稀泥。"""
    t_str = f"成交约 {turnover_yi:.0f} 亿元" if turnover_yi else "交投结构分化"
    th_str = "、".join(themes[:3]) if themes else "当日真实领涨主线"
    vd = float(diff_pct) if diff_pct is not None else 0.0

    # 1. 当前盘面定调（态度鲜明地钉死当前水温与总基调）
    if sh_pct <= -0.7 or temp < 34:
        vol_hint = "放量释放调整压力" if vd >= 6 else "尚未出现极致缩量与恐慌盘出清"
        stage_verdict = (
            f"上一交易日市场明显调整（{t_str}，情绪温度 {temp}℃），当前{vol_hint}，"
            "盘面以防守控回撤为主，单边走弱没行情的方向直接放一边，不急着左侧接飞刀。"
        )
    elif temp >= 70:
        stage_verdict = (
            f"市场交投情绪处于高位活跃区（{t_str}，情绪温度 {temp}℃），做多共识较强但局部一致预期偏满，"
            "当前处于去弱留强阶段，主线核心筹码拿稳，早盘一致高开时别追后排。"
        )
    else:
        stage_verdict = (
            f"当前大盘处于存量震荡与结构轮动阶段（{t_str}，情绪温度 {temp}℃，活跃方向集中在 {th_str}），"
            "指数上下空间受量能约束，节奏上坚持『重真实催化、买分歧不追一致』。"
        )

    # 2. 今日核心变量（只抓隔夜最大外盘扰动 + 今日最重磅资讯/日历）
    var_parts: list[str] = []
    movers = [a for a in anchors if a.get("pct") is not None]
    if movers:
        big = max(movers, key=lambda x: abs(float(x["pct"])))
        var_parts.append(f"隔夜 {big['name']} {'+' if big['pct'] > 0 else ''}{big['pct']}% 对 A 股映射板块的开盘情绪传导")
    if selected_news:
        var_parts.append(f"核心消息面聚焦「{selected_news[0]['headline'][:34]}」")
    if today_events:
        e0 = today_events[0]
        var_parts.append(f"今日日历关注 {e0.get('time', '')} {e0.get('region', '')}{e0.get('event', '')}".strip())
    key_variables = "；".join(var_parts[:2]) + "。" if var_parts else "隔夜外围消息面相对平稳，今日核心变量回归场内成交量能变化与主线资金回流力度。"

    # 3. 关键观察与应对路标（只给真正值得盯的 2~3 个硬信号，严禁硬塞红利底仓或机械企稳套话）
    if sh_pct <= -0.7 or temp < 34:
        watch_signals = [
            f"盘面承接锚点：只看早盘抛压释放后，宽基 ETF 或 {th_str} 能否带量把上涨家数拉起来；无右侧信号的弱势板块直接跳过不硬看。",
            "仓位纪律：已连续回调的低位方向不情绪化追杀减仓，真要优化仓位留到修复反抽阳线时顺势做减法；单根反抽阳线也不急着追高加回。",
        ]
    else:
        watch_signals = [
            f"量能与主线验证：盯紧早盘前 30 分钟量能较昨日（{f'{turnover_yi:.0f}亿' if turnover_yi else '基准量'}）是否有效放大，以及【{th_str}】有无实质订单或政策增量接力。",
            "盘中应对节奏：只围绕有真实催化的活跃方向做分歧低吸，严防日内纯概念脉冲追高；没走出趋势的弱势方向先放一边。",
        ]
    return stage_verdict, key_variables, watch_signals, th_str


def _compose_structured_client_copy(
    cfg: dict[str, Any],
    date_label: str,
    anchors: list[dict[str, Any]],
    selected_news: list[dict[str, Any]],
    rev: dict[str, Any],
    today_events: list[dict[str, Any]],
) -> dict[str, Any]:
    """生成零延迟、100% 合规且观点鲜明的三套默认对客沟通成品（黄金三段式）。"""
    col_title = cfg.get("column_title") or "盘前速递"
    footer = cfg.get("compliance_footer") or DEFAULT_BRIEF_CONFIG["compliance_footer"]

    # 1. 隔夜速览句
    anc_parts: list[str] = []
    for a in anchors[:5]:
        if a.get("pct") is not None:
            sign = "+" if a["pct"] > 0 else ""
            anc_parts.append(f"{a['name']} {sign}{a['pct']}%")
        elif a.get("value") is not None:
            anc_parts.append(f"{a['name']} {a['value']}")
    anc_line = " ｜ ".join(anc_parts) if anc_parts else "隔夜外盘整体平稳运行，汇率与长端利率维持窄幅震荡。"

    # 2. 上一交易日A股客观复盘句
    idxs = rev.get("indices") or []
    idx_parts = [f"{x['name']} {'+' if (x.get('pct') or 0) > 0 else ''}{x.get('pct')}%" for x in idxs[:3] if x.get("pct") is not None]
    idx_line = "、".join(idx_parts) if idx_parts else "主要宽基指数窄幅震荡"
    sh_node = next((x for x in idxs if "上证" in str(x.get("name"))), {})
    sh_pct = float(sh_node.get("pct") or 0.0)
    temp = int((rev.get("sentiment") or {}).get("temperature") or 50)
    turnover_yi = rev.get("total_turnover_yi")
    diff_pct = rev.get("turnover_diff_pct")
    themes = [x.get("name") for x in (rev.get("main_themes") or [])[:3] if x.get("name")]

    rule_verdict, rule_vars, rule_signals, themes_text = _build_rule_morning_verdict(
        temp=temp,
        turnover_yi=turnover_yi,
        diff_pct=diff_pct,
        sh_pct=sh_pct,
        themes=themes,
        anchors=anchors,
        selected_news=selected_news,
        today_events=today_events,
    )

    saved_m = get_saved_morning_scenarios(date_label) or {}
    saved_m_mode = str(saved_m.get("source_mode") or "")
    use_saved_m = saved_m_mode in ("custom", "ai") and bool(saved_m.get("stage_verdict") or saved_m.get("watch_signals"))
    if use_saved_m and saved_m_mode == "ai":
        m_blob = "\n".join([
            str(saved_m.get("stage_verdict") or ""),
            str(saved_m.get("key_variables") or ""),
            *[str(x) for x in (saved_m.get("watch_signals") or [])],
        ])
        m_chk = audit_anti_ai_slop(m_blob)
        if not m_chk["passed"]:
            log.info("盘前速递 %s 旧版 AI 情景归档命中反AI腔规则 %s，自动回退干净规则基线", date_label, m_chk["hits"])
            use_saved_m = False
    if use_saved_m:
        stage_verdict = str(saved_m.get("stage_verdict") or rule_verdict).strip()
        key_variables = str(saved_m.get("key_variables") or rule_vars).strip()
        watch_signals = [str(x).strip() for x in (saved_m.get("watch_signals") or []) if str(x).strip()] or rule_signals
    else:
        stage_verdict, key_variables, watch_signals = rule_verdict, rule_vars, rule_signals

    # 3. 核心资讯提炼
    news_lines = []
    for i, n in enumerate(selected_news[:5]):
        s_tag = "📈[偏暖]" if n.get("sentiment") == "利好" else "⚠️[审慎]" if n.get("sentiment") == "利空" else "📌[重点]" if n.get("level") == "P1" else "•"
        line = f"{i+1}. {s_tag} {n['headline']}"
        if n.get("detail"):
            line += f"\n   具体内容：{n['detail']}"
        if n.get("watchpoint"):
            line += f"\n   盘前观察：{n['watchpoint']}"
        if n.get("sector"):
            line += f"\n   涉及行业/方向：{n['sector']}"
        src_str = str(n.get("source") or "公开电报").strip()
        pt_str = str(n.get("pub_time") or "").strip()[:16]
        if src_str or pt_str:
            line += f"\n   出处：{src_str}" + (f" · {pt_str}" if pt_str else "")
        news_lines.append(line)
    if not news_lines:
        news_lines = ["1. • 隔夜政策与消息面整体平静，市场定价重心回归国内基本面与流动性节奏。"]

    ev_line = ""
    if today_events:
        ev_items = [f"{e['time']} {e['region']}{e['event']}" for e in today_events[:3]]
        ev_line = "\n📅 【今日重点日历】：" + "；".join(ev_items)

    sig_lines = "\n".join(f"{idx + 1}. {s}" for idx, s in enumerate(watch_signals[:3]))

    from .compliance_guard import build_morning_card_hero

    card_hero = build_morning_card_hero(
        anchors=anchors,
        prev_turnover_yi=turnover_yi,
        top_sectors=[x.strip() for x in str(themes_text or "").split("、") if x.strip()],
    )

    # 形态 A：微信精炼晨报（黄金三段式：阶段定调 -> 核心变量 -> 关键观察路标）
    wechat_short = (
        f"【{card_hero['headline']}】\n"
        f"{col_title}｜{date_label}\n"
        f"🔴 【今日 30 秒核心看点】\n"
        f"▸ 外盘映射：{anc_line}\n"
        f"▸ 量价定格：上一交易日 {idx_line}"
        + (f"（成交额约 {turnover_yi} 亿）" if turnover_yi else "")
        + f"\n▸ 活跃主线：{themes_text}\n\n"
        f"🎯 【当前盘面定调】\n"
        f"{stage_verdict}\n\n"
        f"⚡ 【今日核心变量】\n"
        f"{key_variables}\n\n"
        f"👀 【关键观察与应对路标】\n"
        f"{sig_lines}\n\n"
        f"📰 【昨夜今晨重点资讯】\n"
        + "\n".join(news_lines)
        + f"{ev_line}\n"
        f"━━━━━━━━━━━━━━\n"
        f"💡 {footer}"
    )

    # 形态 B：分层客户 1对1 沟通话术
    dividend_talk = (
        f"早安！同步一下今天盘前背景：隔夜外盘（{anc_line}），国内长端利率还在低位。"
        f"咱们手里的【红利收息与银行公用底仓】，赚的不是短线题材的单日弹性，而是稳定分红现金流和低利率之间的利差安全垫。"
        f"盘面越是来回轮动，这类资产的压舱石作用越明显——收息底仓拿稳不动，遇到大盘情绪错杀砸出坑时，再按目标股息率分批慢慢接。"
    )
    growth_talk = (
        f"早安！同步一下今天盘前重点：隔夜海外科技与宏观走势（{anc_line}），场内资金近期主要绕着【{themes_text}】在做文章。"
        f"咱们盯的【硬科技与成长进取仓】，现阶段核心不是赌指数涨跌，而是把『有真实订单和业绩增速的龙头』和『纯情绪跟风股』拆开看。"
        f"今天开盘重点盯两市成交额能不能接上力：量能稳得住就继续拿住核心前排，冲高放巨量却涨不动的地方别在日内高点硬追，留好机动仓等盘中分歧再动手。"
    )

    # 形态 C：洁净晨报卡片结构（供视觉导出）
    card_spec = {
        "header_title": col_title,
        "subtitle": cfg.get("subtitle") or "晨间客观资讯 · 盘面阶段定调与关键观察",
        "author_tag": cfg.get("author_tag") or "投研服务专席",
        "date_str": date_label,
        "card_hero": card_hero,
        "anchors": anchors[:6],
        "facts_bullets": [n["headline"] for n in selected_news[:4]],
        "news_items": [
            {
                "tag": "重点" if n.get("level") == "P1" else (n.get("sentiment") or "资讯"),
                "title": n["headline"],
                "detail": n.get("detail") or "",
                "watchpoint": n.get("watchpoint") or "",
                "sector": n.get("sector") or "宏观与市场综合",
                "pub_time": n.get("pub_time") or "",
                "source": n.get("source") or "公开电报",
            }
            for n in selected_news[:5]
        ],
        "stage_verdict": stage_verdict,
        "key_variables": key_variables,
        "watch_signals": watch_signals[:3],
        "compliance_footer": footer,
    }

    return {
        "wechat_short": wechat_short,
        "dividend_client_script": dividend_talk,
        "growth_client_script": growth_talk,
        "card_spec": card_spec,
    }


def _is_morning_live_window(now: datetime | None = None) -> bool:
    cur = now or datetime.now()
    today_str = cur.strftime("%Y-%m-%d")
    if not is_trade_date(today_str):
        return False
    hm = cur.hour * 100 + cur.minute
    return 700 <= hm <= 940


def _morning_snapshot_sig(
    cfg: dict[str, Any],
    custom_news: list[dict[str, Any]],
    saved_sc: dict[str, Any],
    bench_date: str,
) -> str:
    raw = json.dumps(
        {
            "cfg": cfg,
            "custom_news": custom_news,
            "saved_sc": saved_sc,
            "bench_date": bench_date,
        },
        ensure_ascii=False,
        sort_keys=True,
        default=str,
    )
    return hashlib.blake2b(raw.encode("utf-8"), digest_size=12).hexdigest()


def get_morning_brief_workspace(force: bool = False) -> dict[str, Any]:
    cfg = get_morning_brief_config()
    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    custom_news = list_custom_morning_news(today_str)
    saved_sc = get_saved_morning_scenarios(today_str) or {}
    bench_date = latest_trade_date()
    is_live_win = _is_morning_live_window(now)
    frozen_key = f"morning:workspace_frozen_v1:{today_str}"
    snap_sig = _morning_snapshot_sig(cfg, custom_news, saved_sc, bench_date)

    if not force and not is_live_win:
        cached_ws = cache.get(frozen_key)
        if isinstance(cached_ws, dict) and cached_ws.get("_snapshot_sig") == snap_sig:
            return {k: v for k, v in cached_ws.items() if k != "_snapshot_sig"}

    if force:
        cache.set("morning:overseas_intraday:tx_v2", None, -1)
        cache.set(frozen_key, None, -1)

    from .ipo_radar_service import get_today_ipo_banner

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        f_intra = pool.submit(_fetch_overseas_intraday)
        f_anc = pool.submit(_fetch_global_overnight_anchors)
        f_news = pool.submit(_fetch_overnight_public_news, 30, force, force)
        f_rev = pool.submit(build_market_review_data, None, False)
        f_cal = pool.submit(_fetch_today_macro_events, today_str)
        f_ipo = pool.submit(get_today_ipo_banner)

        intraday = f_intra.result()
        anchors = f_anc.result()
        news_list, ai_pending = f_news.result()
        try:
            rev = f_rev.result()
        except Exception:
            rev = {}
        today_events = f_cal.result()
        try:
            ipo_today_banner = f_ipo.result()
        except Exception:
            ipo_today_banner = {"has_events": False, "summary_line": "", "items": []}
        ind_rank = _yesterday_industry_rank(rev)

    # 若东财全球快照受限，自动用腾讯真实分时收盘快照补齐外盘锚点
    merged_anchors: list[dict[str, Any]] = []
    for it in intraday:
        merged_anchors.append({
            "name": it["name"],
            "value": it["last"],
            "pct": it["pct"],
            "category": "global_index",
        })
    for a in anchors:
        if a["category"] in ("fx", "rate") or (a["name"] not in {x["name"] for x in merged_anchors}):
            merged_anchors.append(a)
    anchors = merged_anchors[:8]

    if custom_news:
        news_list = custom_news + [n for n in news_list if n.get("headline") not in {c.get("headline") for c in custom_news}]

    selected = [n for n in news_list if n.get("default_selected")] or news_list[:5]
    key_points = _build_key_points(intraday, anchors, selected, rev, ind_rank)
    drafts = _compose_structured_client_copy(cfg, today_str, anchors, selected, rev, today_events)
    spec = drafts["card_spec"]
    if not saved_sc:
        record_morning_scenarios(
            trade_date=today_str,
            stage_verdict=spec.get("stage_verdict") or "",
            key_variables=spec.get("key_variables") or "",
            watch_signals=spec.get("watch_signals") or [],
            source_mode="rule",
        )
    prior_verification = build_review_verification(rev) if rev else None

    payload_out = {
        "today_date": today_str,
        "benchmark_review_date": rev.get("date") or bench_date,
        "config": cfg,
        "key_points": key_points,
        "overseas_intraday": intraday,
        "global_anchors": anchors,
        "overnight_news": news_list,
        "ai_pending": ai_pending,
        "today_events": today_events,
        "ipo_today_banner": ipo_today_banner,
        "prior_verification": prior_verification,
        "yesterday_snapshot": {
            "indices": (rev.get("indices") or [])[:4],
            "total_turnover_yi": rev.get("total_turnover_yi"),
            "sentiment_temp": (rev.get("sentiment") or {}).get("temperature"),
            "main_themes": [x.get("name") for x in (rev.get("main_themes") or [])[:4] if x.get("name")],
            "industry_rank": ind_rank,
        },
        "drafts": drafts,
        "card_hero": spec.get("card_hero"),
    }
    payload_out["watchdog"] = audit_morning_brief(payload_out)
    cleaned = clean_json(payload_out)
    if not is_live_win and not ai_pending:
        cache.set(frozen_key, {**cleaned, "_snapshot_sig": snap_sig}, ttl=3600)
    return cleaned


def generate_morning_brief_ai(payload: dict[str, Any]) -> dict[str, Any]:
    """基于用户勾选的资讯条目与自定义栏目标题，调用 DeepSeek 定制高水准合规对客晨报与分层话术。"""
    ws = get_morning_brief_workspace(force=False)
    cfg = get_morning_brief_config()
    col_title = str(payload.get("column_title") or cfg.get("column_title") or "盘前速递").strip()
    custom_focus = str(payload.get("custom_focus") or "").strip()
    selected_ids = set(payload.get("selected_news_ids") or [])

    all_news = ws.get("overnight_news") or []
    picked_news = [n for n in all_news if n["id"] in selected_ids] if selected_ids else all_news[:5]

    facts_pack = {
        "晨报栏目标题": col_title,
        "今日日期": ws["today_date"],
        "隔夜外盘与汇率利率客观数据": ws["global_anchors"],
        "勾选的昨夜今晨核心资讯": [
            {
                "id": n["id"],
                "pub_time": n.get("pub_time") or "",
                "source": n.get("source") or "公开电报",
                "level": n.get("level") or "P3",
                "sentiment": n.get("sentiment") or "中性",
                "title": n["headline"],
                "raw_body": n.get("raw_body") or n.get("detail") or n["headline"],
                "watchpoint": n.get("watchpoint") or "",
                "sector_hint": n.get("sector") or "宏观与市场综合",
            }
            for n in picked_news
        ],
        "上一交易日A股收盘客观快照": ws["yesterday_snapshot"],
        "今日重点财经日历": ws["today_events"],
        "投顾今日一句话定调与侧重点": custom_focus or "鲜明指出当前盘面所处阶段与今日最大新变量，只给真正关键的观察与应对信号，绝不和稀泥凑三态",
        "合规尾巴": cfg["compliance_footer"],
    }

    sys_prompt = (
        "你是一位实战派买方首席与资深私人银行投顾主编，负责在开盘前撰写干脆、说人话、有明确主心骨且严守证券合规底线的《盘前速递》。\n"
        "【硬性写作与合规准则】：\n"
        "1. 严禁出现游资黑话、严禁推荐具体个股代码或『空仓/满仓/做空/抄底』等个人单边喊单词、严禁编造输入之外的数据；\n"
        "2. **彻底废除涨跌平两头堵的绿/黄/红三态套话**！采用实战黄金三段式：\n"
        "   - `stage_verdict`（🎯 当前盘面定调）：1~2句话（40~85字）态度鲜明地钉死市场当前所处位置、水温与总应对基调（例如急跌后未见恐慌出清与极致缩量则直接提示防守控回撤，不急着左侧接飞刀）；\n"
        "   - `key_variables`（⚡ 今日核心变量）：1~2句话（35~80字）只抓今天最影响盘面定价的 1~2 个核心增量变化（如外盘异动/交易机制变化、重磅会议或数据节点），不面面俱到；\n"
        "   - `watch_signals`（👀 关键观察与应对路标）：数组（1~3条字符串，每条28~60字，不带序号前缀），只写真正有博弈价值的量能/主线/政策验证锚点与中性仓位纪律；单边普跌、没行情的板块或大宗商品直接不提，严禁机械写「观察是否企稳」或无条件硬塞「红利底仓持有」；\n"
        "3. 针对每条勾选的核心资讯，写清『标题 + 具体内容 + 盘前观察点 + 涉及行业/方向 + 出处与时间（照抄输入）』；\n"
        "4. 请严格输出 JSON 对象（无多余解释），包含以下 7 个字段：\n"
        "   - `stage_verdict`: 字符串\n"
        "   - `key_variables`: 字符串\n"
        "   - `watch_signals`: 字符串数组（1~3条）\n"
        "   - `wechat_short`: 适合一键复制发微信群的精炼晨报（450~680字，带标题『【" + col_title + "｜日期 晨间视点】』，**必须与上面三段式完全一致**，依次包含 `🎯 【当前盘面定调】`、`⚡ 【今日核心变量】`、`👀 【关键观察与应对路标】` 以及 `📰 【昨夜今晨重点资讯】`，最后附合规尾巴）；\n"
        "   - `dividend_client_script`: 面向稳健红利收息型客户的 1对1 沟通话术（180~240字）；\n"
        "   - `growth_client_script`: 面向进取科技成长型客户的 1对1 沟通话术（180~240字）；\n"
        "   - `card_news`: 数组（对应勾选资讯，最多6条），每条含 `id`、`tag`、`title`、`detail`、`watchpoint`、`sector`。"
        + ANTI_AI_SLOP_PROMPT_BLOCK
        + build_few_shot_style_prompt(scene_type="盘前早报", max_examples=2)
    )

    raw_text, model_name = llm.chat(
        messages=[
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": f"今日盘前客观事实包：\n```json\n{json.dumps(facts_pack, ensure_ascii=False, indent=2)}\n```"},
        ],
        scene="morning_client_brief",
        temperature=0.25,
    )

    parsed: dict[str, Any] = {}
    try:
        cleaned = raw_text.strip()
        if "```" in cleaned:
            cleaned = cleaned.split("```json")[-1].split("```")[0].strip() if "```json" in cleaned else cleaned.split("```")[1].strip()
        parsed = json.loads(cleaned)
    except Exception:
        parsed = {
            "wechat_short": raw_text,
            "dividend_client_script": ws["drafts"]["dividend_client_script"],
            "growth_client_script": ws["drafts"]["growth_client_script"],
        }

    by_id = {n["id"]: n for n in picked_news}
    raw_card_news = parsed.get("card_news")
    card_news: list[dict[str, Any]] = []
    if isinstance(raw_card_news, list) and raw_card_news:
        for idx, item in enumerate(raw_card_news[:6]):
            if not isinstance(item, dict):
                continue
            orig = by_id.get(item.get("id")) or (picked_news[idx] if idx < len(picked_news) else None)
            card_news.append({
                "tag": item.get("tag") or ("重点" if orig and orig.get("level") == "P1" else (orig.get("sentiment") if orig else "资讯")),
                "title": item.get("title") or (orig["headline"] if orig else ""),
                "detail": item.get("detail") or (orig.get("detail") if orig else ""),
                "watchpoint": item.get("watchpoint") or (orig.get("watchpoint") if orig else ""),
                "sector": item.get("sector") or (orig.get("sector") if orig else "宏观与市场综合"),
                "pub_time": (orig.get("pub_time") if orig else "") or "",
                "source": (orig.get("source") if orig else "") or "公开电报",
            })

    if not card_news:
        card_news = [
            {
                "tag": "重点" if n.get("level") == "P1" else (n.get("sentiment") or "资讯"),
                "title": n["headline"],
                "detail": n.get("detail") or "",
                "watchpoint": n.get("watchpoint") or "",
                "sector": n.get("sector") or "宏观与市场综合",
                "pub_time": n.get("pub_time") or "",
                "source": n.get("source") or "公开电报",
            }
            for n in picked_news[:6]
        ]

    import re as _re

    def _clean_sig(s: Any) -> str:
        return _re.sub(r"^[\d①②③④•·.\s、]+", "", str(s or "").strip()).strip()

    out_verdict = str(parsed.get("stage_verdict") or ws["drafts"]["card_spec"].get("stage_verdict") or "").strip()
    out_vars = str(parsed.get("key_variables") or ws["drafts"]["card_spec"].get("key_variables") or "").strip()
    raw_sigs = parsed.get("watch_signals")
    if isinstance(raw_sigs, list):
        out_sigs = [_clean_sig(x) for x in raw_sigs if _clean_sig(x)][:3]
    else:
        out_sigs = ws["drafts"]["card_spec"].get("watch_signals") or []

    if out_verdict or out_sigs:
        m_gen_chk = audit_anti_ai_slop("\n".join([out_verdict, out_vars, *out_sigs]))
        if m_gen_chk["passed"]:
            record_morning_scenarios(
                trade_date=str(ws.get("today_date") or datetime.now().strftime("%Y-%m-%d")),
                stage_verdict=out_verdict,
                key_variables=out_vars,
                watch_signals=out_sigs,
                source_mode="ai",
            )
        else:
            log.warning("盘前 AI 生成情景命中反AI腔规则 %s，已禁止持久化为 ai 缓存", m_gen_chk["hits"])

    final_wechat = parsed.get("wechat_short") or ws["drafts"]["wechat_short"]
    if "当前盘面定调" not in final_wechat and "盘面阶段定调" not in final_wechat:
        sig_txt = "\n".join(f"{i + 1}. {s}" for i, s in enumerate(out_sigs))
        verdict_block = (
            f"\n\n🎯 【当前盘面定调】\n{out_verdict}\n\n"
            f"⚡ 【今日核心变量】\n{out_vars}\n\n"
            f"👀 【关键观察与应对路标】\n{sig_txt}"
        )
        if "━━━━━━━━━━━━━━\n💡" in final_wechat:
            final_wechat = final_wechat.replace("━━━━━━━━━━━━━━\n💡", f"{verdict_block.lstrip()}\n━━━━━━━━━━━━━━\n💡", 1)
        else:
            final_wechat = f"{final_wechat.rstrip()}{verdict_block}"

    return clean_json({
        "model": model_name,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "wechat_short": final_wechat,
        "dividend_client_script": parsed.get("dividend_client_script") or ws["drafts"]["dividend_client_script"],
        "growth_client_script": parsed.get("growth_client_script") or ws["drafts"]["growth_client_script"],
        "card_news": card_news,
        "stage_verdict": out_verdict,
        "key_variables": out_vars,
        "watch_signals": out_sigs,
    })


def send_morning_brief_email(manual: bool = False, custom_text: str | None = None) -> dict[str, Any]:
    """执行《盘前速递》早间邮件推送（08:25 定时自动触发或页面手动一键发邮箱）。"""
    cfg = get_morning_brief_config()
    today_str = datetime.now().strftime("%Y-%m-%d")

    if not manual:
        if not cfg.get("auto_email_enabled"):
            return {"sent": False, "reason": "盘前自动邮件开关未开启"}
        if not is_trade_date(today_str):
            return {"sent": False, "reason": f"{today_str} 为非交易日，自动跳过"}
        if cfg.get("last_sent_date") == today_str:
            return {"sent": False, "reason": f"{today_str} 盘前速递已发送过，防重复拦截"}

    ws = get_morning_brief_workspace(force=True)
    col_title = cfg.get("column_title") or "盘前速递"
    wechat_copy = custom_text or ws["drafts"]["wechat_short"]
    div_copy = ws["drafts"]["dividend_client_script"]
    gro_copy = ws["drafts"]["growth_client_script"]

    # 若配置了 AI 且为自动定时发送，优先尝试用 AI 润色一版更自然的晨报；失败则平滑降级白盒版
    if not manual and not custom_text and llm.available():
        try:
            ai_res = generate_morning_brief_ai({"column_title": col_title})
            wechat_copy = ai_res.get("wechat_short") or wechat_copy
            div_copy = ai_res.get("dividend_client_script") or div_copy
            gro_copy = ai_res.get("growth_client_script") or gro_copy
        except Exception as e:
            log.warning("盘前速递定时AI润色降级至白盒模板: %s", e)

    email_body = (
        f"### 一、可直接复制转发微信群的【{col_title}】正文\n\n"
        f"```text\n{wechat_copy}\n```\n\n"
        f"---\n### 二、1对1 分层客户沟通参考口径\n"
        f"- **🛡️ 面向稳健/红利型客户**：{div_copy}\n\n"
        f"- **🚀 面向进取/成长型客户**：{gro_copy}\n"
    )

    res = notifier.dispatch_notification(
        title=f"【{col_title}】{today_str} 盘前对客沟通草稿已就绪",
        body=email_body,
        level="P1",
        channels="email",
        bypass_dnd=True,  # 用户显式开启 08:25 盘前速递时，不受 08:00 免打扰限制
    )

    if res.get("sent"):
        cfg["last_sent_date"] = today_str
        set_setting(CFG_KEY, cfg)

    return clean_json({
        "ok": bool(res.get("sent")),
        "date": today_str,
        "dispatch": res,
    })


def polish_morning_viewpoint(payload: dict[str, Any]) -> dict[str, Any]:
    """根据投顾填写的一句话想法或黄金三段式草稿（阶段定调 / 核心变量 / 观察路标），调用 AI 润色为干脆、合规、有主心骨的对客书面表达。"""
    import re

    stage_verdict = str(payload.get("stage_verdict") or payload.get("interpretation") or "").strip()
    key_variables = str(payload.get("key_variables") or "").strip()
    raw_signals = payload.get("watch_signals")
    if isinstance(raw_signals, list):
        sig_list = [str(x).strip() for x in raw_signals if str(x or "").strip()]
    elif isinstance(raw_signals, str) and raw_signals.strip():
        sig_list = [ln.strip() for ln in raw_signals.splitlines() if ln.strip()]
    else:
        sig_list = []

    if not any((stage_verdict, key_variables, sig_list)):
        raise ValueError("请先填写至少一项盘面定调、核心变量或观察信号，再进行 AI 润色")

    ws = get_morning_brief_workspace(force=False)
    facts_ctx = {
        "今日日期": ws.get("today_date"),
        "隔夜外盘": [(a.get("name"), a.get("pct")) for a in (ws.get("global_anchors") or [])[:5]],
        "上一交易日快照": ws.get("yesterday_snapshot"),
        "投顾原始输入": {
            "当前盘面定调": stage_verdict,
            "今日核心变量": key_variables,
            "关键观察与应对路标": sig_list,
        },
    }
    sys_prompt = (
        "你是一位实战派买方首席与私人银行投顾主编。请将投顾填写的盘前原始想法，润色补全为干脆、说人话、有明确主心骨且符合证券合规规范的【黄金三段式观点】。\n"
        "【硬性要求】：\n"
        "1. 忠实保留投顾原有的判断立场（若投顾只写了简短定调，请结合今日外盘与昨日快照补全核心变量与 2~3 条关键观察信号）；\n"
        "2. 将『空仓/满仓/抄底/做空』等个人口语自然转译为合规专业的机构表达，严禁出现游资黑话、具体个股代码或涨跌收益承诺；\n"
        "3. 严禁写成涨跌平两头堵的和稀泥废话，严格返回 JSON 对象：\n"
        + ANTI_AI_SLOP_PROMPT_BLOCK
        + '{"stage_verdict": "🎯当前盘面定调（1~2句，40~85字）", "key_variables": "⚡今日核心变量（1~2句，35~80字）", "watch_signals": ["观察与应对信号1（28~60字，不带序号）", "观察与应对信号2"]}'
    )
    raw_text, model_name = llm.chat(
        messages=[
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": json.dumps(facts_ctx, ensure_ascii=False, indent=2)},
        ],
        scene="morning_client_brief",
        temperature=0.2,
    )
    cleaned = raw_text.strip()
    if "```" in cleaned:
        cleaned = cleaned.split("```json")[-1].split("```")[0].strip() if "```json" in cleaned else cleaned.split("```")[1].strip()
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("AI 润色返回格式异常")

    out_verdict = str(parsed.get("stage_verdict") or stage_verdict).strip()
    out_vars = str(parsed.get("key_variables") or key_variables).strip()
    p_sigs = parsed.get("watch_signals")
    if isinstance(p_sigs, list):
        out_sigs = [re.sub(r"^[\d①②③④•·.\s、]+", "", str(x).strip()).strip() for x in p_sigs if str(x or "").strip()][:3]
    else:
        out_sigs = sig_list[:3]

    record_morning_scenarios(
        trade_date=str(ws.get("today_date") or datetime.now().strftime("%Y-%m-%d")),
        stage_verdict=out_verdict,
        key_variables=out_vars,
        watch_signals=out_sigs,
        source_mode="custom",
    )
    return clean_json({
        "model": model_name,
        "stage_verdict": out_verdict,
        "key_variables": out_vars,
        "watch_signals": out_sigs,
    })
