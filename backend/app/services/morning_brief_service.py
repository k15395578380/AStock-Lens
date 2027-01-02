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
from .anti_ai_slop import ANTI_AI_SLOP_PROMPT_BLOCK, HUMAN_COMPLIANCE_FOOTER, audit_anti_ai_slop, strip_list_prefix
from .data_watchdog import audit_morning_brief
from .fact_gate import build_blocked_morning_drafts, gate_morning_brief_facts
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
    "author_tag": "dakang",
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


def _fetch_tx_overseas_quotes_batch() -> dict[str, dict[str, Any]]:
    """单请求腾讯极速批量快照获取美股三大指数与港股恒指/恒科（<0.2s，零东财限流）。"""
    def _pull() -> dict[str, dict[str, Any]]:
        codes = [it["code"] for it in OVERSEAS_TENCENT_TARGETS]
        name_map = {it["code"]: it["name"] for it in OVERSEAS_TENCENT_TARGETS}
        url = f"https://qt.gtimg.cn/q={','.join(codes)}"
        resp = get_http_client().get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=6.0)
        resp.raise_for_status()
        text = resp.content.decode("gbk", errors="ignore")
        out: dict[str, dict[str, Any]] = {}
        for line in text.strip().split(";"):
            if "~" not in line or "=" not in line:
                continue
            head, body = line.split("=", 1)
            code_hit = next((c for c in codes if head.endswith(f"v_{c}")), "")
            if not code_hit:
                continue
            parts = body.strip().strip('"').split("~")
            if len(parts) < 35:
                continue
            last_px = parse_cn_num(parts[3])
            pre_close = parse_cn_num(parts[4])
            pct_qt = parse_cn_num(parts[32])
            high_px = parse_cn_num(parts[33])
            low_px = parse_cn_num(parts[34])
            if last_px is None or last_px <= 0:
                continue
            if pct_qt is None and pre_close and pre_close > 0:
                pct_qt = round((last_px - pre_close) / pre_close * 100.0, 2)
            out[code_hit] = {
                "name": name_map.get(code_hit, code_hit),
                "code": code_hit,
                "last": round(float(last_px), 2),
                "prev_close": round(float(pre_close), 2) if pre_close and pre_close > 0 else round(float(last_px), 2),
                "high": safe_round(high_px, 2),
                "low": safe_round(low_px, 2),
                "pct": safe_round(pct_qt, 2),
            }
        return out

    try:
        res = cache.cached("morning:overseas_quotes:tx_v1", ttl=180, fn=_pull) or {}
        if not res:
            cache.set("morning:overseas_quotes:tx_v1", None, -1)
        return res
    except Exception as e:
        log.debug("腾讯批量外盘快照获取失败: %s", e)
        return {}


