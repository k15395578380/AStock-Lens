"""持牌证券投顾合规校验与客观数据标题模板引擎（Phase 3）。

硬性红线：
- 零荐股买卖指令、零收益承诺与确定性夸大、零恐慌渲染、零违规诱导营销。
- 常规路径 0 延迟使用纯客观数据模板标题；若 AI 润色候选标题命中任何禁用词或长度异常，
  强制拦截并自动回退到客观模板标题（source="fallback_template"）。
"""
from __future__ import annotations

import re
from typing import Any

# 四大类持牌证券投顾禁用词库
COMPLIANCE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "荐股与买卖指令",
        re.compile(
            r"买入|卖出|抄底|逃顶|满仓|空仓|加仓|减仓|建仓|清仓|梭哈|追涨|杀跌|必买|目标价|止盈位|止损位|推荐代码"
        ),
    ),
    (
        "收益承诺与确定性夸大",
        re.compile(
            r"必涨|暴涨|翻倍|稳赚|保本|无风险|躺赚|捡钱|确定性机会|铁底|黄金坑|主升浪开启|闭眼买"
        ),
    ),
    (
        "恐慌渲染与极端情绪",
        re.compile(
            r"崩盘|暴跌预警|股灾|血洗|踩踏|赶紧跑|割肉|全线溃败"
        ),
    ),
    (
        "违规诱导营销",
        re.compile(
            r"私信领|回复关键词|免费诊股|加群|带单|内幕|主力建仓|庄家"
        ),
    ),
]


_NEGATION_EXEMPT_WORDS = frozenset({
    "买入", "卖出", "抄底", "逃顶", "满仓", "空仓", "加仓", "减仓", "建仓", "清仓", "梭哈", "追涨", "杀跌",
})
_OBJECTIVE_FLOW_WORDS = frozenset({"买入", "卖出"})
_NEGATION_PREFIX_RE = re.compile(
    r"(?:不急着|别急着|切忌|切勿|不要|不宜|不必|不用|无需|避免|警惕|谨防|防止|拒绝|暂不|先不|并非|不是|没有|严禁|忌|勿|别|不|莫|慎|少|未)[\u4e00-\u9fa5]{0,3}$"
)
_OBJECTIVE_FLOW_PREFIX_RE = re.compile(
    r"(?:净|北向|南向|外资|机构|主力|游资|融资|融券|大宗|回购|增持|席位|资金|陆股通|沪股通|深股通)$"
)


def _is_exempt_match(text: str, start: int, word: str) -> bool:
    before = text[max(0, start - 6):start]
    if word in _OBJECTIVE_FLOW_WORDS and _OBJECTIVE_FLOW_PREFIX_RE.search(before):
        return True
    if word in _NEGATION_EXEMPT_WORDS and _NEGATION_PREFIX_RE.search(before):
        return True
    return False


def check_advisor_compliance(text: str) -> dict[str, Any]:
    """对输入文本执行持牌投顾四大类禁用词强校验（放行否定式风控提醒与客观资金流统计）。"""
    s = str(text or "").strip()
    hits: list[str] = []
    categories: list[str] = []
    for cat, pat in COMPLIANCE_PATTERNS:
        cat_hit = False
        for m in pat.finditer(s):
            w = m.group(0)
            if _is_exempt_match(s, m.start(), w):
                continue
            cat_hit = True
            if w not in hits:
                hits.append(w)
        if cat_hit:
            categories.append(cat)
    passed = len(hits) == 0
    reason = "" if passed else f"命中投顾合规禁用词（{'/'.join(categories)}）：{'、'.join(hits)}"
    return {
        "passed": passed,
        "hits": hits,
        "reason": reason,
    }


