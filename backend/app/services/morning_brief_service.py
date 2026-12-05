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
import json
import logging
from datetime import datetime
from typing import Any

import akshare as ak
import httpx
import pandas as pd
from sqlalchemy import desc, select

from ..datasource.akshare_source import parse_cn_num, source
from ..db import NewsItem, SessionLocal, get_setting, set_setting
from . import cache, llm, notifier
from .data_watchdog import audit_morning_brief
from .market_calendar import is_trade_date, latest_trade_date
from .news_service import poll_telegraph_news
from .review_service import build_market_review_data
from .utils import clean_json, safe_round

log = logging.getLogger(__name__)

CFG_KEY = "morning_brief_config"

DEFAULT_BRIEF_CONFIG: dict[str, Any] = {
    "column_title": "盘前速递",
    "subtitle": "晨间客观资讯与盘面三态观察",
    "author_tag": "投研服务专席",
    "auto_email_enabled": False,
    "auto_email_time": "08:25",
    "compliance_footer": "风险提示：以上内容基于公开市场数据与客观资讯整理，仅作日常市场交流参考，不构成任何具体证券的投资建议或收益承诺。",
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
        "tags": [],
        "headline": headline,
        "detail": detail,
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
                for _, r in q_df.iterrows():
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
    with httpx.Client(timeout=8.0, headers={"User-Agent": "Mozilla/5.0"}) as client:
        resp = client.get(item["url"])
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

    cached_ind = cache.get("industry:ths_summary_valid")
    if isinstance(cached_ind, dict) and cached_ind.get("top"):
        return cached_ind

    try:
        df = source.industry_boards()
        if df is None or df.empty or "pct" not in df.columns:
            return {"top": [], "bottom": []}
        d = df[["name", "pct"]].dropna().sort_values("pct", ascending=False)
        rows = [{"name": str(r["name"]), "pct": safe_round(r["pct"], 2)} for _, r in d.iterrows()]
        if not any(abs(r.get("pct") or 0) > 0.01 for r in rows):
            return {"top": [], "bottom": []}
        res = {"top": rows[:5], "bottom": list(reversed(rows[-5:]))}
        cache.set("industry:ths_summary_valid", res, ttl=600)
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
            for _, r in df.iterrows():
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


def _client_friendly_tone(temp: int, turnover_yi: float | None, themes: list[str]) -> dict[str, str]:
    """将内部盘面温度转化为专业、稳健、合规的对客投顾表述。"""
    t_str = f"两市成交额约 {turnover_yi} 亿元" if turnover_yi else "市场交投保持结构性分化"
    th_str = "、".join(themes[:3]) if themes else "高股息红利与科技成长主线"

    if temp >= 72:
        mood = "市场交投情绪偏积极，做多热情较高，但也需留意短期一致预期升温后的获利盘消化压力。"
        action = "持仓结构上建议保持均衡，顺势持有核心优质筹码，避免在日内情绪高点盲目追涨后排弹性品种。"
    elif temp >= 48:
        mood = f"{t_str}，指数整体运行平稳，盘面呈现典型的『轻指数、重结构』行业轮动特征（近期活跃方向集中于 {th_str}）。"
        action = "操作上宜采取『买跌不追高』的逆向节奏，利用盘中分歧低吸具备现金流或订单支撑的龙头资产。"
    elif temp >= 30:
        mood = f"{t_str}，市场风险偏好阶段性趋于审慎，资金向高确定性、低波动防御方向聚拢。"
        action = "建议优先以高股息红利与高等级债基筑牢底仓安全垫，耐心等待成交量放大与产业催化信号明朗。"
    else:
        mood = f"{t_str}，短期避险情绪宣泄较为充分，市场进入缩量筑底与估值性价比修复区间。"
        action = "底部区域切忌受短期情绪干扰盲目恐慌杀跌，优质资产赔率正在抬升，宜保持定力分批布局。"

    return {"mood": mood, "action": action, "themes_text": th_str}


def _compose_structured_client_copy(
    cfg: dict[str, Any],
    date_label: str,
    anchors: list[dict[str, Any]],
    selected_news: list[dict[str, Any]],
    rev: dict[str, Any],
    today_events: list[dict[str, Any]],
) -> dict[str, Any]:
    """生成零延迟、100% 合规得体的三套默认对客沟通成品。"""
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
    temp = int((rev.get("sentiment") or {}).get("temperature") or 50)
    turnover_yi = rev.get("total_turnover_yi")
    themes = [x.get("name") for x in (rev.get("main_themes") or [])[:3] if x.get("name")]
    tone = _client_friendly_tone(temp, turnover_yi, themes)

    # 3. 核心资讯提炼（清晰标题 + 具体内容 + 涉及行业/方向 + 时间来源溯源）
    news_lines = []
    for i, n in enumerate(selected_news[:5]):
        s_tag = "📈[偏暖]" if n.get("sentiment") == "利好" else "⚠️[审慎]" if n.get("sentiment") == "利空" else "📌[重点]" if n.get("level") == "P1" else "•"
        line = f"{i+1}. {s_tag} {n['headline']}"
        if n.get("detail"):
            line += f"\n   具体内容：{n['detail']}"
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

    # 形态 A：微信精炼晨报（带重点高亮符号，一键复制直发）
    wechat_short = (
        f"【{col_title}｜{date_label} 晨间视点】\n"
        f"━━━━━━━━━━━━━━\n"
        f"🔴 【今日 30 秒核心看点】\n"
        f"▸ 外盘映射：{anc_line}\n"
        f"▸ 量价定格：上一交易日 {idx_line}"
        + (f"（成交额约 {turnover_yi} 亿）" if turnover_yi else "")
        + f"\n▸ 活跃主线：{tone['themes_text']}\n\n"
        f"📰 【昨夜今晨重点资讯（客观事实）】\n"
        + "\n".join(news_lines)
        + f"{ev_line}\n\n"
        f"📊 【市场传导解读】\n"
        f"{tone['mood']}\n\n"
        f"🎯 今日三态观察锚点\n"
        f"🟢 乐观情形：若早盘放量且【{tone['themes_text']}】延续净流入、指数稳住近期平台，以横代跌则有望打开上行空间；\n"
        f"🟡 基准情形：量能维持、题材轮动，{tone['action']}\n"
        f"🔴 审慎情形：若横不住并跌破近期平台，需警惕高位板块拥挤度回吐与汇率波动带来的回调风险。\n"
        f"━━━━━━━━━━━━━━\n"
        f"💡 {footer}"
    )

    # 形态 B：分层客户 1对1 沟通话术
    dividend_talk = (
        f"您好！早间为您同步一下今日市场背景：隔夜外盘方面（{anc_line}），国内长端利率依然处于偏低运行通道。"
        f"对于咱们重点配置的【红利收息与银行公用底仓】而言，当前核心逻辑是赚取企业稳定现金流分红与无风险利率下行的利差安全垫，不在于跟风短线题材比拼单日弹性。"
        f"近期盘面越是震荡轮动，低估值高股息资产的压舱石价值越突出；操作上建议安心持有收息底仓，若遇大盘情绪波动带来回调，反而是按目标股息率分批增配的舒适窗口。"
    )
    growth_talk = (
        f"您好！跟您同步一下今天盘前重点关注的信息：隔夜海外科技与宏观表现（{anc_line}），近期市场围绕【{tone['themes_text']}】等成长方向交投较为活跃。"
        f"对于咱们关注的【硬科技与成长进取仓位】，现阶段最关键的是区分『有真实订单/财报增速支撑的龙头』与『纯情绪跟风概念』。"
        f"今日盘中建议重点观察两市成交量能配合度：若量能温和放大可继续持有核心品种让利润奔跑；但若局部成交过热拥挤冲高乏力，不建议在日内高点盲目追涨加仓，保持『底仓+机动仓』进退有度更稳妥。"
    )

    # 形态 C：洁净晨报卡片结构（供视觉导出）
    card_spec = {
        "header_title": col_title,
        "subtitle": cfg.get("subtitle") or "晨间客观资讯与盘面三态观察",
        "author_tag": cfg.get("author_tag") or "投研服务专席",
        "date_str": date_label,
        "anchors": anchors[:6],
        "facts_bullets": [n["headline"] for n in selected_news[:4]],
        "news_items": [
            {
                "tag": "重点" if n.get("level") == "P1" else (n.get("sentiment") or "资讯"),
                "title": n["headline"],
                "detail": n.get("detail") or "",
                "sector": n.get("sector") or "宏观与市场综合",
                "pub_time": n.get("pub_time") or "",
                "source": n.get("source") or "公开电报",
            }
            for n in selected_news[:5]
        ],
        "interpretation": f"上一交易日 {idx_line}。{tone['mood']}",
        "scenarios": [
            {"tag": "🟢 乐观情形", "tone": "green", "desc": f"若早盘放量且【{tone['themes_text']}】延续净流入、指数稳住近期平台，以横代跌则有望打开上行空间。"},
            {"tag": "🟡 基准情形", "tone": "yellow", "desc": f"量能维持、题材轮动，{tone['action']}"},
            {"tag": "🔴 审慎情形", "tone": "red", "desc": "若横不住并跌破近期平台，需警惕高位板块拥挤度回吐与汇率波动带来的回调风险。"},
        ],
        "compliance_footer": footer,
    }

    return {
        "wechat_short": wechat_short,
        "dividend_client_script": dividend_talk,
        "growth_client_script": growth_talk,
        "card_spec": card_spec,
    }


def get_morning_brief_workspace(force: bool = False) -> dict[str, Any]:
    cfg = get_morning_brief_config()
    today_str = datetime.now().strftime("%Y-%m-%d")
    if force:
        cache.set("morning:overseas_intraday:tx_v2", None, -1)

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        f_intra = pool.submit(_fetch_overseas_intraday)
        f_anc = pool.submit(_fetch_global_overnight_anchors)
        f_news = pool.submit(_fetch_overnight_public_news, 30, force, force)
        f_rev = pool.submit(build_market_review_data, None, False)
        f_cal = pool.submit(_fetch_today_macro_events, today_str)

        intraday = f_intra.result()
        anchors = f_anc.result()
        news_list, ai_pending = f_news.result()
        try:
            rev = f_rev.result()
        except Exception:
            rev = {}
        today_events = f_cal.result()
        ind_rank = _yesterday_industry_rank(rev)

    # 若东财全球快照受限，自动用腾讯真实分时收盘快照补齐外盘锚点
    existing_names = {a["name"] for a in anchors}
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

    custom_news = list_custom_morning_news(today_str)
    if custom_news:
        news_list = custom_news + [n for n in news_list if n.get("headline") not in {c.get("headline") for c in custom_news}]

    selected = [n for n in news_list if n.get("default_selected")] or news_list[:5]
    key_points = _build_key_points(intraday, anchors, selected, rev, ind_rank)
    drafts = _compose_structured_client_copy(cfg, today_str, anchors, selected, rev, today_events)

    payload_out = {
        "today_date": today_str,
        "benchmark_review_date": rev.get("date") or latest_trade_date(),
        "config": cfg,
        "key_points": key_points,
        "overseas_intraday": intraday,
        "global_anchors": anchors,
        "overnight_news": news_list,
        "ai_pending": ai_pending,
        "today_events": today_events,
        "yesterday_snapshot": {
            "indices": (rev.get("indices") or [])[:4],
            "total_turnover_yi": rev.get("total_turnover_yi"),
            "sentiment_temp": (rev.get("sentiment") or {}).get("temperature"),
            "main_themes": [x.get("name") for x in (rev.get("main_themes") or [])[:4] if x.get("name")],
            "industry_rank": ind_rank,
        },
        "drafts": drafts,
    }
    payload_out["watchdog"] = audit_morning_brief(payload_out)
    return clean_json(payload_out)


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
                "sector_hint": n.get("sector") or "宏观与市场综合",
            }
            for n in picked_news
        ],
        "上一交易日A股收盘客观快照": ws["yesterday_snapshot"],
        "今日重点财经日历": ws["today_events"],
        "投顾今日特别想向客户强调的侧重点": custom_focus or "保持客观稳健，兼顾红利底仓客户与硬科技成长客户心理",
        "合规尾巴": cfg["compliance_footer"],
    }

    sys_prompt = (
        "你是一位资深私人银行首席投资顾问，负责在每天开盘前为投顾撰写专业、客观、得体、严守合规底线的对客沟通材料。\n"
        "【硬性认识论与合规准则】：\n"
        "1. 严禁出现任何游资黑话（如核按钮、割肉、杀猪盘、梭哈等）、严禁直接推荐具体个股代码或承诺涨跌收益、严禁编造输入卷宗之外的数据；\n"
        "2. 严格区分【已发生的隔夜客观事实】、【传导逻辑解读】与【今日盘面待验证观察信号】，同时保留上行催化与潜在波动风险的双边提示；\n"
        "3. 针对每条勾选的核心资讯，必须写清楚『清晰标题 + 政策/事件具体内容（完整说清来龙去脉与关键数据，不截断）+ 涉及行业/方向 + 原始出处与发布时间（必须严格照抄输入的 source 和 pub_time，确保可溯源）』；\n"
        "4. 请严格输出 JSON 对象（不要用代码块包裹以外的多余解释），包含以下 4 个字段：\n"
        "   - `wechat_short`: 适合一键复制发微信群/朋友圈的精炼晨报（450~650字，带清晰标题『【" + col_title + "｜日期】』、分段图标，其中『昨夜今晨重点资讯』每条必须包含标题、具体内容、涉及行业/方向及『出处：source · pub_time』；并且**必须原样包含以下三态观察锚点段落标题与三行图标**：\n"
        "     🎯 今日三态观察锚点\n"
        "     🟢 乐观情形：...\n"
        "     🟡 基准情形：...\n"
        "     🔴 审慎情形：...\n"
        "     最后附上合规尾巴）；\n"
        "   - `dividend_client_script`: 面向持有『银行/水电/红利低波』稳健收息型客户的 1对1 微信/电话沟通话术（约180~240字，温和有定力）；\n"
        "   - `growth_client_script`: 面向持有『半导体/AI算力/新能源』进取成长型客户的 1对1 微信/电话沟通话术（约180~240字，讲清产业逻辑与拥挤度风控节奏）；\n"
        "   - `card_news`: 数组（对应勾选的核心资讯，最多5条），每条为 {\"id\": 原新闻id, \"tag\": \"重点/偏暖/审慎/资讯\", \"title\": \"清晰简明的资讯标题\", \"detail\": \"政策或事件的具体内容（2~3句完整说清主体、动作与关键数据）\", \"sector\": \"涉及行业/方向\"}。"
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
        for idx, item in enumerate(raw_card_news[:5]):
            if not isinstance(item, dict):
                continue
            orig = by_id.get(item.get("id")) or (picked_news[idx] if idx < len(picked_news) else None)
            card_news.append({
                "tag": item.get("tag") or ("重点" if orig and orig.get("level") == "P1" else (orig.get("sentiment") if orig else "资讯")),
                "title": item.get("title") or (orig["headline"] if orig else ""),
                "detail": item.get("detail") or (orig.get("detail") if orig else ""),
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
                "sector": n.get("sector") or "宏观与市场综合",
                "pub_time": n.get("pub_time") or "",
                "source": n.get("source") or "公开电报",
            }
            for n in picked_news[:5]
        ]

    final_wechat = parsed.get("wechat_short") or ws["drafts"]["wechat_short"]
    if "今日三态观察锚点" not in final_wechat:
        default_anchor = (
            "\n\n🎯 今日三态观察锚点\n"
            "🟢 乐观情形：指数在当前位置稳住并延续放量，主线继续净流入，有望打开上行空间；\n"
            "🟡 基准情形：量能维持、题材轮动，指数窄幅震荡消化获利盘；\n"
            "🔴 审慎情形：若横不住并跌破近期平台，需警惕高位板块拥挤度回吐与回调风险。"
        )
        if "━━━━━━━━━━━━━━\n💡" in final_wechat:
            final_wechat = final_wechat.replace("━━━━━━━━━━━━━━\n💡", f"{default_anchor.lstrip()}\n━━━━━━━━━━━━━━\n💡", 1)
        else:
            final_wechat = f"{final_wechat.rstrip()}{default_anchor}"

    return clean_json({
        "model": model_name,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "wechat_short": final_wechat,
        "dividend_client_script": parsed.get("dividend_client_script") or ws["drafts"]["dividend_client_script"],
        "growth_client_script": parsed.get("growth_client_script") or ws["drafts"]["growth_client_script"],
        "card_news": card_news,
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
    """根据投顾自己填写的市场传导观点与绿黄红三态观察，调用 AI 润色为专业、合规、简洁的对客书面表达。"""
    interpretation = str(payload.get("interpretation") or "").strip()
    optimistic = str(payload.get("optimistic") or "").strip()
    base = str(payload.get("base") or "").strip()
    cautious = str(payload.get("cautious") or "").strip()
    if not any((interpretation, optimistic, base, cautious)):
        raise ValueError("请先填写至少一项核心观点或三态观察内容，再进行 AI 润色")

    ws = get_morning_brief_workspace(force=False)
    facts_ctx = {
        "今日日期": ws.get("today_date"),
        "隔夜外盘": [(a.get("name"), a.get("pct")) for a in (ws.get("global_anchors") or [])[:5]],
        "上一交易日快照": ws.get("yesterday_snapshot"),
        "投顾原始观点": {
            "市场传导逻辑": interpretation,
            "乐观情形": optimistic,
            "基准情形": base,
            "审慎情形": cautious,
        },
    }
    sys_prompt = (
        "你是一位资深私人银行首席投资顾问。投顾已经写好了今日盘前对客长卡的核心观点与三态观察，请帮他润色成专业、克制、通顺、符合证券合规规范的对客表达。\n"
        "【硬性要求】：\n"
        "1. 必须忠实保留投顾原有的判断方向与核心意思，不得篡改立场或编造未提及的数据；\n"
        "2. 严禁出现游资黑话、具体个股代码或承诺收益词汇；\n"
        "3. 严禁输出多余解释，严格返回 JSON 对象，包含 4 个字符串字段：\n"
        '   {"interpretation": "市场传导逻辑（1~2句，约45~85字）", "optimistic": "🟢乐观情形（1句，约25~55字，不带标签前缀）", "base": "🟡基准情形（1句，约25~55字，不带标签前缀）", "cautious": "🔴审慎情形（1句，约25~55字，不带标签前缀）"}'
    )
    raw_text, model_name = llm.chat(
        messages=[
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": json.dumps(facts_ctx, ensure_ascii=False, indent=2)},
        ],
        scene="morning_client_brief",
        temperature=0.25,
    )
    cleaned = raw_text.strip()
    if "```" in cleaned:
        cleaned = cleaned.split("```json")[-1].split("```")[0].strip() if "```json" in cleaned else cleaned.split("```")[1].strip()
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("AI 润色返回格式异常")

    def _strip_prefix(s: str) -> str:
        import re
        return re.sub(r"^[🟢🟡🔴🔵🟠\s]*(?:乐观情形|基准情形|审慎情形)[：:]*\s*", "", str(s or "").strip()).strip()

    return clean_json({
        "model": model_name,
        "interpretation": str(parsed.get("interpretation") or interpretation).strip(),
        "optimistic": _strip_prefix(parsed.get("optimistic") or optimistic),
        "base": _strip_prefix(parsed.get("base") or base),
        "cautious": _strip_prefix(parsed.get("cautious") or cautious),
    })