def _fetch_global_overnight_anchors() -> list[dict[str, Any]]:
    """获取隔夜外盘与跨市场关键锚点（腾讯批量快照优先 + 东财备用 + 人民币汇率 + 场内ETF兜底）。"""
    anchors: list[dict[str, Any]] = []
    tx_batch = _fetch_tx_overseas_quotes_batch()
    for it in OVERSEAS_TENCENT_TARGETS:
        hit = tx_batch.get(it["code"])
        if hit:
            anchors.append({
                "name": it["name"],
                "value": hit["last"],
                "pct": hit["pct"],
                "category": "global_index",
            })

    if not anchors:
        wanted_global = [
            ("道琼斯", "道琼斯"),
            ("纳斯达克", "纳斯达克"),
            ("标普500", "标普500"),
            ("恒生指数", "恒生指数"),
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


def _load_saved_overseas_curve(code: str) -> dict[str, Any] | None:
    for key in (f"overseas_last_valid_curve:{code}", f"hk_last_valid_curve:{code}"):
        saved = get_setting(key)
        if isinstance(saved, dict) and saved.get("last") and len(saved.get("points") or []) >= 2:
            return saved
    return None


def _synthesize_curve_from_quote(item: dict[str, str], q: dict[str, Any]) -> dict[str, Any]:
    pre = float(q.get("prev_close") or q.get("last") or 0)
    last = float(q.get("last") or pre)
    pct = safe_round(q.get("pct"), 2)
    if pct is None and pre > 0:
        pct = round((last - pre) / pre * 100.0, 2)
    return {
        "name": item["name"],
        "code": item["code"],
        "session_date": datetime.now().strftime("%Y-%m-%d"),
        "prev_close": round(pre, 2),
        "last": round(last, 2),
        "high": q.get("high"),
        "low": q.get("low"),
        "pct": pct or 0.0,
        "points": [
            {"t": "昨收", "v": round(pre, 2), "pct": 0.0},
            {"t": "最新", "v": round(last, 2), "pct": pct or 0.0},
        ],
    }


def _fetch_tx_overseas_minute(item: dict[str, str]) -> dict[str, Any] | None:
    """通过腾讯极速接口获取美股三大指数与港股恒指/恒科真实 1 分钟级分时走势（自动重试 + 历史有效曲线兜底）。"""
    code = item["code"]
    payload: dict[str, Any] | None = None
    last_err: Exception | None = None
    for attempt in range(2):
        try:
            resp = get_http_client().get(item["url"], headers={"User-Agent": "Mozilla/5.0"}, timeout=8.0)
            resp.raise_for_status()
            payload = resp.json()
            break
        except Exception as e:
            last_err = e
            if attempt == 0:
                continue
    if payload is None:
        if last_err:
            log.debug("外盘分时请求失败(%s): %s", code, last_err)
        return _load_saved_overseas_curve(code)

    node = (payload.get("data") or {}).get(code) or {}
    m_data = (node.get("data") or {}).get("data") or []
    raw_dt = str((node.get("data") or {}).get("date") or "")
    qt = (node.get("qt") or {}).get(code) or []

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
        saved = _load_saved_overseas_curve(code)
        if saved:
            return saved
        if last_px and last_px > 0:
            return _synthesize_curve_from_quote(
                item,
                {"last": last_px, "prev_close": pre_close or last_px, "pct": pct_qt, "high": high_px, "low": low_px},
            )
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

    if len(pts) >= 5 and any(abs(p.get("pct") or 0) > 0.005 for p in pts):
        try:
            set_setting(f"overseas_last_valid_curve:{code}", res_obj)
            if code.startswith("hk"):
                set_setting(f"hk_last_valid_curve:{code}", res_obj)
        except Exception:
            pass
    elif len(pts) < 5:
        saved = _load_saved_overseas_curve(code)
        if saved and len(saved.get("points") or []) >= 5:
            return saved
    return res_obj


def _fetch_overseas_intraday() -> list[dict[str, Any]]:
    def _run() -> list[dict[str, Any]]:
        by_code: dict[str, dict[str, Any]] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            fut_map = {pool.submit(_fetch_tx_overseas_minute, it): it for it in OVERSEAS_TENCENT_TARGETS}
            for fut, it in fut_map.items():
                try:
                    r = fut.result(timeout=12)
                    if r:
                        by_code[it["code"]] = r
                except Exception as e:
                    log.debug("外盘分时子项异常(%s): %s", it["code"], e)

        missing = [it for it in OVERSEAS_TENCENT_TARGETS if it["code"] not in by_code]
        if missing:
            tx_batch = _fetch_tx_overseas_quotes_batch()
            for it in missing:
                c = it["code"]
                saved = _load_saved_overseas_curve(c)
                if saved:
                    by_code[c] = saved
                elif c in tx_batch:
                    by_code[c] = _synthesize_curve_from_quote(it, tx_batch[c])

        return [by_code[it["code"]] for it in OVERSEAS_TENCENT_TARGETS if it["code"] in by_code]

    try:
        res = cache.cached("morning:overseas_intraday:tx_v2", ttl=300, fn=_run) or []
        if len(res) < 3 or any(x.get("code", "").startswith("hk") and len(x.get("points") or []) < 2 for x in res):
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


_MACRO_NOISE_BLACKLIST = (
    "钻井总数", "石油钻井", "天然气钻井", "混杂钻井", "贝克休斯",
    "API原油", "API汽油", "API精炼油", "EIA原油", "EIA天然气", "EIA汽油",
    "MBA抵押", "红皮书", "拍卖", "净多头", "CFTC", "当周初请", "续请失业金",
)
_CORE_CN_MACRO_KWS = (
    "CPI", "PPI", "PMI", "GDP", "社融", "M2", "LPR", "MLF", "降准", "降息",
    "财政", "进出口", "消费品", "工业增加值", "国新办", "工作会议", "政治局", "央行",
)
_CORE_OVERSEAS_MACRO_KWS = (
    "美联储", "FOMC", "利率决议", "CPI", "PCE", "非农", "GDP", "失业率",
    "零售销售", "PMI", "鲍威尔", "议息", "关税", "欧央行", "欧洲央行",
)


def _is_relevant_morning_macro_event(area: str, ev_txt: str, importance: str) -> bool:
    """只保留对 A 股开盘有实质定价权的宏观节点，剔除美国钻井总数等低价值海外周频噪音。"""
    if not ev_txt or ev_txt.lower() == "nan":
        return False
    if any(bad in ev_txt for bad in _MACRO_NOISE_BLACKLIST):
        return False
    imp = str(importance or "").strip()
    is_high_imp = imp in ("3", "高", "★★★")
    up = ev_txt.upper()
    if "中国" in area:
        return is_high_imp or imp in ("2", "中", "★★") or any(k in up for k in _CORE_CN_MACRO_KWS)
    if "美国" in area or "欧元" in area:
        return is_high_imp or any(k in up for k in _CORE_OVERSEAS_MACRO_KWS)
    return False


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
                imp_txt = str(r.get(c_imp) or "").strip() if c_imp else ""
                if not _is_relevant_morning_macro_event(area, ev_txt, imp_txt):
                    continue
                events.append({
                    "time": str(r.get(c_tm) or "")[:5] if c_tm else "",
                    "region": area,
                    "event": ev_txt,
                    "importance": imp_txt,
                })
                if len(events) >= 4:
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
    *,
    is_holiday: bool = False,
) -> tuple[str, str, list[str], str]:
    """生成黄金三段式（当前盘面定调 + 今日核心变量 + 关键观察路标），节假日自动静音开盘指令。"""
    th_str = "、".join(themes[:3]) or "昨日活跃方向"
    amount = f"成交{turnover_yi:g}亿" if turnover_yi else "成交待核"
    if is_holiday:
        stage_verdict = (
            f"今日 A 股休市。节前最后交易日沪指{sh_pct:+g}%，{amount}，假期仅跟踪外盘走势与重要消息面变化。"
            if turnover_yi
            else "今日 A 股休市，假期仅跟踪外盘走势与重要消息面变化。"
        )
    else:
        stage_verdict = f"上一交易日沪指{sh_pct:+g}%，{amount}。" if turnover_yi else "上一交易日量价数据不全。"
        if diff_pct is not None and diff_pct<0 and abs(sh_pct)<.4:
            stage_verdict += "成交缩了，指数却没怎么动。开盘先看回踩时有没有人接，再看昨天活跃的方向能不能留住涨幅。"
        elif sh_pct<-.7:
            stage_verdict += "今天反弹的质量，要看昨天跌下去的股票有多少能收复失地。只靠权重拉指数，持股体验改善有限。"
        elif sh_pct>.7:
            stage_verdict += "昨天走强后，开盘冲多高并不关键。回落时仍能守住昨日收盘位置，才有利于延续。"
        else:
            stage_verdict += "开盘先看上涨家数跟不跟得上指数，再决定对今天的行情抱多大预期。"

    # 2. 今日核心变量（只抓隔夜最大外盘扰动 + 今日最重磅资讯/日历）
    var_parts: list[str] = []
    movers = [a for a in anchors if a.get("pct") is not None]
    if movers:
        big = max(movers, key=lambda x: abs(float(x["pct"])))
        var_parts.append(f"隔夜 {big['name']} {'+' if big['pct'] > 0 else ''}{big['pct']}% 的跨市场情绪映射")
    if selected_news:
        var_parts.append(f"核心消息面聚焦「{selected_news[0]['headline'][:34]}」")
    if today_events:
        e0 = today_events[0]
        var_parts.append(f"今日日历关注 {e0.get('time', '')} {e0.get('region', '')}{e0.get('event', '')}".strip())
    key_variables = "；".join(var_parts[:2]) + "。" if var_parts else ("假期消息面整体平稳，等待节后开盘前统一核对。" if is_holiday else "隔夜线索不足，先核对开盘成交和个股反馈。")

    if is_holiday:
        watch_signals = [
            "休市期间只盯隔夜外盘波动与假期重磅政策动态，节后开盘前再结合最新量价确认节奏。",
        ]
    else:
        watch_signals = [
            "开盘半小时与昨日同时点比成交。指数抬升而上涨家数减少时，先降低对普涨的预期。",
            f"跟踪{th_str}，重点看第一轮回落后有没有更多个股重新走强。"
        ]
    return stage_verdict, key_variables, watch_signals, th_str


