"""行业与主题透视镜 —— 事件驱动因果归因与持久化定调子服务。

设计准则（严格遵循 PROJECT_RULES.md）：
1. 禁止硬编码行业关键词白名单锁死新闻：从本地实时电报库拉取多日全量快讯，仅做基础去噪（剔除收评结果播报、
   例行小公告、ETF软文营销）与跨源相似度去重；同时结合「全市场跨日宏观主线采样 + 当前对比篮子/成分股动态主体召回」，
   将真实事件脉络、跨市场锚点与盘面剪刀差一并交给大模型推导因果。
2. 去 AI 套话与反表面财务复述：上方表格已展示 PE/PB/ROE，文字区严禁罗列静态财务数字或输出“均值回归或趋势延续”等万金油。
3. 定调持久化：按 (对比目标指纹, 交易日, 周期) 归档 AI 归因或人工改稿，切换标签不丢失。
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import desc, select

from ..datasource.akshare_source import source
from ..db import NewsItem, SessionLocal, get_setting, set_setting
from . import cache, llm
from .fact_guard import has_explicit_source
from .morning_brief_service import _fetch_overseas_intraday, list_custom_morning_news
from .news_similarity import TitleIndex
from .review_catalyst_service import (
    CORP_ANNOUNCEMENT_PATTERNS,
    RESULT_BROADCAST_PATTERNS,
    _clean_text,
)
from .style_memory_service import build_few_shot_style_prompt
from .utils import safe_round

log = logging.getLogger(__name__)

SAVED_INSIGHT_PREFIX = "sector_lens_insight_v2"

ETF_PR_NOISE_RE = re.compile(
    r"ETF[\u4e00-\u9fa5A-Za-z0-9()（）]{0,16}(?:涨超|大涨|领涨|走强|拉升|标的指数|盘中|放量|净流入|获资金)"
)
GENERIC_THEME_SUFFIX_RE = re.compile(r"(?:科技链|产业链|概念股|概念|主题|板块|方向|龙头|核心|实时热股|链)$")
GENERIC_CORP_SUFFIX_RE = re.compile(r"(?:-U|-W|-UW|信息|国际|科技|股份|集团|电子|通信|控股|发展|实业|有限)$")
STOP_ENTITY_TOKENS = {
    "对比", "行业", "主题", "核心", "龙头", "方向", "板块", "市场", "资金", "实时", "热股",
    "硬件", "软件", "制造", "服务", "资产", "配置", "成长", "价值", "短线", "题材", "映射",
}


def build_insight_target_key(mode: str, group_id: str = "", industry: str = "", baskets: list[dict[str, Any]] | None = None) -> str:
    if mode == "industry" or industry:
        return f"ind:{industry.strip()}"
    b_sig = "|".join(
        f"{b.get('name', '')}:{','.join((b.get('codes') or [])[:10])}:{b.get('dynamic_source', '')}"
        for b in (baskets or [])[:3]
    )
    digest = hashlib.md5(b_sig.encode("utf-8")).hexdigest()[:8] if b_sig else "default"
    return f"pk:{group_id or 'custom'}:{digest}"


def _insight_setting_key(target_key: str, bench_date: str, period: str) -> str:
    return f"{SAVED_INSIGHT_PREFIX}:{bench_date}:{period}:{target_key}"


def get_saved_sector_insight(target_key: str, bench_date: str, period: str) -> dict[str, Any] | None:
    if not target_key or not bench_date:
        return None
    saved = get_setting(_insight_setting_key(target_key, bench_date, period), None)
    if isinstance(saved, dict) and saved.get("stage_verdict") and saved.get("key_variables"):
        return saved
    return None


def save_sector_insight(
    target_key: str,
    bench_date: str,
    period: str,
    stage_verdict: str,
    key_variables: str,
    watch_signals: list[str],
    source_mode: str = "ai",
    model_name: str = "",
    custom_focus: str = "",
) -> dict[str, Any]:
    if not target_key or not bench_date:
        return {}
    payload = {
        "stage_verdict": str(stage_verdict or "").strip(),
        "key_variables": str(key_variables or "").strip(),
        "watch_signals": [str(x).strip() for x in (watch_signals or []) if str(x).strip()][:3],
        "source_mode": source_mode,
        "model": model_name,
        "custom_focus": custom_focus,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    set_setting(_insight_setting_key(target_key, bench_date, period), payload)
    return payload


def _is_sector_news_noise(title: str, content: str) -> bool:
    if not title or len(title) < 6:
        return True
    full = f"{title} {content}"
    if any(p in title for p in RESULT_BROADCAST_PATTERNS):
        return True
    if any(p in full for p in CORP_ANNOUNCEMENT_PATTERNS):
        return True
    if ETF_PR_NOISE_RE.search(title):
        return True
    return False


def _extract_dynamic_entities(
    headline: str,
    subtitle: str,
    baskets: list[dict[str, Any]],
    custom_focus: str,
) -> list[str]:
    """完全从当前对比面板的名称、描述、成分股与用户线索动态派生检索实体（零静态硬编码白名单）。"""
    tokens: list[str] = []

    def _push(tok: str) -> None:
        t = tok.strip()
        if len(t) >= 2 and t not in STOP_ENTITY_TOKENS and t not in tokens:
            tokens.append(t)

    # 1. 用户主动输入的归因线索优先级最高
    if custom_focus:
        for seg in re.split(r"[\s,，。；;、/｜|()（）\-—:：]+", custom_focus):
            if 2 <= len(seg) <= 10:
                _push(seg)

    # 2. 篮子名称、副标题与业务描述动态切词
    raw_phrases = [headline, subtitle]
    for b in baskets[:3]:
        raw_phrases.append(str(b.get("name") or ""))
        raw_phrases.append(str(b.get("desc") or ""))

    for phrase in raw_phrases:
        for part in re.split(r"[\s,，。；;、/｜|()（）·\-—]+|(?i:\bvs\b)", phrase):
            part = part.strip()
            if not part:
                continue
            if 2 <= len(part) <= 8:
                _push(part)
            stripped = GENERIC_THEME_SUFFIX_RE.sub("", part).strip()
            if 2 <= len(stripped) <= 7:
                _push(stripped)

    # 3. 各篮子核心成分股简称与词干（如 海光信息 -> 海光，中芯国际 -> 中芯）
    for b in baskets[:3]:
        for st in (b.get("stocks") or [])[:10]:
            nm = str(st.get("name") or "").strip()
            if not nm or nm.startswith(("N", "C")):
                continue
            clean_nm = re.sub(r"-U$|-W$|-UW$", "", nm).strip()
            _push(clean_nm)
            stem = GENERIC_CORP_SUFFIX_RE.sub("", clean_nm).strip()
            if len(stem) >= 2:
                _push(stem)

    return tokens[:42]


def _collect_recent_catalyst_context(
    period: str,
    headline: str,
    subtitle: str,
    baskets: list[dict[str, Any]],
    custom_focus: str,
) -> tuple[list[str], list[str]]:
    """双轨制提取真实快讯上下文：①当前对比主体动态关联事件时间线 + ②全市场跨日重磅宏观/主线脉络。"""
    lookback_days = 7 if period in ("5d", "20d") else 12
    since_ts = (datetime.now() - timedelta(days=lookback_days)).strftime("%Y-%m-%d 00:00:00")

    entities = _extract_dynamic_entities(headline, subtitle, baskets, custom_focus)

    rows: list[Any] = []
    try:
        with SessionLocal() as s:
            rows = (
                s.execute(
                    select(NewsItem)
                    .where(NewsItem.pub_time >= since_ts)
                    .order_by(desc(NewsItem.pub_time), desc(NewsItem.id))
                    .limit(4500)
                )
                .scalars()
                .all()
            )
    except Exception as e:
        log.debug("读取本地快讯库跳过: %s", e)

    seen_fp: set[str] = set()
    titles = TitleIndex(0.50)
    cleaned_all: list[dict[str, Any]] = []

    for r in rows:
        t = _clean_text(r.title)
        c = _clean_text(r.content)
        if _is_sector_news_noise(t, c):
            continue
        fp = re.sub(r"\W+", "", t)[:18]
        if not fp or fp in seen_fp:
            continue
        if titles.is_duplicate_or_add(t):
            continue
        seen_fp.add(fp)
        full_txt = f"{t} {c}"
        matched_ents = [ent for ent in entities if ent.lower() in full_txt.lower()]
        cleaned_all.append({
            "day": (r.pub_time or "")[:10],
            "ts": (r.pub_time or "")[5:16],
            "level": r.level or "P3",
            "title": t[:88],
            "detail": c[:130] if (c and c != t) else "",
            "hits": len(matched_ents),
        })

    # 轨 1：动态关联主体事件（按日期均衡保留，确保前几天的起因事件不被今天刷屏淹没）
    related = [x for x in cleaned_all if x["hits"] > 0]
    by_day_rel: dict[str, list[dict[str, Any]]] = {}
    for x in related:
        by_day_rel.setdefault(x["day"], []).append(x)

    picked_rel: list[dict[str, Any]] = []
    rel_days = sorted(by_day_rel.keys(), reverse=True)
    rel_quota = max(5, 36 // max(1, len(rel_days)))
    for d in rel_days:
        day_bucket = sorted(
            by_day_rel[d],
            key=lambda it: (0 if it["level"] == "P1" else (1 if it["level"] == "P2" else 2), -it["hits"]),
        )
        picked_rel.extend(day_bucket[:rel_quota])
    picked_rel.sort(key=lambda x: x["ts"], reverse=True)

    # 补充用户当日在盘前工作台手工添加的自备线索
    related_lines: list[str] = []
    try:
        for cn in list_custom_morning_news()[:5]:
            if not has_explicit_source(cn.get("source")):
                continue
            related_lines.append(f"- [手工线索] {cn.get('headline')}：{str(cn.get('detail') or '')[:90]}")
    except Exception:
        pass

    picked_titles: set[str] = set()
    for it in picked_rel[:32]:
        picked_titles.add(it["title"])
        brief = f"（{it['detail']}）" if it["detail"] and len(it["title"]) < 36 else ""
        related_lines.append(f"- [{it['ts']}] {it['title']}{brief}")

    # 轨 2：全市场跨日 P1/P2 宏观与主线背景（不限任何关键词，按日均衡抽样）
    by_day_macro: dict[str, list[dict[str, Any]]] = {}
    for x in cleaned_all:
        if x["level"] in ("P1", "P2") and x["title"] not in picked_titles:
            by_day_macro.setdefault(x["day"], []).append(x)

    picked_macro: list[dict[str, Any]] = []
    macro_days = sorted(by_day_macro.keys(), reverse=True)
    macro_quota = max(3, 24 // max(1, len(macro_days)))
    for d in macro_days:
        bucket = sorted(by_day_macro[d], key=lambda it: 0 if it["level"] == "P1" else 1)
        picked_macro.extend(bucket[:macro_quota])
    picked_macro.sort(key=lambda x: x["ts"], reverse=True)

    macro_lines = [f"- [{it['ts']}] {it['title']}" for it in picked_macro[:22]]
    return related_lines, macro_lines


def _collect_cross_market_anchors(market_total_yi: float | None = None) -> str:
    """轻量读取跨市场外盘与利率/汇率缓存锚点（不阻塞主链路）。"""
    parts: list[str] = []
    if market_total_yi and market_total_yi > 0:
        parts.append(f"A股两市总成交约 {market_total_yi:.0f} 亿")

    try:
        ov = _fetch_overseas_intraday() or []
        if ov:
            ov_str = " / ".join(
                f"{x['name']} {x['pct']:+.2f}%"
                for x in ov
                if x.get("name") and x.get("pct") is not None
            )
            if ov_str:
                parts.append(f"外盘映射：{ov_str}")
    except Exception:
        pass

    try:
        yd_df = cache.cached("morning:cn_bond_10y", ttl=3600, fn=source.macro_bond_yields)
        if yd_df is not None and not yd_df.empty:
            cn10 = safe_round(yd_df.iloc[-1].get("cn_10y"), 3)
            us10 = safe_round(yd_df.iloc[-1].get("us_10y"), 3)
            if cn10:
                parts.append(f"10Y中债收益率 {cn10}%")
            if us10:
                parts.append(f"10Y美债收益率 {us10}%")
    except Exception:
        pass

    return "；".join(parts)


def generate_sector_causal_insight(payload: dict[str, Any]) -> dict[str, Any]:
    """结合盘面剪刀差结构、跨市场锚点、近期真实事件快讯与用户线索，生成去 AI 腔的深度因果归因。"""
    mode = str(payload.get("mode") or "pk").strip()
    group_id = str(payload.get("group_id") or "").strip()
    industry = str(payload.get("industry") or "").strip()
    period = str(payload.get("period") or "60d").strip()
    bench_date = str(payload.get("benchmark_date") or datetime.now().strftime("%Y-%m-%d")).strip()
    headline = str(payload.get("headline") or "行业主题对比").strip()
    subtitle = str(payload.get("subtitle") or "").strip()
    period_label = str(payload.get("period_label") or "近期").strip()
    baskets = payload.get("baskets") or []
    scissors = payload.get("scissors") or {}
    market_total_yi = payload.get("market_total_yi")
    custom_focus = str(payload.get("custom_focus") or "").strip()

    basket_facts: list[str] = []
    for b in baskets[:3]:
        fn = b.get("fundamentals") or {}
        stocks = [s for s in (b.get("stocks") or []) if not s.get("is_new_ipo")]
        by_amt = sorted(stocks, key=lambda s: float(s.get("amount_yi") or 0.0), reverse=True)[:3]
        core_str = "、".join(
            f"{s.get('name')}(今日{s.get('pct'):+.2f}%/{period_label}{s.get('period_pct'):+.1f}%)"
            if (s.get("pct") is not None and s.get("period_pct") is not None)
            else f"{s.get('name')}({s.get('pct')}%)"
            for s in by_amt
        ) or str(b.get("leader_text") or "--")

        recent_5d = b.get("recent_5d_return_pct")
        r5_txt = f"，近5日边际:{recent_5d:+.2f}%" if recent_5d is not None else ""
        crowd_txt = f"（占全A成交 {b.get('crowding_pct')}%）" if b.get("crowding_pct") else ""
        basket_facts.append(
            f"- 【{b.get('name')}】（定位：{b.get('desc') or '--'}）"
            f"今日均值:{b.get('today_avg_pct')}%（红盘 {b.get('up_count')}/{b.get('stock_count')} 家），"
            f"{period_label}累计:{b.get('period_return_pct')}%{r5_txt}（相对沪深300超额:{b.get('excess_vs_hs300_pct')}%）；"
            f"成交额:{b.get('total_amount_yi')}亿{crowd_txt}，换手:{b.get('avg_turnover')}%；"
            f"大成交核心权重表现：{core_str}；"
            f"[仅供背景参考、禁止在正文中照抄罗列的财务中位数：PE={fn.get('median_pe')}x, 净利同比={fn.get('median_profit_yoy')}%, 预期EPS增速={fn.get('median_fwd_eps_growth')}%, ROE={fn.get('median_roe')}%]"
        )

    spread_fact = ""
    if scissors:
        s_now = scissors.get("latest_spread_pct")
        s_5d = scissors.get("recent_5d_delta_pct")
        spread_fact = f"剪刀差状态：{scissors.get('label')} 当前累计 {s_now}%，其中近5个交易日边际变化 {s_5d:+.2f}%。" if s_5d is not None else f"剪刀差状态：{scissors.get('label')} 当前 {s_now}%。"

    related_news, macro_news = _collect_recent_catalyst_context(period, headline, subtitle, baskets, custom_focus)
    cross_anchors = _collect_cross_market_anchors(market_total_yi)
    style_hint = build_few_shot_style_prompt("行业主题对比", max_examples=1)

    sys_prompt = (
        "你是一位实战经验极强的买方策略与行业比较首席。请结合盘面剪刀差结构、跨市场锚点、近期真实新闻快讯以及投顾补充的归因线索，"
        "写出像真人资深投研复盘一样、一针见血的对客比较结论。\n\n"
        "【核心思考框架（必须先判断当前对比属于哪种逻辑，严禁套用同一模板）】：\n"
        "• 若是『同赛道双主线 / 内外映射对比』（如国产科技链 vs 英伟达链）：重点拆解各自的外部定价锚与脱钩/跷跷板原因"
        "（例如海外龙头治理/财报/地缘冲击导致海外映射链回调 vs 国内自主可控替代催化、新品突破或内需招标独立走强），切忌拿静态 PE 说事。\n"
        "• 若是『跨风格大类资产对比』（如高股息红利 vs 成长科技 vs 短线题材）：重点拆解宏观利率（10Y中债利差）、全市场量能水位（增量进攻还是存量防御）、"
        "风险偏好与短线情绪周期，不要用同一把 PE 尺子硬量三类不同属性的资金。\n"
        "• 若是『同行业细分对比或单行业深潜』：重点拆解政策/景气边际催化、弹性差异与核心中军权重带队成色。\n\n"
        "【反 AI 套话铁律（违反任意一条即为不合格）】：\n"
        "1. 严禁复述表格数据！上方图表已完整展示 PE/PB/净利同比/预期EPS增速/换手率，正文中严禁再罗列『A中位PE多少、B中位PE多少』。\n"
        "2. 严禁输出任何放之四海皆准的教科书废话！绝对禁止出现『剪刀差均值回归或趋势延续』『防范高换手端缩量分歧』『估值溢价方向需季报匹配一致预期，低估值看ROE与现金流』『整体来看』『值得注意的是』等套话。\n"
        "3. `key_variables`（⚡ 核心驱动与资金分歧）：必须讲清楚『为什么走出这样的分化/剪刀差』——点明真实事件催化、逻辑脱钩点或资金定价锚差异（70~135字）。"
        "若用户提供了【投顾核心归因线索】，必须以其为核心主轴，结合快讯库事实与盘面数据印证展开。\n"
        "4. `watch_signals`（👀 关键观察与应对路标，2~3条，每条32~65字）：只写具体、可证伪的盯盘变量！"
        "例如：具体的外部事件/财报/政策验证节点、外盘映射强弱反馈、大成交核心中军（可点名1~2只代表性权重，不带代码、不荐股）的量价承接、或具体的市场量能/利差阈值。"
        "自检标准：如果某条路标遮住板块名放到别的行业也成立，说明是废话，必须重写！\n"
        "5. 合规底线：严禁编造快讯库与输入中不存在的虚假事件或数字，严禁出现『必涨、稳赚、抄底、满仓』等违规承诺词。\n"
        "6. 只输出合法 JSON 对象：{\"stage_verdict\": \"60~105字阶段定调（点明区间与近期边际强弱格局及领涨结构）\", "
        "\"key_variables\": \"70~135字真实驱动归因与定价分歧\", \"watch_signals\": [\"具体路标1\", \"具体路标2\"]}"
        + style_hint
    )

    user_sections = [
        f"对比主题：{headline}" + (f"（{subtitle}）" if subtitle else ""),
        f"统计周期：{period_label}（基准日：{bench_date}）",
    ]
    if custom_focus:
        user_sections.append(f"🔥【投顾核心归因线索（最高优先级主轴）】：{custom_focus}")
    if cross_anchors:
        user_sections.append(f"跨市场与宏观锚点：{cross_anchors}")
    if spread_fact:
        user_sections.append(spread_fact)
    user_sections.append("各阵营盘面与中军结构：\n" + "\n".join(basket_facts))
    if related_news:
        user_sections.append("近期直接关联的真实新闻快讯时间线（按时间倒序）：\n" + "\n".join(related_news))
    if macro_news:
        user_sections.append("同期全市场重要宏观与主线背景快讯：\n" + "\n".join(macro_news))
    user_sections.append("请直接输出 JSON：")

    parsed, model_tag = llm.chat_json(
        messages=[
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": "\n\n".join(user_sections)},
        ],
        scene="sector_lens_insight",
        temperature=0.25,
        expected_type=dict,
    )
    verdict = str(parsed.get("stage_verdict") or "").strip()
    key_vars = str(parsed.get("key_variables") or "").strip()
    sigs = [str(x).strip() for x in (parsed.get("watch_signals") or []) if str(x).strip()][:3]

    from .fact_gate import require_numeric_grounding

    require_numeric_grounding(
        {"stage_verdict": verdict, "key_variables": key_vars, "watch_signals": sigs},
        [cross_anchors, spread_fact, basket_facts, related_news, macro_news],
    )

    target_key = build_insight_target_key(mode=mode, group_id=group_id, industry=industry, baskets=baskets)
    save_sector_insight(
        target_key=target_key,
        bench_date=bench_date,
        period=period,
        stage_verdict=verdict,
        key_variables=key_vars,
        watch_signals=sigs,
        source_mode="ai",
        model_name=model_tag,
        custom_focus=custom_focus,
    )

    return {
        "ok": True,
        "model": model_tag,
        "source_mode": "ai",
        "matched_news_count": len(related_news),
        "stage_verdict": verdict,
        "key_variables": key_vars,
        "watch_signals": sigs,
    }