def resolve_compliant_headline(
    template_headline: str,
    ai_candidate: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """常规路径使用 0 延迟模板标题；若提供 AI 候选标题，必须通过合规与长度校验，否则强制回退模板。"""
    tpl = str(template_headline or "").strip()
    cand = str(ai_candidate or "").strip().strip("【】「」\"'")
    if not cand:
        tpl_chk = check_advisor_compliance(tpl)
        return tpl, {
            "passed": bool(tpl_chk["passed"]),
            "hits": list(tpl_chk["hits"]),
            "source": "template",
        }

    chk = check_advisor_compliance(cand)
    if chk["passed"] and 8 <= len(cand) <= 28:
        return cand, {
            "passed": True,
            "hits": [],
            "source": "ai_polished",
        }
    return tpl, {
        "passed": True,
        "hits": list(chk["hits"]),
        "source": "fallback_template",
    }


def _pct_tone(val: float | None) -> str:
    if val is None:
        return "neutral"
    if val > 0.01:
        return "up"
    if val < -0.01:
        return "down"
    return "neutral"


def _fmt_pct(val: float | None) -> str:
    if val is None:
        return "--"
    return f"{val:+.2f}%"


def _fmt_yi(val: float | None) -> str:
    if val is None:
        return "--"
    if abs(val) >= 10000:
        return f"{val / 10000:.2f}万亿"
    return f"{val:,.0f}亿"


def build_morning_card_hero(
    *,
    anchors: list[dict[str, Any]] | None = None,
    intraday: list[dict[str, Any]] | None = None,
    prev_turnover_yi: float | None = None,
    top_sectors: list[str] | None = None,
    ai_candidate: str | None = None,
) -> dict[str, Any]:
    """晨报客观数据标题与 3 项核心指标。"""
    anchors = anchors or []
    intraday = intraday or []
    top_sectors = [str(s).strip() for s in (top_sectors or []) if str(s).strip()]

    # 提取隔夜纳指/道指/恒指
    us_item = next((x for x in (intraday + anchors) if "纳斯达克" in str(x.get("name") or "") or "纳指" in str(x.get("name") or "")), None)
    if us_item is None:
        us_item = next((x for x in (intraday + anchors) if x.get("pct") is not None), None)
    hk_item = next((x for x in (intraday + anchors) if "恒生" in str(x.get("name") or "") or "恒指" in str(x.get("name") or "")), None)

    us_name = str((us_item or {}).get("name") or "隔夜外盘").replace("隔夜", "")
    us_pct = (us_item or {}).get("pct")
    hk_pct = (hk_item or {}).get("pct")

    parts: list[str] = []
    if us_pct is not None:
        parts.append(f"{us_name}{_fmt_pct(float(us_pct))}")
    if prev_turnover_yi:
        parts.append(f"前日两市成交{_fmt_yi(float(prev_turnover_yi))}")
    if top_sectors:
        parts.append(f"关注{top_sectors[0]}")
    template_headline = "，".join(parts) if parts else "隔夜外盘与盘前核心数据速览"

    headline, compliance = resolve_compliant_headline(template_headline, ai_candidate=ai_candidate)
    hero_stats = [
        {
            "label": us_name[:8],
            "value": _fmt_pct(float(us_pct)) if us_pct is not None else "--",
            "tone": _pct_tone(float(us_pct) if us_pct is not None else None),
        },
        {
            "label": "恒生映射" if hk_item else "前日两市成交",
            "value": (
                _fmt_pct(float(hk_pct))
                if (hk_item and hk_pct is not None)
                else (_fmt_yi(float(prev_turnover_yi)) if prev_turnover_yi else "--")
            ),
            "tone": _pct_tone(float(hk_pct) if (hk_item and hk_pct is not None) else None),
        },
        {
            "label": "前日成交" if hk_item else "活跃方向",
            "value": (
                _fmt_yi(float(prev_turnover_yi))
                if (hk_item and prev_turnover_yi)
                else (top_sectors[0] if top_sectors else "均衡观察")
            ),
            "tone": "neutral",
        },
    ]
    return {
        "headline": headline,
        "template_headline": template_headline,
        "hero_stats": hero_stats,
        "compliance": compliance,
    }


def build_intraday_card_hero(
    *,
    indices_bar: list[dict[str, Any]] | None = None,
    five_gauges: dict[str, Any] | None = None,
    breadth: dict[str, Any] | None = None,
    ai_candidate: str | None = None,
) -> dict[str, Any]:
    """盘中驾驶舱客观数据标题与 3 项核心指标。"""
    indices_bar = indices_bar or []
    five_gauges = five_gauges or {}
    breadth = breadth or {}

    sh = next((x for x in indices_bar if str(x.get("symbol") or "") == "sh000001" or "上证" in str(x.get("name") or "")), None)
    if sh is None and indices_bar:
        sh = indices_bar[0]
    sh_pct = float(sh["pct"]) if (sh and sh.get("pct") is not None) else None

    vol = five_gauges.get("volume_pulse") or {}
    est_yi = vol.get("est_full_day_yi") or vol.get("current_turnover_yi")
    diff_yi = vol.get("vol_diff_yi")

    me = five_gauges.get("money_effect") or {}
    up_cnt = int(breadth.get("up_total") or me.get("up_count") or 0)
    down_cnt = int(breadth.get("down_total") or me.get("down_count") or 0)

    vol_tag = ""
    if est_yi:
        if diff_yi is not None and abs(float(diff_yi)) >= 200:
            vol_tag = f"预计成交{_fmt_yi(float(est_yi))}({'放量' if float(diff_yi) > 0 else '缩量'}{abs(float(diff_yi)):.0f}亿)"
        else:
            vol_tag = f"预计成交{_fmt_yi(float(est_yi))}"

    sh_tag = f"沪指{_fmt_pct(sh_pct)}" if sh_pct is not None else "盘中大盘震荡"
    breadth_tag = "涨多跌少" if up_cnt > down_cnt else ("跌多涨少" if down_cnt > up_cnt else "涨跌均衡")
    template_headline = "，".join(x for x in (sh_tag, vol_tag, breadth_tag) if x)

    headline, compliance = resolve_compliant_headline(template_headline, ai_candidate=ai_candidate)
    vol_val = _fmt_yi(float(est_yi)) if est_yi else "--"
    if est_yi and diff_yi is not None:
        vol_val = f"{vol_val} ({float(diff_yi):+,.0f}亿)"
    hero_stats = [
        {"label": "上证指数", "value": _fmt_pct(sh_pct), "tone": _pct_tone(sh_pct)},
        {"label": "预计全天成交", "value": vol_val, "tone": _pct_tone(float(diff_yi) if diff_yi is not None else None)},
        {
            "label": "涨跌家数",
            "value": f"{up_cnt:,} / {down_cnt:,}" if (up_cnt or down_cnt) else "--",
            "tone": "up" if up_cnt > down_cnt else ("down" if down_cnt > up_cnt else "neutral"),
        },
    ]
    return {
        "headline": headline,
        "template_headline": template_headline,
        "hero_stats": hero_stats,
        "compliance": compliance,
    }


def build_review_card_hero(
    *,
    indices: list[dict[str, Any]] | None = None,
    total_turnover_yi: float | None = None,
    turnover_diff_yi: float | None = None,
    up_count: int = 0,
    down_count: int = 0,
    limit_up_count: int = 0,
    ai_candidate: str | None = None,
) -> dict[str, Any]:
    """盘后复盘客观数据标题与 3 项核心指标。"""
    indices = indices or []
    sh = next((x for x in indices if str(x.get("symbol") or "") == "sh000001" or "上证" in str(x.get("name") or "")), None)
    if sh is None and indices:
        sh = indices[0]
    sh_pct = float(sh["pct"]) if (sh and sh.get("pct") is not None) else None

    vol_part = ""
    if total_turnover_yi:
        if turnover_diff_yi is not None and abs(float(turnover_diff_yi)) >= 50:
            dir_s = "放量" if float(turnover_diff_yi) > 0 else "缩量"
            vol_part = f"两市成交{_fmt_yi(float(total_turnover_yi))}{dir_s}{abs(float(turnover_diff_yi)):.0f}亿"
        else:
            vol_part = f"两市成交{_fmt_yi(float(total_turnover_yi))}"

    sh_part = f"沪指收{'涨' if (sh_pct or 0) >= 0 else '跌'}{abs(sh_pct):.2f}%" if sh_pct is not None else "盘后大盘复盘"
    b_part = "涨多跌少" if up_count > down_count else ("跌多涨少" if down_count > up_count else "")
    template_headline = "，".join(x for x in (vol_part, f"{sh_part}{b_part}") if x)

    headline, compliance = resolve_compliant_headline(template_headline, ai_candidate=ai_candidate)
    vol_val = _fmt_yi(float(total_turnover_yi)) if total_turnover_yi else "--"
    if total_turnover_yi and turnover_diff_yi is not None:
        vol_val = f"{vol_val} ({float(turnover_diff_yi):+,.0f}亿)"
    hero_stats = [
        {"label": "上证指数", "value": _fmt_pct(sh_pct), "tone": _pct_tone(sh_pct)},
        {"label": "两市成交", "value": vol_val, "tone": _pct_tone(float(turnover_diff_yi) if turnover_diff_yi is not None else None)},
        {
            "label": "涨跌家数",
            "value": f"{up_count:,} / {down_count:,}" if (up_count or down_count) else (f"涨停 {limit_up_count} 家" if limit_up_count else "--"),
            "tone": "up" if up_count > down_count else ("down" if down_count > up_count else "neutral"),
        },
    ]
    return {
        "headline": headline,
        "template_headline": template_headline,
        "hero_stats": hero_stats,
        "compliance": compliance,
    }


def build_sector_card_hero(
    *,
    baskets: list[dict[str, Any]] | None = None,
    period_label: str = "区间",
    single_name: str | None = None,
    single_pct: float | None = None,
    single_pe: float | None = None,
    ai_candidate: str | None = None,
) -> dict[str, Any]:
    """行业与主题透视镜客观数据标题与 3 项核心指标。"""
    if single_name:
        pct_s = _fmt_pct(single_pct)
        pe_s = f"PE中位数{single_pe:.1f}倍" if single_pe else "估值与走势透视"
        template_headline = f"{single_name}{period_label}{pct_s}，{pe_s}"
        headline, compliance = resolve_compliant_headline(template_headline, ai_candidate=ai_candidate)
        return {
            "headline": headline,
            "template_headline": template_headline,
            "hero_stats": [
                {"label": single_name[:8], "value": pct_s, "tone": _pct_tone(single_pct)},
                {"label": "PE中位数", "value": f"{single_pe:.1f}x" if single_pe else "--", "tone": "neutral"},
                {"label": "观察周期", "value": period_label, "tone": "neutral"},
            ],
            "compliance": compliance,
        }

    baskets = baskets or []
    ranked = sorted(
        baskets,
        key=lambda x: float(x.get("period_return_pct") if x.get("period_return_pct") is not None else -9999.0),
        reverse=True,
    )
    if ranked:
        lead = ranked[0]
        lead_name = str(lead.get("name") or "领涨主线")
        lead_ret = lead.get("period_return_pct")
        lead_exc = lead.get("excess_vs_hs300_pct")
        lead_pe = ((lead.get("fundamentals") or {}).get("median_pe"))
        template_headline = f"{lead_name}{period_label}领涨{_fmt_pct(lead_ret)}，跑赢沪深300{_fmt_pct(lead_exc)}" if lead_exc is not None else f"{lead_name}{period_label}表现居前（{_fmt_pct(lead_ret)}）"
        headline, compliance = resolve_compliant_headline(template_headline, ai_candidate=ai_candidate)
        hero_stats = [
            {"label": f"领涨·{lead_name[:6]}", "value": _fmt_pct(lead_ret), "tone": _pct_tone(lead_ret)},
            {"label": "超额沪深300", "value": _fmt_pct(lead_exc), "tone": _pct_tone(lead_exc)},
            {"label": "PE中位数", "value": f"{float(lead_pe):.1f}x" if lead_pe else "--", "tone": "neutral"},
        ]
    else:
        template_headline = f"行业与主题{period_label}强弱与估值对比"
        headline, compliance = resolve_compliant_headline(template_headline, ai_candidate=ai_candidate)
        hero_stats = [
            {"label": "观察周期", "value": period_label, "tone": "neutral"},
            {"label": "对比篮子", "value": f"{len(baskets)} 组", "tone": "neutral"},
            {"label": "状态", "value": "客观跟踪", "tone": "neutral"},
        ]
    return {
        "headline": headline,
        "template_headline": template_headline,
        "hero_stats": hero_stats,
        "compliance": compliance,
    }