def _build_today_action_strip(
    ipo_banner: dict[str, Any] | None,
    today_events: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """汇总今日盘前必做时间轴节点（打新/缴款/上市/北交解冻逆回购 + 宏观财经日历）。"""
    nodes: list[dict[str, Any]] = []
    for idx, it in enumerate((ipo_banner or {}).get("items") or []):
        kind = str(it.get("kind") or "apply")
        tw = str(it.get("time_window") or ("16:00前" if kind == "pay" else "15:00前" if kind == "bse_unfreeze" else "09:30~15:00"))
        nodes.append({
            "id": f"ipo_{idx}_{it.get('code') or ''}",
            "kind": kind,
            "time_window": tw,
            "tag": str(it.get("tag") or "打新提醒"),
            "title": f"{it.get('name') or ''}({it.get('code') or ''})" if it.get("code") else str(it.get("name") or ""),
            "detail": str(it.get("detail") or ""),
        })
    for idx, ev in enumerate((today_events or [])[:4]):
        tm = str(ev.get("time") or "").strip() or "今日"
        reg = str(ev.get("region") or "").strip()
        title = f"{reg}{ev.get('event') or ''}".strip()
        if not title:
            continue
        nodes.append({
            "id": f"macro_{idx}",
            "kind": "macro",
            "time_window": tm,
            "tag": "宏观日历",
            "title": title,
            "detail": f"重要性：{ev.get('importance')}" if ev.get("importance") else "",
        })
    return nodes[:8]


def _compose_structured_client_copy(
    cfg: dict[str, Any],
    date_label: str,
    anchors: list[dict[str, Any]],
    selected_news: list[dict[str, Any]],
    rev: dict[str, Any],
    today_events: list[dict[str, Any]],
    ipo_banner: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """生成零延迟、100% 合规且观点鲜明的高净值对客沟通成品（黄金三段式）。"""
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
    anc_line = " ｜ ".join(anc_parts) if anc_parts else "隔夜数据待核"

    # 2. 上一交易日A股客观复盘句
    idxs = rev.get("indices") or []
    idx_parts = [f"{x['name']} {'+' if (x.get('pct') or 0) > 0 else ''}{x.get('pct')}%" for x in idxs[:3] if x.get("pct") is not None]
    idx_line = "、".join(idx_parts) if idx_parts else "宽基指数数据待核"
    sh_node = next((x for x in idxs if "上证" in str(x.get("name"))), {})
    sh_pct = float(sh_node.get("pct") or 0.0)
    temp = int((rev.get("sentiment") or {}).get("temperature") or 50)
    turnover_yi = rev.get("total_turnover_yi")
    diff_pct = rev.get("turnover_diff_pct")
    themes = [x.get("name") for x in (rev.get("main_themes") or [])[:3] if x.get("name")]

    holiday_mode = not is_trade_date(date_label)
    rule_verdict, rule_vars, rule_signals, themes_text = _build_rule_morning_verdict(
        temp=temp,
        turnover_yi=turnover_yi,
        diff_pct=diff_pct,
        sh_pct=sh_pct,
        themes=themes,
        anchors=anchors,
        selected_news=selected_news,
        today_events=today_events,
        is_holiday=holiday_mode,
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

    # 3. 核心资讯提炼（严控 3 条、每条 2 行：硬事实 + ↳ 盘前怎么看，彻底去冗长标签）
    news_lines = []
    for i, n in enumerate(selected_news[:3]):
        s_tag = "📈" if n.get("sentiment") == "利好" else "⚠️" if n.get("sentiment") == "利空" else "📌"
        sec_short = str(n.get("sector") or "").split("；")[0].split("/")[0].strip()
        sec_badge = f"[{sec_short}] " if sec_short and sec_short != "宏观与市场综合" else ""
        line = f"{i+1}. {s_tag} {sec_badge}{n['headline']}"
        hint_txt = str(n.get("watchpoint") or "").strip()
        if not hint_txt and n.get("detail"):
            raw_d = str(n["detail"]).strip()
            hint_txt = raw_d[:54] + ("…" if len(raw_d) > 54 else "")
        if hint_txt:
            line += f"\n   ↳ {hint_txt}"
        news_lines.append(line)
    if not news_lines:
        news_lines = ["1. 📌 隔夜政策与消息面整体平静，定价重心回归国内量能与基本面节奏。"]

    ipo_line = ""
    if (ipo_banner or {}).get("has_events") and (ipo_banner or {}).get("summary_line"):
        ipo_line = f"\n📌 【今日必做与资金节点】\n▸ {ipo_banner['summary_line']}"

    ev_line = ""
    if today_events:
        ev_items = [f"{e['time']} {e['region']}{e['event']}" for e in today_events[:2]]
        ev_line = ("\n▸ 宏观日历：" if ipo_line else "\n📅 【今日重点日历】\n▸ ") + "；".join(ev_items)

    sig_lines = "\n".join(f"{idx + 1}. {s}" for idx, s in enumerate(watch_signals[:2]))

    from .compliance_guard import build_morning_card_hero

    card_hero = build_morning_card_hero(
        anchors=anchors,
        prev_turnover_yi=turnover_yi,
        top_sectors=[x.strip() for x in str(themes_text or "").split("、") if x.strip()],
    )
    if holiday_mode:
        movers_h = [a for a in anchors if a.get("pct") is not None]
        big_h = max(movers_h, key=lambda x: abs(float(x["pct"]))) if movers_h else None
        if big_h:
            sign_h = "+" if float(big_h["pct"]) > 0 else ""
            card_hero["headline"] = f"休市外盘跟踪：{big_h['name']}{sign_h}{big_h['pct']}%"
        else:
            card_hero["headline"] = "A 股休市 · 假期外盘与要闻速览"

    # 形态 A：微信精炼晨报（黄金 4 块：定调与路标 -> 隔夜与量价速览 -> 今日必做 -> 精选 3 条要闻）
    wechat_short = (
        f"【{card_hero['headline']}】\n"
        f"{col_title}｜{date_label}\n\n"
        f"🎯 【当前盘面定调】\n"
        f"{stage_verdict}\n\n"
        f"👀 【今日观察与应对路标】\n"
        f"{sig_lines}\n\n"
        f"📊 【隔夜与量价速览】\n"
        f"▸ 外盘：{anc_line}\n"
        f"▸ A股：{idx_line}"
        + (f"（两市成交约 {turnover_yi} 亿 · 主线：{themes_text}）" if turnover_yi else f"（主线：{themes_text}）")
        + f"{ipo_line}{ev_line}\n\n"
        f"📰 【昨夜精选 3 条要闻】\n"
        + "\n".join(news_lines)
        + f"\n━━━━━━━━━━━━━━\n"
        f"💡 {footer}"
    )

    # 形态 B：高净值客群（≥50万）专属 1对1 私聊短口径（3 句话带数字钩子，去掉群发早安腔）
    movers_for_hook = [a for a in anchors if a.get("pct") is not None]
    big_mover = max(movers_for_hook, key=lambda x: abs(float(x["pct"]))) if movers_for_hook else None
    mover_hook = (
        f"隔夜 {big_mover['name']} {'+' if big_mover['pct'] > 0 else ''}{big_mover['pct']}%"
        if big_mover
        else "隔夜外盘整体平稳"
    )
    if (ipo_banner or {}).get("has_events") and (ipo_banner or {}).get("summary_line"):
        dividend_talk = (
            f"今天有两个现金节点顺手提醒下：{ipo_banner['summary_line']}。"
            f"账上 50 万以上的大额可用资金按时间窗做好北交冻资或 15:00 前逆回购衔接，别让流动性闲着；"
            f"稳健底仓（红利/固收）按既定配置拿稳就行，您这边今天有资金要进出吗？"
        )
    else:
        dividend_talk = (
            f"{mover_hook}，国内长端利率仍在低位，今天没有北交大额冻资节点。"
            f"咱们稳健底仓继续拿稳吃票息/分红，账上闲置现金下午 15:00 前顺手挂个国债逆回购把收益接上；"
            f"您这边最近有到期资金需要重新排期吗？"
        )
    growth_talk = (
        f"{mover_hook}，昨天场内成交" + (f"约 {turnover_yi} 亿" if turnover_yi else "平稳") + f"、主线集中在【{themes_text}】。"
        f"权益仓位今天开盘先盯前 30 分钟量能和领涨方向回踩承接，放量滞涨不硬追、等分歧回踩再分批应对；"
        f"您手上哪块仓位今天想重点盯一下，我盘中帮您一起看承接。"
    )

    # 形态 C：洁净晨报卡片结构（供视觉导出）
    card_spec = {
        "header_title": col_title,
        "subtitle": cfg.get("subtitle") or "晨间客观资讯 · 盘面阶段定调与关键观察",
        "author_tag": cfg.get("author_tag") or "dakang",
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
    from .market_calendar import prev_trade_date
    bench_date = latest_trade_date()
    if bench_date >= today_str:
        bench_date = prev_trade_date(today_str)
    is_live_win = _is_morning_live_window(now)
    frozen_key = f"morning:workspace_frozen_v4:{today_str}"
    snap_sig = _morning_snapshot_sig(cfg, custom_news, saved_sc, bench_date)

    if not force and not is_live_win:
        cached_ws = cache.get(frozen_key)
        if (
            isinstance(cached_ws, dict)
            and cached_ws.get("_snapshot_sig") == snap_sig
            and len(cached_ws.get("overseas_intraday") or []) >= 1
        ):
            return {k: v for k, v in cached_ws.items() if k != "_snapshot_sig"}

    if force:
        cache.set("morning:overseas_intraday:tx_v2", None, -1)
        cache.set(frozen_key, None, -1)

    from .ipo_radar_service import get_today_ipo_banner

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        f_intra = pool.submit(_fetch_overseas_intraday)
        f_anc = pool.submit(_fetch_global_overnight_anchors)
        f_news = pool.submit(_fetch_overnight_public_news, 30, force, force)
        f_rev = pool.submit(build_market_review_data, bench_date, False)
        f_cal = pool.submit(_fetch_today_macro_events, today_str)
        f_ipo = pool.submit(get_today_ipo_banner)

        def _res(fut, default_val, timeout_s: float = 8.0):
            try:
                return fut.result(timeout=timeout_s)
            except Exception as exc:  # noqa: BLE001
                log.debug("morning_brief 子任务超时或降级: %s", exc)
                return default_val

        intraday = _res(f_intra, [], 8.5)
        anchors = _res(f_anc, [], 6.5)
        news_list, ai_pending = _res(f_news, ([], False), 8.5)
        rev = _res(f_rev, {}, 8.5)
        if not isinstance(rev, dict) or rev.get("date") != bench_date or bench_date >= today_str:
            rev = {}
        today_events = _res(f_cal, [], 5.5)
        ipo_today_banner = _res(f_ipo, {"has_events": False, "summary_line": "", "items": []}, 5.5)
        ind_rank = _yesterday_industry_rank(rev) if rev.get("industry_top") else {"top": [], "bottom": []}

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
    yesterday_snapshot = {
        "market_scope": rev.get("market_scope") or "沪深京全市场",
        "breadth": rev.get("breadth") or {},
        "indices": (rev.get("indices") or [])[:7],
        "total_turnover_yi": rev.get("total_turnover_yi"),
        "prev_turnover_yi": rev.get("prev_turnover_yi"),
        "sh_turnover_yi": rev.get("sh_turnover_yi"),
        "sz_turnover_yi": rev.get("sz_turnover_yi"),
        "bj_turnover_yi": rev.get("bj_turnover_yi"),
        "sentiment_temp": (rev.get("sentiment") or {}).get("temperature"),
        "main_themes": [x.get("name") for x in (rev.get("main_themes") or [])[:4] if x.get("name")],
        "industry_rank": ind_rank,
    }
    pre_gate = gate_morning_brief_facts(today_str, intraday, yesterday_snapshot, news_list)
    key_points = _build_key_points(intraday, anchors, selected, rev, ind_rank) if pre_gate["conclusion_allowed"] else []
    if pre_gate["conclusion_allowed"]:
        drafts = _compose_structured_client_copy(
            cfg, today_str, anchors, selected, rev, today_events, ipo_banner=ipo_today_banner
        )
        spec = drafts["card_spec"]
        if not saved_sc:
            record_morning_scenarios(
                trade_date=today_str,
                stage_verdict=spec.get("stage_verdict") or "",
                key_variables=spec.get("key_variables") or "",
                watch_signals=spec.get("watch_signals") or [],
                source_mode="rule",
            )
    else:
        log.warning("盘前速递(%s)前置事实质检未通过，已拦截定调与台账写入: %s", today_str, pre_gate["blocked_reasons"])
        drafts = build_blocked_morning_drafts(cfg, today_str, pre_gate)
        spec = drafts["card_spec"]
    prior_verification = build_review_verification(rev) if (rev and pre_gate["conclusion_allowed"]) else None

    from .tiger_memory import previous
    prev_views = previous(today_str, "morning")
    latest_prev = prev_views[0] if prev_views else None
    yesterday_handoff = (
        {
            "date": latest_prev.get("day") or "",
            "label": latest_prev.get("label") or "上日收盘",
            "verdict": latest_prev.get("view") or "",
            "watch_signals": [str(x).strip() for x in (latest_prev.get("signals") or []) if str(x).strip()][:3],
        }
        if latest_prev
        else None
    )
    today_action_strip = _build_today_action_strip(ipo_today_banner, today_events)

    payload_out = {
        "updated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "previous_views": prev_views,
        "yesterday_handoff": yesterday_handoff,
        "today_action_strip": today_action_strip,
        "today_date": today_str,
        "benchmark_review_date": rev.get("date") or bench_date,
        "config": cfg,
        "fact_gate": pre_gate,
        "key_points": key_points,
        "overseas_intraday": intraday,
        "global_anchors": anchors,
        "overnight_news": news_list,
        "ai_pending": ai_pending,
        "today_events": today_events,
        "ipo_today_banner": ipo_today_banner,
        "prior_verification": prior_verification,
        "yesterday_snapshot": yesterday_snapshot,
        "drafts": drafts,
        "card_hero": spec.get("card_hero"),
    }
    payload_out["watchdog"] = audit_morning_brief(payload_out) if pre_gate["conclusion_allowed"] else pre_gate["watchdog"]
    cleaned = clean_json(payload_out)
    if not is_live_win and not ai_pending and pre_gate["conclusion_allowed"] and len(intraday) >= 1:
        cache.set(frozen_key, {**cleaned, "_snapshot_sig": snap_sig}, ttl=3600)
    return cleaned


def generate_morning_brief_ai(payload: dict[str, Any]) -> dict[str, Any]:
    """基于用户勾选的资讯条目与自定义栏目标题，调用 DeepSeek 定制高水准合规对客晨报与分层话术。"""
    ws = get_morning_brief_workspace(force=False)
    gate = ws.get("fact_gate") or {}
    if gate and not gate.get("conclusion_allowed", True):
        reasons = "；".join(gate.get("blocked_reasons") or ["核心盘前事实未通过前置质检"])
        raise ValueError(f"盘前核心事实质检未通过，已熔断拦截 AI 晨报生成：{reasons}")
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
        "今日打新与资金节点": ws.get("ipo_today_banner") or {},
        "今日重点财经日历": ws["today_events"],
        "投顾今日一句话定调与侧重点": custom_focus or "鲜明指出当前盘面所处阶段与今日最大新变量，只给真正关键的观察与应对信号，绝不和稀泥凑三态",
        "合规尾巴": cfg["compliance_footer"],
    }

    from .ledger_scorecard_service import build_ai_self_calibration_prompt
    from .tiger_memory import phase_prompt
    calibration_block = build_ai_self_calibration_prompt(days=30)
    y_snap = ws.get("yesterday_snapshot") or {}
    y_sh = next((x for x in (y_snap.get("indices") or []) if "上证" in str(x.get("name"))), {})
    y_br = y_snap.get("breadth") or {}
    y_tv = y_snap.get("total_turnover_yi")
    y_prev_tv = y_snap.get("prev_turnover_yi")
    m_ctx = {
        "sh_pct": y_sh.get("pct"),
        "up_count": y_br.get("up"),
        "down_count": y_br.get("down"),
        "turnover_diff_yi": (float(y_tv) - float(y_prev_tv)) if (y_tv is not None and y_prev_tv is not None) else None,
    }
    focus_directive = (
        f"\n【最高优先级：投顾今日亲笔一句话定调（必须作为全篇观点的唯一主轴展开，所有数据与话术围绕它组织）】\n「{custom_focus}」\n"
        if custom_focus
        else ""
    )
    sys_prompt = phase_prompt(ws["today_date"], "morning", regime_hint=custom_focus, market_context=m_ctx) + "\n" + (
        "你是一位实战派买方首席与资深私人银行投顾主编，服务 50 万以上高净值客户，负责在开盘前撰写干脆、说人话、有明确主心骨且严守证券合规底线的《盘前速递》。\n"
        + focus_directive
        + "【硬性写作与合规准则】：\n"
        "1. 严禁出现游资黑话、严禁推荐具体个股代码或『空仓/满仓/做空/抄底』等个人单边喊单词、严禁编造输入之外的数据；\n"
        "2. **彻底废除涨跌平两头堵的绿/黄/红三态套话**！采用实战黄金三段式：\n"
        "   - `stage_verdict`（🎯 当前盘面定调）：1~2句话（40~85字）态度鲜明地钉死市场当前所处位置、水温与资金主矛盾，用白话直给观点、不说教；\n"
        "   - `key_variables`（⚡ 今日核心变量）：1~2句话（35~80字）只抓今天最影响盘面定价的 1~2 个核心增量变化（如外盘异动/交易机制变化、重磅会议或数据节点），不面面俱到；\n"
        "   - `watch_signals`（👀 关键观察与应对路标）：数组（1~3条字符串，每条28~60字，不带序号前缀），只写真正有博弈价值的量能/主线/政策验证锚点与中性仓位纪律；单边普跌、没行情的板块或大宗商品直接不提，严禁机械写「观察是否企稳」或无条件硬塞「红利底仓持有」；\n"
        "3. 针对每条勾选的核心资讯，写清『标题 + 具体内容 + 盘前观察点 + 涉及行业/方向 + 出处与时间（照抄输入）』；\n"
        "4. 请严格输出 JSON 对象（无多余解释），包含以下字段：\n"
        "   - `stage_verdict`: 字符串\n"
        "   - `key_variables`: 字符串\n"
        "   - `watch_signals`: 字符串数组（1~3条）\n"
        "   - `wechat_short`: 适合一键复制发高净值客户微信群的精炼晨报（450~680字，带标题『【" + col_title + "｜日期 晨间视点】』，**必须与上面三段式完全一致**，依次包含 `🎯 【当前盘面定调】`、`⚡ 【今日核心变量】`、`👀 【关键观察与应对路标】` 以及 `📰 【昨夜今晨重点资讯】`，若有今日打新/北交资金节点顺手带上一句，最后附合规尾巴）；\n"
        "   - `dividend_client_script`: 面向高净值（≥50万）客户的【现金效率与稳健底仓】1对1 沟通口径（160~230字，自然衔接今日北交冻资/解冻逆回购或固收红利底仓安排）；\n"
        "   - `growth_client_script`: 面向高净值（≥50万）客户的【权益主线与仓位纪律】1对1 沟通口径（160~230字，聚焦核心宽基/景气主线与开盘量能承接节奏）；\n"
        "   - `headline`：隔夜重要事实，开盘判断。18~32字，不用第一人称。\n"
        "   - `card_news`: 数组（对应勾选资讯，最多6条），每条含 `id`、`tag`、`title`、`detail`、`watchpoint`、`sector`。"
        + calibration_block
        + ANTI_AI_SLOP_PROMPT_BLOCK
    )

    raw_text, model_name = llm.chat(
        messages=[
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": f"今日盘前客观事实包：\n```json\n{json.dumps(facts_pack, ensure_ascii=False, indent=2)}\n```"},
        ],
        scene="morning_client_brief",
        temperature=0.42,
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
            orig = by_id.get(item.get("id"))
            if not orig:
                continue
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

    out_verdict = str(parsed.get("stage_verdict") or ws["drafts"]["card_spec"].get("stage_verdict") or "").strip()
    out_vars = str(parsed.get("key_variables") or ws["drafts"]["card_spec"].get("key_variables") or "").strip()
    raw_sigs = parsed.get("watch_signals")
    if isinstance(raw_sigs, list):
        out_sigs = [strip_list_prefix(x) for x in raw_sigs if strip_list_prefix(x)][:3]
    else:
        out_sigs = ws["drafts"]["card_spec"].get("watch_signals") or []

    if out_verdict or out_sigs:
        m_gen_chk = audit_anti_ai_slop("\n".join([out_verdict, out_vars, *out_sigs]))
        if m_gen_chk["passed"]:
            from .advisor_playbook_service import save_ai_draft_snapshot
            save_ai_draft_snapshot(ws["today_date"], "", out_verdict, out_vars, out_sigs, phase="morning")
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
        "headline": str(parsed.get("headline") or "").strip()[:40],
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
    if not manual and not custom_text and llm.available("morning_client_brief"):
        try:
            ai_res = generate_morning_brief_ai({"column_title": col_title})
            wechat_copy = ai_res.get("wechat_short") or wechat_copy
            div_copy = ai_res.get("dividend_client_script") or div_copy
            gro_copy = ai_res.get("growth_client_script") or gro_copy
        except Exception as e:
            log.warning("盘前速递定时AI润色降级至白盒模板: %s", e)

    email_body = (
        f"### 一、可直接复制转发高净值客户群的【{col_title}】正文\n\n"
        f"```text\n{wechat_copy}\n```\n\n"
        f"---\n### 二、高净值（≥50万）1对1 沟通参考口径\n"
        f"- **🏦 现金效率与稳健底仓口径（逆回购/北交/红利固收）**：{div_copy}\n\n"
        f"- **📈 权益主线与仓位纪律口径（景气主线/宽基/开盘承接）**：{gro_copy}\n"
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
    from .tiger_memory import phase_prompt
    y_snap = ws.get("yesterday_snapshot") or {}
    y_sh = next((x for x in (y_snap.get("indices") or []) if "上证" in str(x.get("name"))), {})
    y_br = y_snap.get("breadth") or {}
    y_tv = y_snap.get("total_turnover_yi")
    y_prev_tv = y_snap.get("prev_turnover_yi")
    m_ctx = {
        "sh_pct": y_sh.get("pct"),
        "up_count": y_br.get("up"),
        "down_count": y_br.get("down"),
        "turnover_diff_yi": (float(y_tv) - float(y_prev_tv)) if (y_tv is not None and y_prev_tv is not None) else None,
    }
    sys_prompt = phase_prompt(ws["today_date"], "morning", regime_hint=stage_verdict, market_context=m_ctx) + "\n" + (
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
        temperature=0.35,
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
        out_sigs = [strip_list_prefix(x) for x in p_sigs if strip_list_prefix(x)][:3]
    else:
        out_sigs = sig_list[:3]

    from .advisor_playbook_service import save_ai_draft_snapshot
    save_ai_draft_snapshot(ws["today_date"], "", out_verdict, out_vars, out_sigs, phase="morning")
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
