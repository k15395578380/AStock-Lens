"""P1 周期战略研报引擎 V3（自然周期双锚：上周→下周 / 上月→下月 / 去年→下年 + 主笔单一鲜明动作去 AI 腔）。

核心升级：
1. 自然周期双锚引擎（Review Window × Forecast Window）：
   - 周报：精确对齐自然交易周（上周一~五复盘 → 下周一~五作战），兼容周五收盘后自动切入本周收官。
   - 月报：精确对齐自然月（上月1日~月末复盘 → 下月1日~月末展望），支持一键切换本月至今(MTD)。
   - 年报：精确对齐自然年（去年1月1日~12月31日复盘 → 下年全年配置蓝图），支持切换今年迄今(YTD)。
2. 跨模块免费金矿打通：
   - 全球大类资产人民币口径排行（红利/黄金/国债/纳指/恒生科技）。
   - 周报：上周周一~五逐日节奏 + 联动 ipo_radar_service 下周打新与抽血提醒。
   - 月报：下月 1~31 日完整催化日历 + 联动 thesis_service 核心主线追踪。
   - 年报：去年 Q1~Q4 季度节奏拆解 + 下年沪深300 3×3 赔率矩阵 + 下年四季政策与财报路线图。
3. 彻底去 AI 腔（主笔第一人称单一鲜明动作）：
   - 废除骑墙式“若……则……”与机械双栏客服话术，采用【鲜明定调 + 主笔第一人称单一打法 + 聚焦方向 + 避坑提示 + 唯一看错前提】，内置 Anti-AI-Slop 黑名单校验。
"""
from __future__ import annotations

import calendar as pycal
import json
import logging
import re
import time
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import desc, select

from ..db import NewsItem, Report, SessionLocal, get_setting, set_setting
from ..market_store import market_store
from . import cache, llm
from .anti_ai_slop import AI_SLOP_PATTERNS, HUMAN_COMPLIANCE_FOOTER, audit_anti_ai_slop
from .compliance_guard import check_advisor_compliance
from .etf_flow_service import get_etf_flow_overview
from .fact_guard import NumericGroundingError, require_numeric_grounding
from .market_calendar import is_trade_date, latest_trade_date
from .periodic_data_ledger import (
    backfill_daily_facts_from_reports,
    build_annual_next_year_roadmap,
    compute_hs300_next_year_matrix,
    compute_hs300_return_attribution,
    compute_macro_regime_snapshot,
    compute_style_diagnostics,
    get_annual_quarterly_breakdown,
    get_global_cross_asset_performance,
    get_index_period_performance,
    get_industry_period_ranking,
    get_weekly_daily_rhythm,
    sync_macro_and_erp_ledger,
)
from .style_memory_service import build_few_shot_style_prompt
from .thesis_service import list_theses
from .utils import clean_json, safe_round
from .weekly_review_service import _fetch_upcoming_macro_calendar

log = logging.getLogger(__name__)

PERIODIC_CFG_KEY = "periodic_report_config_v1"
DEFAULT_PERIODIC_CONFIG: dict[str, Any] = {
    "card_title": "周期战略研报",
    "author_tag": "投研服务专席",
    "template": "classic",
    "compliance_footer": HUMAN_COMPLIANCE_FOOTER,
}

GRANULARITY_META: dict[str, dict[str, Any]] = {
    "weekly": {
        "key": "weekly",
        "label": "周度战略研报",
        "short_label": "周报",
        "horizon_tag": "上周复盘 → 下周作战",
        "trade_days": 5,
        "news_lookback_days": 7,
        "calendar_days": 10,
    },
    "monthly": {
        "key": "monthly",
        "label": "月度宏观战略研报",
        "short_label": "月报",
        "horizon_tag": "上月归因 → 下月配置",
        "trade_days": 22,
        "news_lookback_days": 32,
        "calendar_days": 32,
    },
    "annual": {
        "key": "annual",
        "label": "年度大周期战略研报",
        "short_label": "年报",
        "horizon_tag": "去年审计 → 下年蓝图",
        "trade_days": 240,
        "news_lookback_days": 90,
        "calendar_days": 30,
    },
}


def get_periodic_config() -> dict[str, Any]:
    saved = get_setting(PERIODIC_CFG_KEY, {}) or {}
    if not isinstance(saved, dict):
        saved = {}
    return {**DEFAULT_PERIODIC_CONFIG, **saved}


def save_periodic_config(payload: dict[str, Any]) -> dict[str, Any]:
    cur = get_periodic_config()
    for k in ("card_title", "author_tag", "template", "compliance_footer"):
        if k in payload and payload[k] is not None:
            cur[k] = str(payload[k]).strip() or DEFAULT_PERIODIC_CONFIG[k]
    if cur["template"] not in ("classic", "blackgold", "wechat"):
        cur["template"] = "classic"
    set_setting(PERIODIC_CFG_KEY, cur)
    return cur


def _month_bounds(y: int, m: int) -> tuple[date, date]:
    last_day = pycal.monthrange(y, m)[1]
    return date(y, m, 1), date(y, m, last_day)


def _shift_month(y: int, m: int, delta: int) -> tuple[int, int]:
    total = y * 12 + (m - 1) + delta
    return total // 12, total % 12 + 1


def resolve_natural_period_bounds(
    granularity: str,
    end_date: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """自然周期双锚解析：严格对齐上周→下周、上月→下月、去年→下年，并生成可选自然期列表。"""
    now_dt = now or datetime.now()
    today = now_dt.date()
    hm = now_dt.hour * 100 + now_dt.minute
    g_key = granularity if granularity in GRANULARITY_META else "weekly"

    if g_key == "weekly":
        cur_mon = today - timedelta(days=today.weekday())
        cur_fri = cur_mon + timedelta(days=4)
        # 周五 15:15 后或周末打开：本周已收官，默认复盘本周、展望下周；周一~周五盘中：默认复盘上周、展望本周
        is_week_done = (today.weekday() >= 5) or (today.weekday() == 4 and hm >= 1515)
        default_mon = cur_mon if is_week_done else (cur_mon - timedelta(days=7))

        if end_date:
            try:
                ref_d = datetime.strptime(end_date[:10], "%Y-%m-%d").date()
                rev_mon = ref_d - timedelta(days=ref_d.weekday())
            except Exception:
                rev_mon = default_mon
        else:
            rev_mon = default_mon

        rev_fri = rev_mon + timedelta(days=4)
        fc_mon = rev_mon + timedelta(days=7)
        fc_fri = fc_mon + timedelta(days=4)
        iso_y, iso_w, _ = rev_mon.isocalendar()
        fc_y, fc_w, _ = fc_mon.isocalendar()

        avail: list[dict[str, str]] = []
        start_anchor = cur_mon if today.weekday() >= 0 else default_mon
        for i in range(8):
            m_i = start_anchor - timedelta(days=7 * i)
            f_i = m_i + timedelta(days=4)
            iy, iw, _ = m_i.isocalendar()
            nm_i = m_i + timedelta(days=7)
            _, nw, _ = nm_i.isocalendar()
            tag = "（本周收官）" if (m_i == cur_mon and is_week_done) else ("（本周迄今）" if m_i == cur_mon else ("（上周）" if m_i == cur_mon - timedelta(days=7) else ""))
            avail.append({
                "value": f_i.strftime("%Y-%m-%d"),
                "label": f"{iy}年第{iw}周 {tag}({m_i.strftime('%m-%d')}~{f_i.strftime('%m-%d')}) → 展望第{nw}周",
            })

        rev_short = "本周" if (rev_mon == cur_mon) else "上周"
        fc_short = "下周" if (fc_mon > cur_mon) else "本周"
        return {
            "review_start": rev_mon.strftime("%Y-%m-%d"),
            "review_end": min(rev_fri, today).strftime("%Y-%m-%d") if rev_mon == cur_mon and not is_week_done else rev_fri.strftime("%Y-%m-%d"),
            "review_key_date": rev_fri.strftime("%Y-%m-%d"),
            "review_label": f"{rev_mon.strftime('%Y.%m.%d')}–{rev_fri.strftime('%m.%d')}",
            "review_short": rev_short,
            "forecast_start": fc_mon.strftime("%Y-%m-%d"),
            "forecast_end": fc_fri.strftime("%Y-%m-%d"),
            "forecast_label": f"{fc_mon.strftime('%m.%d')}–{fc_fri.strftime('%m.%d')}",
            "forecast_short": fc_short,
            "expected_days": 5,
            "available_periods": avail,
        }

    if g_key == "monthly":
        cur_last_day = pycal.monthrange(today.year, today.month)[1]
        is_month_done = (today.day == cur_last_day and hm >= 1515)
        def_y, def_m = (today.year, today.month) if is_month_done else _shift_month(today.year, today.month, -1)

        if end_date:
            try:
                ref_d = datetime.strptime(end_date[:10], "%Y-%m-%d").date()
                ry, rm = ref_d.year, ref_d.month
            except Exception:
                ry, rm = def_y, def_m
        else:
            ry, rm = def_y, def_m

        rev_s, rev_e = _month_bounds(ry, rm)
        fy, fm = _shift_month(ry, rm, 1)
        fc_s, fc_e = _month_bounds(fy, fm)
        is_mtd = (ry == today.year and rm == today.month and not is_month_done)

        avail = []
        for delta in range(0, -7, -1):
            yi, mi = _shift_month(today.year, today.month, delta)
            _, ei = _month_bounds(yi, mi)
            ny, nm = _shift_month(yi, mi, 1)
            tag = "（本月迄今）" if (delta == 0 and not is_month_done) else ("（上月）" if delta == -1 else "")
            avail.append({
                "value": ei.strftime("%Y-%m-%d"),
                "label": f"{yi}年{mi:02d}月{tag} → 展望{ny}年{nm:02d}月",
            })

        return {
            "review_start": rev_s.strftime("%Y-%m-%d"),
            "review_end": min(rev_e, today).strftime("%Y-%m-%d") if is_mtd else rev_e.strftime("%Y-%m-%d"),
            "review_key_date": rev_e.strftime("%Y-%m-%d"),
            "review_label": f"{ry}年{rm}月{'(MTD)' if is_mtd else ''}",
            "review_short": f"{rm}月",
            "forecast_start": fc_s.strftime("%Y-%m-%d"),
            "forecast_end": fc_e.strftime("%Y-%m-%d"),
            "forecast_label": f"{fy}年{fm}月",
            "forecast_short": f"{fm}月",
            "expected_days": 22,
            "available_periods": avail,
        }

    # annual: 严格自然年（去年 1/1 ~ 12/31 → 下年全年），同时支持一键切换今年迄今(YTD)
    is_year_done = (today.month == 12 and today.day >= 29 and hm >= 1515)
    def_yr = today.year if is_year_done else (today.year - 1)

    if end_date:
        try:
            ry = int(end_date[:4])
        except Exception:
            ry = def_yr
    else:
        ry = def_yr

    is_ytd = (ry == today.year and not is_year_done)
    rev_s_str = f"{ry}-01-01"
    rev_e_str = today.strftime("%Y-%m-%d") if is_ytd else f"{ry}-12-31"
    fy = ry + 1

    avail = [
        {
            "value": f"{today.year}-12-31",
            "label": f"{today.year}年度{'（今年迄今YTD）' if not is_year_done else ''} → 展望{today.year + 1}年度",
        },
        {
            "value": f"{today.year - 1}-12-31",
            "label": f"{today.year - 1}年度（去年完整年）→ 展望{today.year}年度",
        },
        {
            "value": f"{today.year - 2}-12-31",
            "label": f"{today.year - 2}年度 → 展望{today.year - 1}年度",
        },
    ]

    return {
        "review_start": rev_s_str,
        "review_end": rev_e_str,
        "review_key_date": f"{ry}-12-31",
        "review_label": f"{ry}年度{'(YTD)' if is_ytd else ''}",
        "review_short": f"{ry}年",
        "forecast_start": f"{fy}-01-01",
        "forecast_end": f"{fy}-12-31",
        "forecast_label": f"{fy}年度",
        "forecast_short": f"{fy}年",
        "expected_days": 240,
        "forecast_year": fy,
        "available_periods": avail,
    }


def _fetch_next_week_ipo_digest(forecast_start: str, forecast_end: str) -> dict[str, Any]:
    """周报专属联动：拉取下周打新雷达（A股新股/可转债）摘要，零额外成本。"""
    cache_key = f"periodic:ipo_digest_v2:{forecast_start}"

    def _load() -> dict[str, Any]:
        try:
            from .ipo_radar_service import get_ipo_radar_workspace

            today_s = datetime.now().strftime("%Y-%m-%d")
            offset = 1 if forecast_start > today_s else 0
            ws = get_ipo_radar_workspace(week_offset=offset, force=False)
            counts = ws.get("summary_counts") or {}
            a_cnt = int(counts.get("week_a_apply") or 0)
            cb_cnt = int(counts.get("week_kzz_apply") or 0)
            items: list[str] = []
            for day in ws.get("week_timeline") or []:
                for ev in day.get("events") or []:
                    if ev.get("event_type") == "apply":
                        items.append(f"{ev.get('event_label')} {ev.get('name')}（{day.get('label')}）")
            return {
                "available": True,
                "a_count": a_cnt,
                "cb_count": cb_cnt,
                "summary": f"A股新股 {a_cnt} 只 · 可转债 {cb_cnt} 只",
                "highlights": items[:5],
            }
        except Exception as e:  # noqa: BLE001
            log.debug("周报联动打新雷达跳过: %s", e)
            return {"available": False, "summary": "", "highlights": []}

    return cache.cached(cache_key, ttl=3600, fn=_load) or {"available": False, "summary": "", "highlights": []}


def _load_prior_period_verification(granularity: str, current_key_date: str, indices: list[dict[str, Any]]) -> dict[str, Any]:
    """自动回溯同周期上一期已保存研报的核心判断，形成对客可信赖的「上期验真闭环」。"""
    try:
        with SessionLocal() as s:
            prev = s.execute(
                select(Report)
                .where(
                    Report.kind == "periodic_report",
                    Report.ref == granularity,
                    Report.date < current_key_date,
                )
                .order_by(desc(Report.date))
                .limit(1)
            ).scalar_one_or_none()
    except Exception:
        prev = None

    if not prev or not isinstance(prev.data, dict):
        return {"has_prior": False, "prior_date": "", "prior_thesis": "", "actual_outcome": ""}

    pdata = prev.data
    prior_thesis = (
        str((pdata.get("advice") or {}).get("stance_headline") or "").strip()
        or str((pdata.get("outlook") or {}).get("headline") or "").strip()
        or str(pdata.get("executive_summary") or "").strip()
    )
    sh = next((x for x in indices if x.get("symbol") == "sh000001"), {})
    cy = next((x for x in indices if x.get("symbol") == "sz399006"), {})
    actual = f"本期实盘：上证 {sh.get('period_pct', 0):+.2f}%、创业板 {cy.get('period_pct', 0):+.2f}%"
    return {
        "has_prior": bool(prior_thesis),
        "prior_date": prev.date,
        "prior_thesis": prior_thesis[:140],
        "actual_outcome": actual,
    }


def _calc_window_return_from_duckdb(store_code: str, start_d: str, end_d: str) -> float | None:
    """从本地 DuckDB 离线计算某指数在指定展望窗口内的真实区间涨跌幅（零网络开销）。"""
    try:
        dt_s = datetime.strptime(start_d[:10], "%Y-%m-%d").date()
        lookback = (dt_s - timedelta(days=12)).strftime("%Y-%m-%d")
        df = market_store.get_daily_bars(store_code, start=lookback, end=end_d[:10])
        if df is None or df.empty:
            return None
        dates_col = df["date"].astype(str).str.slice(0, 10)
        in_win = df[(dates_col >= start_d[:10]) & (dates_col <= end_d[:10])]
        if in_win.empty:
            return None
        before = df[dates_col < start_d[:10]]
        if not before.empty:
            base_close = float(before.iloc[-1]["close"])
        elif len(in_win) >= 2:
            base_close = float(in_win.iloc[0]["close"])
        else:
            return None
        end_close = float(in_win.iloc[-1]["close"])
        if base_close <= 0:
            return None
        return safe_round((end_close - base_close) / base_close * 100.0, 2)
    except Exception:
        return None


def _build_track_record(granularity: str, current_key_date: str, limit: int = 6) -> list[dict[str, Any]]:
    """P0 主笔历史观点记分牌：拉取最近 4~6 期历史研报定调，并与 DuckDB 后续真实宽基涨跌客观对照。"""
    try:
        with SessionLocal() as s:
            rows = s.execute(
                select(Report)
                .where(
                    Report.kind == "periodic_report",
                    Report.ref == granularity,
                    Report.date < current_key_date,
                )
                .order_by(desc(Report.date))
                .limit(limit)
            ).scalars().all()
    except Exception:
        return []

    records: list[dict[str, Any]] = []
    for r in rows:
        pdata = r.data if isinstance(r.data, dict) else {}
        stance = (
            str((pdata.get("advice") or {}).get("stance_headline") or "").strip()
            or str((pdata.get("outlook") or {}).get("headline") or "").strip()
            or str(pdata.get("executive_summary") or "").strip()
        )
        if not stance:
            continue
        b = pdata.get("bounds") if isinstance(pdata.get("bounds"), dict) else None
        if not b or not b.get("forecast_start") or not b.get("forecast_end"):
            b = resolve_natural_period_bounds(granularity, end_date=r.date)
        fc_s = str(b.get("forecast_start") or "")[:10]
        fc_e = str(b.get("forecast_end") or "")[:10]
        hs300_pct = _calc_window_return_from_duckdb("IDX_SH000300", fc_s, fc_e) if (fc_s and fc_e) else None
        cy_pct = _calc_window_return_from_duckdb("IDX_SZ399006", fc_s, fc_e) if (fc_s and fc_e) else None
        records.append({
            "report_date": r.date,
            "forecast_label": str(b.get("forecast_label") or f"{fc_s}–{fc_e}"),
            "stance": stance[:64],
            "hs300_pct": hs300_pct,
            "cy_pct": cy_pct,
            "verified": (hs300_pct is not None) or (cy_pct is not None),
        })
    return records


def _format_cal_label(ev: dict[str, Any]) -> str:
    dt = str(ev.get("date") or "")[5:10]
    reg = str(ev.get("region") or "").strip()
    title = str(ev.get("event") or "").strip()
    if reg and title.startswith(reg):
        title = title[len(reg):].lstrip(" ：:-")
    return f"{dt}{reg}{title}"


def _pick_core_catalysts(upcoming_cal: list[dict[str, Any]]) -> str:
    """仅提取对 A 股有实质定价权的核心催化（中国政策/金融数据、美联储/美核心通胀、欧日利率决议），过滤日常海外问卷。"""
    core: list[dict[str, Any]] = []
    for e in upcoming_cal or []:
        score = e.get("relevance_score")
        if score is not None:
            if int(score) >= 40:
                core.append(e)
        else:
            reg = str(e.get("region") or "")
            title = str(e.get("event") or "")
            if "中国" in reg or "美国" in reg or any(k in title for k in ("利率决议", "美联储", "降息", "加息", "央行行长")):
                core.append(e)
    picked = core[:3]
    if not picked:
        return "国内增量政策、社融信贷与成交额能否持续放量"
    return "、".join(_format_cal_label(e) for e in picked)


def _classify_leading_theme(top_inds: list[dict[str, Any]]) -> dict[str, str]:
    """根据当周真实领涨行业归类主线，杜绝把内需消费/家电硬写成出海制造。"""
    names = [str(x.get("name") or "") for x in (top_inds or [])[:5]]
    joined = " ".join(names)
    buckets = [
        ("内需消费与家电景气", ("旅游", "酒店", "白酒", "饮料", "食品", "家电", "厨卫", "零售", "教育", "美容", "影视", "纺织", "家居")),
        ("科技成长与高端制造", ("半导体", "电子", "通信", "计算机", "软件", "军工", "机器人", "自动化", "电机", "算力", "传媒")),
        ("顺周期与资源品", ("贵金属", "金属", "有色", "煤炭", "油气", "化工", "造纸", "钢铁", "建材")),
        ("出海与全球制造", ("电网", "工程机械", "航运", "汽车零部件", "船舶", "光伏", "风电")),
        ("高股息红利防守", ("银行", "保险", "水电", "电力", "燃气", "公路", "铁路", "运营商")),
    ]
    best_label = "景气轮动方向"
    best_hits = 0
    for label, kws in buckets:
        hits = sum(1 for nm in names if any(k in nm for k in kws))
        if hits > best_hits:
            best_hits = hits
            best_label = label
    if best_hits == 0 and names:
        best_label = f"{names[0]}等领涨主线"
    return {"theme_label": best_label, "top_names": "、".join(names[:3]) or "主线板块", "raw_joined": joined}


def _classify_market_regime_state(
    turnover_summary: dict[str, Any],
    weekly_rhythm: list[dict[str, Any]] | None,
    top_inds: list[dict[str, Any]],
) -> dict[str, Any]:
    """量能×情绪×真实主线状态机，替代写死的“红利底仓”模板。"""
    avg_tv = turnover_summary.get("avg_turnover_yi")
    tv_diff = turnover_summary.get("diff_pct")
    avg_temp = turnover_summary.get("avg_sentiment_temp")
    latest_temp = None
    if weekly_rhythm:
        temps = [x.get("sentiment_temp") for x in weekly_rhythm if x.get("sentiment_temp") is not None]
        if temps:
            latest_temp = float(temps[-1])
    eff_temp = avg_temp if avg_temp is not None else latest_temp
    theme = _classify_leading_theme(top_inds)

    if (latest_temp is not None and latest_temp >= 82) or (eff_temp is not None and eff_temp >= 78):
        state = "overheated_divergence"
        state_label = "高潮偏热分歧市"
    elif ((avg_tv is not None and avg_tv >= 13000) or (tv_diff is not None and tv_diff >= 8.0)) and (eff_temp is None or eff_temp >= 55):
        state = "active_bull"
        state_label = "放量多头活跃市"
    elif (avg_tv is not None and avg_tv < 9500) or (eff_temp is not None and eff_temp < 42):
        state = "cold_defensive"
        state_label = "缩量低温防守市"
    else:
        state = "balanced_rotation"
        state_label = "温和震荡轮动市"

    return {
        "state": state,
        "state_label": state_label,
        "avg_turnover_yi": avg_tv,
        "avg_temp": eff_temp,
        "latest_temp": latest_temp,
        **theme,
    }


def _build_rule_narrative(
    granularity: str,
    bounds: dict[str, Any],
    indices: list[dict[str, Any]],
    cross_assets: list[dict[str, Any]],
    attribution: dict[str, Any],
    industries: dict[str, Any],
    macro: dict[str, Any],
    turnover_summary: dict[str, Any],
    etf_note: str,
    upcoming_cal: list[dict[str, Any]],
    prior_verif: dict[str, Any],
    weekly_rhythm: list[dict[str, Any]] | None = None,
    ipo_digest: dict[str, Any] | None = None,
    annual_quarters: list[dict[str, Any]] | None = None,
    derived: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """基于 DuckDB 客观事实生成确定性四幕基线（严格去 AI 腔，采用主笔单一鲜明动作）。"""
    meta = GRANULARITY_META.get(granularity) or GRANULARITY_META["weekly"]
    rev_lbl = bounds.get("review_short") or bounds["review_label"]
    fc_lbl = bounds.get("forecast_short") or bounds["forecast_label"]

    sh = next((x for x in indices if x.get("symbol") == "sh000001"), {})
    sz_comp = next((x for x in indices if x.get("symbol") == "sz399106"), {})
    cy = next((x for x in indices if x.get("symbol") == "sz399006"), {})
    hs300 = next((x for x in indices if x.get("symbol") == "sh000300"), {})
    kc50 = next((x for x in indices if x.get("symbol") == "sh000688"), {})

    top_inds = industries.get("top") or []
    bot_inds = industries.get("bottom") or []
    crowd_inds = industries.get("crowding_top") or []

    top_str = "、".join(f"{x['name']}({x['period_pct']:+.2f}%)" for x in top_inds[:3]) or "待行业台账积累"
    bot_str = "、".join(f"{x['name']}({x['period_pct']:+.2f}%)" for x in bot_inds[:3]) or "待行业台账积累"
    crowd_str = "、".join(f"{x['name']}(成交占比 {x['avg_crowding_pct']}%)" for x in crowd_inds[:2] if x.get("avg_crowding_pct")) or "高位热门题材"
    ca_top = cross_assets[0] if cross_assets else None
    ca_bot = cross_assets[-1] if len(cross_assets) >= 2 else None
    ca_txt = (
        f"跨市场对比看，{ca_top['name']}({ca_top['period_pct']:+.2f}%)表现最好，{ca_bot['name']}({ca_bot['period_pct']:+.2f}%)垫底。"
        if (ca_top and ca_bot)
        else ""
    )

    erp = macro.get("erp") or {}
    liq = macro.get("liquidity") or {}
    cyc = macro.get("cycle") or {}
    trans = macro.get("transmission_matrix") or []

    # 一、谁涨了、谁跌了（直白数据 + 结构归因）
    attr_txt = ""
    if attribution.get("available"):
        attr_txt = (
            f"拆开看，沪深300 这波 {attribution['total_pct']:+.2f}% 里，市场情绪抬估值贡献了 {attribution['pe_contribution_pct']:+.2f}%、"
            f"企业真实盈利贡献了 {attribution['eps_contribution_pct']:+.2f}%（属于「{attribution['driver_label']}」）。"
        )
    avg_tv = turnover_summary.get("avg_turnover_yi")
    tv_diff = turnover_summary.get("diff_pct")
    tv_txt = f"两市日均成交 {avg_tv} 亿元" + (f"（较前期 {'放量' if tv_diff >= 0 else '缩量'} {tv_diff:+.1f}%）" if tv_diff is not None else "") if avg_tv else ""

    style_diff = safe_round((cy.get("period_pct") or 0) - (hs300.get("period_pct") or 0), 2)
    if derived is not None and cy.get("period_pct") is not None and hs300.get("period_pct") is not None:
        derived["cy_minus_hs300_pct"] = style_diff
    style_note = "成长中小盘更活跃" if (style_diff or 0) > 0.5 else ("大盘权重更抗跌" if (style_diff or 0) < -0.5 else "大小盘走得比较均衡")

    extra_recap = ""
    if granularity == "weekly" and weekly_rhythm:
        best_d = max(weekly_rhythm, key=lambda x: x.get("sh_pct") if x.get("sh_pct") is not None else -99)
        worst_d = min(weekly_rhythm, key=lambda x: x.get("sh_pct") if x.get("sh_pct") is not None else 99)
        extra_recap = f"周内节奏上，{best_d['weekday']}最强（上证 {best_d.get('sh_pct', 0):+.2f}%），{worst_d['weekday']}最弱（{worst_d.get('sh_pct', 0):+.2f}%）。"
    elif granularity == "annual" and annual_quarters:
        q_str = "、".join(f"{q['quarter']}({q['hs300_pct']:+.1f}%)" for q in annual_quarters if q.get("hs300_pct") is not None)
        if q_str:
            extra_recap = f"按季度看，沪深300 全年节奏为 {q_str}。"

    sz_comp_txt = f"、深证综指 {sz_comp.get('period_pct', 0):+.2f}%" if sz_comp else ""
    review_obj = {
        "headline": f"{rev_lbl}{style_note}：上证 {sh.get('period_pct', 0):+.2f}% / 深证综指 {sz_comp.get('period_pct', 0):+.2f}% / 创业板 {cy.get('period_pct', 0):+.2f}%",
        "recap": (
            f"{rev_lbl}，上证综指 {sh.get('period_pct', 0):+.2f}%{sz_comp_txt}、沪深300 {hs300.get('period_pct', 0):+.2f}%、"
            f"创业板指 {cy.get('period_pct', 0):+.2f}%、科创50 {kc50.get('period_pct', 0):+.2f}%。{extra_recap}"
            f"{tv_txt + '；' if tv_txt else ''}{etf_note}{attr_txt}{ca_txt}"
            f"板块上，领涨的是 {top_str}，跌得最多的是 {bot_str}。"
        ),
        "anomalies": [
            f"热门板块变挤：{crowd_str} 成交占比排在最前，短线跟风盘偏多，追高容易挨套。",
            f"大小盘分化：创业板相对沪深300 偏离 {style_diff:+.2f}%，两市融资余额 {liq.get('margin_balance_yi') or '--'} 亿元，说明场内资金整体偏好「{style_note}」。",
        ],
        "prior_verification": prior_verif,
    }

    # 二、为什么这么走（宏观大白话翻译：把专业指标翻译成钱和生意的逻辑）
    cn10y = erp.get("cn10y_yield")
    us10y = erp.get("us10y_yield")
    pmi_v = cyc.get("mfg_pmi")
    exp_yoy = cyc.get("exports_yoy")
    erp_pct5 = erp.get("erp_percentile_5y")
    rate_plain = (
        f"国内10年期国债利率降到 {cn10y}% 低位，存银行和买国债的利息变薄，大资金天然更愿意买稳定分红的高股息资产。"
        if cn10y is not None
        else "国内利率维持低位，资金对高分红稳健资产的偏好依然扎实。"
    )
    econ_plain = (
        f"实体经济方面，制造业景气度（PMI）在 {pmi_v}{'，处于扩张区间，工厂订单有支撑' if float(pmi_v) >= 50 else '，仍在荣枯线附近磨底，内需修复偏慢'}；"
        if pmi_v is not None
        else ""
    )
    export_plain = (
        f"出口同比 {exp_yoy:+.1f}%，海外订单韧性是盈利亮点。"
        if exp_yoy is not None
        else ""
    )
    overseas_plain = (
        f"海外方面，美债利率在 {us10y}%、汇率 {erp.get('usd_cny') or '--'}，外资节奏会随着海外利率起伏而摇摆。"
        if us10y is not None
        else ""
    )
    val_plain = (
        f"从整体性价比看，大盘当前处于近5年 {erp_pct5}% 的偏便宜位置，向下深跌空间有限。"
        if erp_pct5 is not None
        else ""
    )
    macro_obj = {
        "headline": f"资金为什么这么选？核心是「{macro.get('regime_label') or '低利率+结构分化'}」",
        "analysis": f"{rate_plain}{econ_plain}{export_plain}{overseas_plain}{val_plain}",
        "transmission_points": [
            f"{t['bucket']}（{t['stance']}）：{t['macro_driver']}" for t in trans[:4]
        ],
    }

    # 三、接下来看什么（过滤海外常规问卷，聚焦 A 股真实定价催化）
    cal_head = _pick_core_catalysts(upcoming_cal)
    ipo_line = f" 另外，{fc_lbl}打新日历有 {ipo_digest['summary']}，留意资金分流。" if (granularity == "weekly" and ipo_digest and ipo_digest.get("available")) else ""
    max_dd = min([x.get("max_drawdown_pct", 0.0) for x in indices] or [0.0])

    regime_st = _classify_market_regime_state(turnover_summary, weekly_rhythm, top_inds)
    st_code = regime_st["state"]
    theme_lbl = regime_st["theme_label"]

    sim_note = ""
    try:
        from .sim_portfolio_service import get_portfolio_dashboard
        sim_dash = get_portfolio_dashboard()
        acc = sim_dash.get("account") or {}
        if (sim_dash.get("positions") or []) or (sim_dash.get("trades") or []):
            if derived is not None:
                derived["portfolio"] = {"cum_pct": acc["cum_pct"], "position_pct": acc["position_pct"]}
            sim_note = f" 模拟盘同步验证：当前总资产收益率 {acc['cum_pct']:+.2f}%（仓位 {acc['position_pct']:.0f}%）。"
    except NumericGroundingError:
        raise
    except Exception:
        pass

    if st_code == "active_bull":
        outlook_pattern = f"放量活跃下的主线轮动（核心看 {theme_lbl}），不追高位放量拥挤题材"
    elif st_code == "overheated_divergence":
        outlook_pattern = f"情绪偏热后的分歧消化，等获利盘回吐再找 {theme_lbl} 低吸窗口"
    elif st_code == "cold_defensive":
        outlook_pattern = "缩量磨底下的高股息防守与局部题材快进快出"
    else:
        outlook_pattern = f"高分红稳健资产托底 + {theme_lbl} 等有业绩支撑的板块轮动"

    outlook_obj = {
        "headline": f"{fc_lbl}盯紧两件事：成交额能不能稳住 + {cal_head}",
        "base_case": (
            f"当前市场处于「{regime_st['state_label']}」（日均成交 {avg_tv or '--'} 亿）。"
            f"{fc_lbl}大概率走「{outlook_pattern}」，重点看 {cal_head} 落地后的资金承接。{ipo_line}"
        ),
        "upside_catalyst": "如果成交额继续放大且经济/消费数据传出正反馈，权重与顺周期主线会继续把赚钱效应往外扩散。",
        "pressure_scenario": f"防守底线看（参考前期宽基最大回撤 {max_dd:.2f}%）：一旦成交额明显缩水两成以上，前期涨太猛的纯题材股最容易回调。",
    }

    # 四、后续操作思路（由市场状态机动态驱动，不再写死“拿稳红利底仓”）
    if st_code == "active_bull":
        stance = f"{fc_lbl}顺着量能主线做轮动低吸（聚焦{theme_lbl}），不追高位拥挤题材，红利底仓拿着不动即可"
        playbook = (
            f"{fc_lbl}操作思路很明确：两市成交保持在 {avg_tv or '--'} 亿的活跃水平，市场不缺资金、只怕追高踩错节奏。"
            f"仓位重心顺着「{theme_lbl}」等真实领涨主线做回调低吸，不去追上周已经放量拥挤的 {crowd_str}；"
            f"至于高股息红利资产，在放量活跃期弹性不如主线，手里有底仓拿着收息即可，不必逆势追高切换。"
            f"仓位偏重的趁冲高把过热板块兑现一部分；仓位轻的等周中分歧回调再分批接回。{sim_note}"
        )
        focus_dirs = [
            {
                "direction": theme_lbl,
                "why": f"本周领涨持续性最强（{top_str}），有真实资金与景气催化支撑。",
                "anchor": f"盯紧 {regime_st['top_names']} 是否缩量回踩支撑位，切忌放量滞涨时追高",
            },
            {
                "direction": "高股息红利（仅作已有底仓压舱）",
                "why": f"国债利率在 {cn10y if cn10y is not None else '--'}% 低位仍有收息底线，但放量市里弹性偏弱。",
                "anchor": "保留底仓对冲波动即可，腾出机动仓位跟着主线轮动",
            },
        ]
    elif st_code == "overheated_divergence":
        stance = f"{fc_lbl}先兑现高位过热题材，耐心等分歧回踩后再接回「{theme_lbl}」"
        playbook = (
            f"{fc_lbl}操作思路很明确：近期情绪一度冲到偏热区间，周初最容易出现冲高分歧。"
            f"手里有 {crowd_str} 等短线连涨仓位的，趁盘中脉冲先兑现一部分落袋；"
            f"机动资金耐心等周中分歧回调、成交缩下来后，再低吸「{theme_lbl}」前排。{sim_note}"
        )
        focus_dirs = [
            {
                "direction": f"{theme_lbl}（等分歧低吸）",
                "why": "主线资金未散，但需要消化短线获利盘后再走二波。",
                "anchor": "盯紧回调缩量时板块龙头能否抗跌承接",
            },
            {
                "direction": "现金与高股息底仓防守",
                "why": "情绪退潮期先保住前期利润，等新一批低位方向走出来。",
                "anchor": "盯紧情绪温度是否回落到 50℃ 附近再分批接回",
            },
        ]
    elif st_code == "cold_defensive":
        stance = f"{fc_lbl}控制仓位，拿稳高股息红利底仓（水电/银行/运营商），少追题材等放量信号"
        playbook = (
            f"{fc_lbl}操作思路很明确：当前成交量偏冷、市场情绪还在磨底，乱追题材很容易反复挨打。"
            f"仓位上先把防御做好，拿稳高股息红利底仓靠分红和抗跌度过震荡期；"
            f"只有看到两市成交额重新放量、且有板块连续走强时，再把机动仓位切回进攻方向。{sim_note}"
        )
        focus_dirs = [
            {
                "direction": "高股息红利资产（水电/银行/运营商）",
                "why": f"国债利率维持 {cn10y if cn10y is not None else '--'}% 低位，缩量防守期高分红资产最抗跌。",
                "anchor": "盯紧利率走势和公司分红兑现是否稳定",
            },
            {
                "direction": f"{theme_lbl}（仅轻仓试错）",
                "why": "逆势走强的方向代表资金抱团试探，但缩量市切忌重仓。",
                "anchor": "盯紧成交额能否持续放大，放量才跟进、无量快进快出",
            },
        ]
    else:
        stance = f"{fc_lbl}底仓稳住、机动资金围绕「{theme_lbl}」高抛低吸，不追拥挤题材"
        playbook = (
            f"{fc_lbl}操作思路很明确：当前处于温和震荡轮动市，指数大涨大跌都难，核心赚波段轮动的钱。"
            f"底仓保留一部分高股息稳健资产压舱，机动资金围绕「{theme_lbl}」回调低吸、冲高分批兑现，"
            f"不去追已经放量拥挤的 {crowd_str}。{sim_note}"
        )
        focus_dirs = [
            {
                "direction": theme_lbl,
                "why": f"资金顺风且走势占优（{top_str}），适合回踩低吸做轮动。",
                "anchor": f"盯紧 {cal_head} 落地后的资金反馈",
            },
            {
                "direction": "高股息红利资产（水电/银行/运营商）",
                "why": f"国内国债利率维持 {cn10y if cn10y is not None else '--'}% 低位，组合底仓有收息保护。",
                "anchor": "盯紧利率走势和分红稳定性",
            },
        ]

    advice_obj = {
        "stance_headline": stance,
        "primary_playbook": playbook,
        "focus_directions": focus_dirs,
        "trap_to_avoid": f"这阶段最容易亏钱的坑，是在 {crowd_str} 成交占比冲到高位后盲目追高，以及碰那些没有真实利润、光靠讲故事拉涨的题材股。",
        "wrong_if": "这套思路的前提是市场成交额维持活跃、主线承接不破；一旦后续成交额跌破近期均量两成以上且主线集体补跌，就果断收缩仓位、切回纯防守。",
    }

    exec_summary = (
        f"{rev_lbl}上证 {sh.get('period_pct', 0):+.2f}%{sz_comp_txt}、沪深300 {hs300.get('period_pct', 0):+.2f}%。"
        f"{stance}。"
    )

    return {
        "executive_summary": exec_summary,
        "review": review_obj,
        "macro_transmission": macro_obj,
        "outlook": outlook_obj,
        "advice": advice_obj,
    }


def _assemble_wechat_copy(
    granularity: str,
    bounds: dict[str, Any],
    narrative: dict[str, Any],
    cfg: dict[str, Any],
) -> str:
    meta = GRANULARITY_META.get(granularity) or GRANULARITY_META["weekly"]
    rev = narrative.get("review") or {}
    mac = narrative.get("macro_transmission") or {}
    out = narrative.get("outlook") or {}
    adv = narrative.get("advice") or {}

    fc_short = bounds.get("forecast_short") or "后续"
    card_t = str(cfg.get("card_title") or "").strip()
    meta_l = str(meta.get("label") or "").strip()
    full_title = meta_l if (not card_t or (card_t.endswith("战略研报") and meta_l.endswith("战略研报")) or card_t in meta_l) else f"{card_t} · {meta_l}"
    lines = [
        f"【{full_title}】",
        f"📅 复盘：{bounds['review_label']}  →  展望：{bounds['forecast_label']}",
        f"📌 一句话结论：{narrative.get('executive_summary') or ''}",
        "━━━━━━━━━━━━━━",
        f"一、谁涨了、谁跌了｜{rev.get('headline') or ''}",
        str(rev.get("recap") or ""),
    ]
    pv = rev.get("prior_verification") or {}
    if pv.get("has_prior"):
        lines.append(f"  ▸ 上期验证（{pv.get('prior_date')}）：之前判断「{pv.get('prior_thesis')}」｜{pv.get('actual_outcome')}")
    for an in (rev.get("anomalies") or [])[:2]:
        lines.append(f"  ▸ {an}")

    lines.extend([
        "",
        f"二、为什么这么走｜{mac.get('headline') or ''}",
        str(mac.get("analysis") or ""),
    ])
    for tp in (mac.get("transmission_points") or [])[:4]:
        lines.append(f"  ▸ {tp}")

    lines.extend([
        "",
        f"三、接下来看什么｜{out.get('headline') or ''}",
        f"  ▸ 核心判断：{out.get('base_case') or ''}",
        f"  ▸ 走强信号：{out.get('upside_catalyst') or ''}",
        f"  ▸ 防守底线：{out.get('pressure_scenario') or ''}",
        "",
        f"四、{fc_short}操作思路｜{adv.get('stance_headline') or ''}",
    ])
    if adv.get("primary_playbook"):
        lines.append(str(adv["primary_playbook"]))
    for fd in (adv.get("focus_directions") or [])[:3]:
        lines.append(f"  ● 关注【{fd.get('direction')}】：{fd.get('why')}（盯紧：{fd.get('anchor')}）")
    if adv.get("trap_to_avoid"):
        lines.append(f"  ⚠️ 需要避开的坑：{adv['trap_to_avoid']}")
    if adv.get("wrong_if"):
        lines.append(f"  🛡️ 修正线：{adv['wrong_if']}")

    lines.extend(["", cfg["compliance_footer"]])
    return "\n".join(lines).strip()


def _list_periodic_history(granularity: str, limit: int = 12) -> list[dict[str, Any]]:
    with SessionLocal() as s:
        rows = s.execute(
            select(Report)
            .where(Report.kind == "periodic_report", Report.ref == granularity)
            .order_by(desc(Report.date))
            .limit(limit)
        ).scalars().all()
    return [
        {
            "date": r.date,
            "has_ai": bool(r.ai_text),
            "model": r.ai_model or "",
            "updated_at": r.updated_at.strftime("%Y-%m-%d %H:%M") if r.updated_at else "",
        }
        for r in rows
    ]


def get_periodic_report_workspace(
    granularity: str = "weekly",
    end_date: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """构建周报 / 月报 / 年报完整工作台数据包（自然周期双锚 + 跨资产 + 跨模块联动）。"""
    t0 = time.perf_counter()
    g_key = granularity if granularity in GRANULARITY_META else "weekly"
    meta = GRANULARITY_META[g_key]
    bounds = resolve_natural_period_bounds(g_key, end_date=end_date)
    start_d = bounds["review_start"]
    end_d = bounds["review_end"]
    key_date = bounds["review_key_date"]
    expected_days = int(bounds["expected_days"])

    backfill_daily_facts_from_reports()
    macro_sync_info = sync_macro_and_erp_ledger(force=force)

    idx_pack = get_index_period_performance(start_d, end_d)
    cross_assets = get_global_cross_asset_performance(start_d, end_d)
    ind_pack = get_industry_period_ranking(start_d, end_d, expected_days=expected_days)
    macro_snap = compute_macro_regime_snapshot()

    hs300 = next((x for x in idx_pack["indices"] if x.get("symbol") == "sh000300"), {})
    attribution = compute_hs300_return_attribution(start_d, end_d, hs300.get("period_pct"))

    daily_facts = market_store.get_market_daily_facts(start_d, end_d)
    style_diagnostics = compute_style_diagnostics(idx_pack["indices"], ind_pack, daily_facts)
    valid_tvs = [float(x["total_turnover_yi"]) for x in daily_facts if x.get("total_turnover_yi")]
    avg_tv = safe_round(sum(valid_tvs) / len(valid_tvs), 1) if valid_tvs else None
    temps = [int(x["sentiment_temp"]) for x in daily_facts if x.get("sentiment_temp") is not None]
    avg_temp = safe_round(sum(temps) / len(temps), 1) if temps else None

    prev_end = (datetime.strptime(start_d, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
    span_days = max(7, (datetime.strptime(end_d, "%Y-%m-%d") - datetime.strptime(start_d, "%Y-%m-%d")).days)
    prev_start = (datetime.strptime(prev_end, "%Y-%m-%d") - timedelta(days=span_days)).strftime("%Y-%m-%d")
    prev_facts = market_store.get_market_daily_facts(prev_start, prev_end)
    prev_tvs = [float(x["total_turnover_yi"]) for x in prev_facts if x.get("total_turnover_yi")]
    prev_avg_tv = safe_round(sum(prev_tvs) / len(prev_tvs), 1) if prev_tvs else None
    tv_diff_pct = (
        safe_round((avg_tv - prev_avg_tv) / prev_avg_tv * 100.0, 1)
        if (avg_tv and prev_avg_tv and prev_avg_tv > 0)
        else None
    )
    turnover_summary = {
        "avg_turnover_yi": avg_tv,
        "prev_avg_turnover_yi": prev_avg_tv,
        "diff_pct": tv_diff_pct,
        "avg_sentiment_temp": avg_temp,
        "daily_sample_count": len(daily_facts),
    }

    etf_note = ""
    try:
        etf_win = "3m" if g_key == "weekly" else ("6m" if g_key == "monthly" else "1y")
        etf_ov = get_etf_flow_overview(window=etf_win, force=False)
        ser = etf_ov.get("series") or []
        if len(ser) >= 2:
            step = 6 if g_key == "weekly" else (22 if g_key == "monthly" else min(len(ser), 220))
            s_end = ser[-1]
            s_start = ser[-min(step, len(ser))]
            diff_sh = round(float(s_end["shares_yi"]) - float(s_start["shares_yi"]), 2)
            act = "净申购" if diff_sh >= 0 else "净赎回"
            etf_note = f"上交所核心宽基 ETF 同期累计{act} {diff_sh:+.2f} 亿份。"
    except Exception:
        pass

    # 精确对齐展望期的四维合一作战日历（宏观 + A股制度窗口 + 打新抽血）
    cal_days = int(meta["calendar_days"])
    fc_s, fc_e = bounds["forecast_start"], bounds["forecast_end"]
    try:
        from .unified_calendar_service import get_unified_combat_calendar
        combat_cal = get_unified_combat_calendar(days_ahead=cal_days, start_date=fc_s, end_date=fc_e, force=force)
        upcoming_cal = combat_cal.get("events") or []
    except Exception:
        raw_cal = cache.cached(
            f"periodic:cal:v2:{g_key}:{datetime.now().strftime('%Y-%m-%d')}",
            ttl=3600,
            fn=lambda: _fetch_upcoming_macro_calendar(days_ahead=cal_days),
        ) or []
        in_fc_cal = [e for e in raw_cal if fc_s <= str(e.get("date") or "")[:10] <= fc_e]
        upcoming_cal = in_fc_cal if in_fc_cal else raw_cal[:12]

    # 周期专属增强数据
    weekly_rhythm = get_weekly_daily_rhythm(start_d, end_d) if g_key == "weekly" else []
    ipo_digest = _fetch_next_week_ipo_digest(fc_s, fc_e) if g_key == "weekly" else {"available": False}
    annual_quarters = get_annual_quarterly_breakdown(start_d, end_d) if g_key == "annual" else []
    annual_matrix = compute_hs300_next_year_matrix(macro_snap) if g_key == "annual" else {"available": False}
    annual_roadmap = build_annual_next_year_roadmap(bounds.get("forecast_year") or (datetime.now().year + 1)) if g_key == "annual" else []
    active_theses = list_theses(with_quotes=False)
    theses_brief = [
        {
            "code": str(t.get("code") or ""),
            "name": str(t.get("name") or "")[:24],
            "stance": str(t.get("stance") or "观察"),
            "core_thesis": str(t.get("core_thesis") or "")[:90],
            "verify_signposts": str(t.get("verify_signposts") or "")[:70],
            "falsify_triggers": str(t.get("falsify_triggers") or "")[:70],
            "trigger_status": str(t.get("trigger_status") or "normal"),
        }
        for t in (active_theses or [])[:8]
    ]

    prior_verif = _load_prior_period_verification(g_key, key_date, idx_pack["indices"])
    track_record = _build_track_record(g_key, key_date, limit=6)
    cfg = get_periodic_config()

    saved_payload: dict[str, Any] | None = None
    saved_model = ""
    saved_updated_at = ""
    with SessionLocal() as s:
        rec = s.execute(
            select(Report).where(
                Report.kind == "periodic_report",
                Report.ref == g_key,
                Report.date == key_date,
            )
        ).scalar_one_or_none()
        if rec and isinstance(rec.data, dict) and rec.data.get("review") and rec.data.get("advice"):
            # 仅复用 V3 新版（含 primary_playbook）或手工保存版，避免旧版“若…则…”覆盖新版
            adv_saved = rec.data.get("advice") or {}
            if adv_saved.get("primary_playbook") or rec.data.get("source_mode") == "custom":
                saved_payload = rec.data
                saved_model = rec.ai_model or ""
                saved_updated_at = rec.updated_at.strftime("%Y-%m-%d %H:%M:%S") if rec.updated_at else ""

    derived = {}
    if saved_payload and not force:
        derived = saved_payload.get("derived_facts") or {}
        narrative = {
            "executive_summary": str(saved_payload.get("executive_summary") or ""),
            "review": saved_payload.get("review") or {},
            "macro_transmission": saved_payload.get("macro_transmission") or {},
            "outlook": saved_payload.get("outlook") or {},
            "advice": saved_payload.get("advice") or {},
        }
        source_mode = str(saved_payload.get("source_mode") or "ai")
        wechat_copy = str(saved_payload.get("wechat_copy") or "") or _assemble_wechat_copy(
            g_key, bounds, narrative, cfg
        )
        compliance = saved_payload.get("compliance") or {"passed": True, "hits": []}
        style_audit = audit_anti_ai_slop(wechat_copy)
    else:
        narrative = _build_rule_narrative(
            g_key, bounds, idx_pack["indices"], cross_assets, attribution, ind_pack,
            macro_snap, turnover_summary, etf_note, upcoming_cal, prior_verif,
            weekly_rhythm=weekly_rhythm, ipo_digest=ipo_digest, annual_quarters=annual_quarters, derived=derived,
        )
        source_mode = "rule_baseline"
        wechat_copy = _assemble_wechat_copy(g_key, bounds, narrative, cfg)
        compliance = check_advisor_compliance(wechat_copy)
        style_audit = audit_anti_ai_slop(wechat_copy)

    grounding = require_numeric_grounding(
        {**narrative, "wechat_copy": wechat_copy},
        {"indices": idx_pack["indices"], "cross_assets": cross_assets, "attribution": attribution,
         "industries": ind_pack, "macro": macro_snap, "turnover": turnover_summary, "etf": etf_note,
         "calendar": upcoming_cal, "prior": prior_verif, "weekly": weekly_rhythm, "ipo": ipo_digest,
         "annual_matrix": annual_matrix, "annual_roadmap": annual_roadmap,
         "quarters": annual_quarters, "derived": derived, "style": style_diagnostics, "theses": theses_brief},
    )
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    return clean_json({
        "ok": True,
        "granularity": g_key,
        "meta": meta,
        "period_start": start_d,
        "period_end": end_d,
        "period_key_date": key_date,
        "bounds": bounds,
        "elapsed_ms": elapsed_ms,
        "ai_available": llm.available(),
        "macro_sync": macro_sync_info,
        "indices": idx_pack["indices"],
        "cross_assets": cross_assets,
        "index_chart": idx_pack["chart"],
        "attribution": attribution,
        "style_diagnostics": style_diagnostics,
        "turnover": turnover_summary,
        "etf_note": etf_note,
        "industries": ind_pack,
        "macro": macro_snap,
        "upcoming_calendar": upcoming_cal[:18],
        "weekly_rhythm": weekly_rhythm,
        "ipo_digest": ipo_digest,
        "annual_quarters": annual_quarters,
        "annual_matrix": annual_matrix,
        "annual_roadmap": annual_roadmap,
        "theses_brief": theses_brief,
        "theses_count": len(active_theses or []),
        "track_record": track_record,
        "derived_facts": derived,
        "report": {
            **narrative,
            "wechat_copy": wechat_copy,
            "source_mode": source_mode,
            "model": saved_model,
            "updated_at": saved_updated_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "compliance": compliance,
            "grounding": grounding,
            "style_audit": style_audit,
        },
        "config": cfg,
        "history": _list_periodic_history(g_key),
    })


def _collect_period_key_news(lookback_days: int = 7, limit: int = 35) -> list[str]:
    since_ts = (datetime.now() - timedelta(days=lookback_days)).strftime("%Y-%m-%d 00:00:00")
    try:
        with SessionLocal() as s:
            rows = s.execute(
                select(NewsItem)
                .where(NewsItem.pub_time >= since_ts, NewsItem.level.in_(["P1", "P2"]))
                .order_by(desc(NewsItem.pub_time), desc(NewsItem.id))
                .limit(600)
            ).scalars().all()
    except Exception:
        return []

    by_day: dict[str, list[Any]] = {}
    seen: set[str] = set()
    for r in rows:
        t = str(r.title or "").strip()
        if len(t) < 8:
            continue
        fp = t[:16]
        if fp in seen:
            continue
        seen.add(fp)
        day = str(r.pub_time or "")[:10]
        by_day.setdefault(day, []).append(r)

    days = sorted(by_day.keys(), reverse=True)
    quota = max(2, limit // max(1, len(days)))
    picked: list[str] = []
    for d in days:
        bucket = sorted(by_day[d], key=lambda x: 0 if x.level == "P1" else 1)
        for item in bucket[:quota]:
            picked.append(f"- [{str(item.pub_time or '')[5:16]}][{item.level}] {str(item.title or '')[:86]}")
    return picked[:limit]


def _build_granularity_prompt(granularity: str, bounds: dict[str, Any], meta: dict[str, Any], style_hint: str) -> str:
    """三套通俗直白的对客投研提示词：四问结构（谁涨跌→为什么→看什么→怎么操作）+ 宏观深入浅出 + 去主笔自嗨。"""
    rev_lbl = bounds["review_label"]
    fc_lbl = bounds["forecast_label"]
    fc_short = bounds.get("forecast_short") or "后续"

    if granularity == "weekly":
        focus_guide = (
            f"【周报专属（复盘 {rev_lbl} → 应对 {fc_lbl}）】：\n"
            "- 口吻：像靠谱的投顾朋友跟客户面对面聊行情，直白了当、说人话、不端架子。\n"
            "- 谁涨了谁跌了（review）：必须包含上证综指、深证综指、创业板指等核心指数涨跌，结合周一~五节奏（weekly_rhythm）和全球资产（cross_assets），说清哪天涨、哪天跌、哪几个板块最猛。\n"
            "- 接下来看什么（outlook）：紧扣下周重要财经日历与打新节奏（ipo_digest），点出最值得盯紧的 1~2 个时间点或市场信号。\n"
            f"- {fc_short}操作思路（advice.primary_playbook）：直接说「下周操作思路很明确：……」或「我们的操作思路很明确：……」，讲清下周做什么、别追什么、等什么机会，顺带一句提醒重仓/轻仓怎么微调，绝不要刻意强调「我自己」或「主笔」！"
        )
    elif granularity == "monthly":
        focus_guide = (
            f"【月报专属（复盘 {rev_lbl} → 应对 {fc_lbl}）】：\n"
            "- 口吻：像资深投顾团队给客户做月度复盘，把复杂宏观讲成大白话，逻辑清晰。\n"
            "- 谁涨了谁跌了（review）：必须包含上证综指、深证综指等核心宽基，用大白话说清上月赚的是“业绩钱”还是“估值情绪钱”，哪些板块最强、哪些最弱。\n"
            "- 为什么这么走（macro_transmission · 本篇重点）：把输入数据里的利率、PMI、出口、信用、估值性价比翻译成普通人一听就懂的“钱和生意”逻辑（严禁直接堆砌 ERP分位/bp/二阶导/3月斜率pct 这类黑话而不解释！）。\n"
            f"- {fc_short}操作思路（advice.primary_playbook）：直接用「{fc_short}操作思路很明确」或「我们的操作思路」，讲清本月该偏哪类方向、减哪类过热方向、节奏怎么控。"
        )
    else:
        focus_guide = (
            f"【年报专属（复盘 {rev_lbl} → 布局 {fc_lbl}）】：\n"
            "- 口吻：大气、直白、有干货，让非专业客户 3 分钟看懂全年脉络与明年打法。\n"
            "- 谁涨了谁跌了（review）：结合去年四季节奏（annual_quarters）、核心宽基（含上证综指与深证综指）及全球资产，说清去年到底是谁赚钱、赚的什么钱。\n"
            "- 接下来看什么（outlook）：结合下年赔率测算（annual_matrix）和四季路线图（annual_roadmap），用大白话讲清明年机会在哪、风险在哪。\n"
            f"- {fc_short}操作思路（advice.primary_playbook）：用「我们的年度操作思路很清晰」，讲清明年底仓和进攻端怎么配、按季度怎么高抛低吸。"
        )

    return (
        f"你是一位极其擅长把专业宏观和市场逻辑讲得通俗易懂的投研顾问，正在为普通客户撰写《{meta['label']}》（复盘 {rev_lbl} → 展望 {fc_lbl}）。\n"
        "核心原则：客户不是专业研究员，他们只想直白了当地看懂 4 件事——【一、谁涨了谁跌了 → 二、为什么这么走 → 三、接下来看什么 → 四、后续怎么操作】。\n\n"
        f"{focus_guide}\n\n"
        "【表达与去黑话铁律（最高优先级）】：\n"
        "0. 严禁刻意强调「我自己」「我自己的思路」「主笔」，统一使用「下周操作思路很明确」「我们的操作思路」等自然团队口吻。\n"
        "1. 宏观必须深入浅出、说人话！禁止生硬堆砌「ERP分位」「10Y-2Y期限利差bp」「M1-M2剪刀差3月斜率pct」「二阶导」「净现比」等术语。要用通俗语言翻译背后的含义（例如：国债利率降到低位→存钱利息变低，大资金更愿意买高分红资产；制造业PMI回暖→工厂订单变好）。\n"
        "2. 严禁在正文里反复写「2026年第XX周（12-07~12-11）」这类档案戳，直接用「上周/本周/下周」「上月/下月」「去年/明年」。\n"
        "3. 绝对禁止骑墙式「若……则……」句式！也禁止 AI 套话：『整体来看』『值得注意的是』『谨慎乐观』『逢低布局优质标的』『把握结构性机会』『多看少动』『手里有货的…/手里有钱的…』机械双栏。\n"
        "4. 绝对忠实于输入数据：所有数字必须来自输入 JSON，严禁编造；提及核心指数时务必带上「深证综指」。\n"
        "5. 合规红线：严禁荐股、严禁承诺收益、严禁出现『必涨、抄底、满仓、目标价』。\n"
        "6. 严格输出 JSON：\n"
        "{\n"
        '  "executive_summary": "60~100字一句话总结论（直白交代谁涨跌、核心原因与下期唯一操作基调）",\n'
        '  "review": {\n'
        '    "headline": "26字内直白标题（谁涨了谁跌了）",\n'
        '    "recap": "120~200字大白话复盘（含上证/深证综指/创业板涨跌、成交额放缩量、领涨领跌板块，少黑话）",\n'
        '    "anomalies": ["最值得注意的盘面异常1（大白话）", "异常2"]\n'
        "  },\n"
        '  "macro_transmission": {\n'
        '    "headline": "26字内直白标题（为什么这么走）",\n'
        '    "analysis": "120~200字通俗宏观拆解（把利率、经济、出口、估值翻译成普通人一听就懂的钱和生意逻辑）",\n'
        '    "transmission_points": ["通俗结论1（为什么资金选这个方向）", "结论2", "结论3"]\n'
        "  },\n"
        '  "outlook": {\n'
        '    "headline": "26字内直白标题（接下来看什么）",\n'
        '    "base_case": "90~150字核心判断（直白不骑墙、禁若…则…）",\n'
        '    "upside_catalyst": "50~90字什么信号出现会走强",\n'
        '    "pressure_scenario": "60~100字防守底线与风险提醒"\n'
        "  },\n"
        '  "advice": {\n'
        '    "stance_headline": "28字内一句话操作基调（干脆明确）",\n'
        '    "primary_playbook": "120~190字操作思路（用「下周操作思路很明确」或「我们的操作思路」，直白讲清怎么干、别追啥、节奏怎么控，禁「我自己」、禁「若…则…」）",\n'
        '    "focus_directions": [\n'
        '      {"direction": "具体关注方向", "why": "大白话逻辑(40字内)", "anchor": "盯紧什么通俗信号"}\n'
        "    ],\n"
        '    "trap_to_avoid": "55字内最容易亏钱的坑（直白点名别追什么）",\n'
        '    "wrong_if": "55字内修正线（什么明确信号出现就说明看错了、立刻收缩防守）"\n'
        "  }\n"
        "}"
        + style_hint
    )


def generate_periodic_ai_report(
    granularity: str = "weekly",
    end_date: str | None = None,
    custom_focus: str = "",
) -> dict[str, Any]:
    """基于自然周期双锚与跨模块数据，生成去 AI 腔深度四幕战略研报并持久化。"""
    if not llm.available():
        raise llm.LLMError("尚未配置 AI 模型 Key，请先在系统设置中完成配置")

    ws = get_periodic_report_workspace(granularity=granularity, end_date=end_date, force=False)
    g_key = ws["granularity"]
    meta = ws["meta"]
    bounds = ws["bounds"]
    key_date = ws["period_key_date"]
    cfg = ws["config"]

    key_news = _collect_period_key_news(lookback_days=int(meta["news_lookback_days"]), limit=32)
    style_hint = build_few_shot_style_prompt(f"{meta['short_label']}展望", max_examples=1)
    prior_verif = _load_prior_period_verification(g_key, key_date, ws["indices"])

    fact_packet: dict[str, Any] = {
        "granularity": meta["label"],
        "review_window": bounds["review_label"],
        "forecast_window": bounds["forecast_label"],
        "prior_verification": prior_verif,
        "indices": ws["indices"],
        "cross_assets": ws["cross_assets"],
        "hs300_attribution": ws["attribution"],
        "style_diagnostics": ws.get("style_diagnostics"),
        "turnover": ws["turnover"],
        "etf_note": ws["etf_note"],
        "industry_source": ws["industries"].get("source_note"),
        "industry_top": ws["industries"].get("top", [])[:6],
        "industry_bottom": ws["industries"].get("bottom", [])[:6],
        "industry_crowding_top": ws["industries"].get("crowding_top", [])[:5],
        "macro": ws["macro"],
        "upcoming_calendar": ws["upcoming_calendar"][:10],
    }
    if ws.get("theses_brief"):
        fact_packet["theses_brief"] = ws["theses_brief"]
    if g_key == "weekly":
        fact_packet["weekly_rhythm"] = ws["weekly_rhythm"]
        fact_packet["ipo_digest"] = ws["ipo_digest"]
    elif g_key == "annual":
        fact_packet["annual_quarters"] = ws["annual_quarters"]
        fact_packet["annual_matrix"] = ws["annual_matrix"]
        fact_packet["annual_roadmap"] = ws["annual_roadmap"]

    sys_prompt = _build_granularity_prompt(g_key, bounds, meta, style_hint)
    user_sections = [
        "【DuckDB 自然周期事实与跨资产数据包】：\n" + json.dumps(fact_packet, ensure_ascii=False),
    ]
    if custom_focus.strip():
        user_sections.append(f"【投顾/客户重点追问视角】：\n{custom_focus.strip()}")
    if key_news:
        user_sections.append("【周期内重磅宏观与产业快讯】：\n" + "\n".join(key_news))
    user_sections.append("请严格按要求输出 JSON（牢记绝对禁止「若…则…」与 AI 套话）：")

    parsed_raw, model_tag = llm.chat_json(
        messages=[
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": "\n\n".join(user_sections)},
        ],
        scene=f"periodic_{g_key}_report",
        temperature=0.3,
        max_tokens=2600,
    )
    parsed = parsed_raw if isinstance(parsed_raw, dict) else {}
    model_tag = str(model_tag or "")

    rev_raw = parsed.get("review") if isinstance(parsed.get("review"), dict) else {}
    mac_raw = parsed.get("macro_transmission") if isinstance(parsed.get("macro_transmission"), dict) else {}
    out_raw = parsed.get("outlook") if isinstance(parsed.get("outlook"), dict) else {}
    adv_raw = parsed.get("advice") if isinstance(parsed.get("advice"), dict) else {}

    narrative = {
        "executive_summary": str(parsed.get("executive_summary") or "").strip(),
        "review": {
            "headline": str(rev_raw.get("headline") or "").strip(),
            "recap": str(rev_raw.get("recap") or "").strip(),
            "anomalies": [str(x).strip() for x in (rev_raw.get("anomalies") or []) if str(x).strip()][:3],
            "prior_verification": prior_verif,
        },
        "macro_transmission": {
            "headline": str(mac_raw.get("headline") or "").strip(),
            "analysis": str(mac_raw.get("analysis") or "").strip(),
            "transmission_points": [str(x).strip() for x in (mac_raw.get("transmission_points") or []) if str(x).strip()][:4],
        },
        "outlook": {
            "headline": str(out_raw.get("headline") or "").strip(),
            "base_case": str(out_raw.get("base_case") or "").strip(),
            "upside_catalyst": str(out_raw.get("upside_catalyst") or "").strip(),
            "pressure_scenario": str(out_raw.get("pressure_scenario") or "").strip(),
        },
        "advice": {
            "stance_headline": str(adv_raw.get("stance_headline") or "").strip(),
            "primary_playbook": str(adv_raw.get("primary_playbook") or "").strip(),
            "focus_directions": [
                {
                    "direction": str(d.get("direction") or "").strip(),
                    "why": str(d.get("why") or "").strip(),
                    "anchor": str(d.get("anchor") or "").strip(),
                }
                for d in (adv_raw.get("focus_directions") or [])
                if isinstance(d, dict) and (d.get("direction") or d.get("why"))
            ][:3],
            "trap_to_avoid": str(adv_raw.get("trap_to_avoid") or "").strip(),
            "wrong_if": str(adv_raw.get("wrong_if") or "").strip(),
        },
    }

    wechat_copy = _assemble_wechat_copy(g_key, bounds, narrative, cfg)
    comp = check_advisor_compliance(wechat_copy)
    derived = {"news": key_news}
    grounding = require_numeric_grounding({**narrative, "wechat_copy": wechat_copy}, {**fact_packet, **derived})
    style_audit = audit_anti_ai_slop(wechat_copy)

    persist_data = {
        "granularity": g_key,
        "period_start": bounds["review_start"],
        "period_end": bounds["review_end"],
        "bounds": bounds,
        "derived_facts": derived,
        **narrative,
        "wechat_copy": wechat_copy,
        "source_mode": "ai",
        "custom_focus": custom_focus.strip(),
        "compliance": comp,
        "grounding": grounding,
        "style_audit": style_audit,
    }
    with SessionLocal() as s:
        row = s.execute(
            select(Report).where(Report.kind == "periodic_report", Report.ref == g_key, Report.date == key_date)
        ).scalar_one_or_none()
        if row is None:
            row = Report(
                kind="periodic_report",
                ref=g_key,
                date=key_date,
                data=persist_data,
                ai_text=wechat_copy,
                ai_model=model_tag,
            )
            s.add(row)
        else:
            row.data = persist_data
            row.ai_text = wechat_copy
            row.ai_model = model_tag
            row.updated_at = datetime.now()
        s.commit()

    return clean_json({
        "ok": True,
        "granularity": g_key,
        "period_start": bounds["review_start"],
        "period_end": bounds["review_end"],
        "period_key_date": key_date,
        "model": model_tag,
        "report": {
            **narrative,
            "wechat_copy": wechat_copy,
            "source_mode": "ai",
            "model": model_tag,
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "compliance": comp,
            "grounding": grounding,
            "style_audit": style_audit,
        },
        "history": _list_periodic_history(g_key),
    })


def save_periodic_five_lenses(payload: dict[str, Any]) -> dict[str, Any]:
    """保存投顾手工微调后的四幕周期战略研报，持久化至 reports 表。"""
    g_key = str(payload.get("granularity") or "weekly").strip()
    if g_key not in GRANULARITY_META:
        g_key = "weekly"
    raw_end = str(payload.get("period_key_date") or payload.get("period_end") or latest_trade_date())[:10]
    bounds = resolve_natural_period_bounds(g_key, end_date=raw_end)
    key_date = bounds["review_key_date"]

    narrative = {
        "executive_summary": str(payload.get("executive_summary") or "").strip(),
        "review": payload.get("review") or {},
        "macro_transmission": payload.get("macro_transmission") or {},
        "outlook": payload.get("outlook") or {},
        "advice": payload.get("advice") or {},
    }
    cfg = get_periodic_config()
    wechat_copy = str(payload.get("wechat_copy") or "").strip() or _assemble_wechat_copy(
        g_key, bounds, narrative, cfg
    )
    ws = get_periodic_report_workspace(granularity=g_key, end_date=key_date)
    derived = ws.get("derived_facts") or {}
    grounding = require_numeric_grounding({**narrative, "wechat_copy": wechat_copy}, ws)
    comp = check_advisor_compliance(wechat_copy)
    style_audit = audit_anti_ai_slop(wechat_copy)

    persist_data = {
        "granularity": g_key,
        "period_start": bounds["review_start"],
        "period_end": bounds["review_end"],
        "bounds": bounds,
        "derived_facts": derived,
        **narrative,
        "wechat_copy": wechat_copy,
        "source_mode": "custom",
        "compliance": comp,
        "grounding": grounding,
        "style_audit": style_audit,
    }
    with SessionLocal() as s:
        row = s.execute(
            select(Report).where(Report.kind == "periodic_report", Report.ref == g_key, Report.date == key_date)
        ).scalar_one_or_none()
        if row is None:
            row = Report(kind="periodic_report", ref=g_key, date=key_date, data=persist_data, ai_text=wechat_copy, ai_model="custom")
            s.add(row)
        else:
            row.data = persist_data
            row.ai_text = wechat_copy
            row.updated_at = datetime.now()
        s.commit()
    return clean_json({"ok": True, "wechat_copy": wechat_copy, "compliance": comp, "style_audit": style_audit})


def _is_last_trade_day_of_month(d: date) -> bool:
    """判断指定日期是否为当月最后一个 A 股交易日。"""
    if not is_trade_date(d.strftime("%Y-%m-%d")):
        return False
    last_day = pycal.monthrange(d.year, d.month)[1]
    for day_num in range(d.day + 1, last_day + 1):
        if is_trade_date(date(d.year, d.month, day_num).strftime("%Y-%m-%d")):
            return False
    return True


def run_scheduled_periodic_report(granularity: str = "weekly", manual: bool = False) -> dict[str, Any]:
    """P3 无人值守自动成稿与飞书/邮件预审推送（周五15:50周报 / 月末最后交易日16:00月报）。"""
    g_key = granularity if granularity in GRANULARITY_META else "weekly"
    now = datetime.now()
    today = now.date()
    today_str = today.strftime("%Y-%m-%d")

    if not manual:
        if g_key == "weekly" and (today.weekday() != 4 or not is_trade_date(today_str)):
            return {"ok": True, "skipped": True, "reason": f"{today_str} 非周五交易日，跳过自动周报"}
        if g_key == "monthly" and not _is_last_trade_day_of_month(today):
            return {"ok": True, "skipped": True, "reason": f"{today_str} 非月末最后交易日，跳过自动月报"}

    meta = GRANULARITY_META[g_key]
    bounds = resolve_natural_period_bounds(g_key, now=now)
    if llm.available():
        res = generate_periodic_ai_report(granularity=g_key)
        rep = res.get("report") or {}
        ws = get_periodic_report_workspace(granularity=g_key, end_date=res.get("period_key_date"))
        key_date = res.get("period_key_date") or bounds["review_key_date"]
    else:
        ws = get_periodic_report_workspace(granularity=g_key, force=True)
        rep = ws.get("report") or {}
        key_date = ws.get("period_key_date") or bounds["review_key_date"]

    pushed: list[str] = []
    try:
        from . import notifier

        ncfg = notifier.get_notify_config(masked=False)
        if manual or not notifier.is_in_dnd():
            adv = rep.get("advice") or {}
            title = f"【周期研报预审】{meta['label']}（{bounds['review_label']}）已自动成稿"
            md_lines = [
                f"**核心定调**：{rep.get('executive_summary') or '--'}",
                f"**主笔立场**：{adv.get('stance_headline') or '--'}",
                f"**打法摘要**：{str(adv.get('primary_playbook') or '')[:160]}",
                "",
                "请打开 AStock Lens「周期战略研报」页面精修确认，一键导出【一页通简报 PNG】或【完整版 A4 PDF】。",
            ]
            md_body = "\n".join(md_lines)
            require_numeric_grounding({"title": title, "body": md_body}, ws)
            if ncfg.get("feishu_enabled"):
                notifier.send_feishu(title, md_body, level="P2", cfg=ncfg.get("feishu", ncfg), facts=ws)
                pushed.append("feishu")
            if ncfg.get("email_enabled"):
                notifier.send_email(title, md_body, level="P2", cfg=ncfg.get("email", ncfg), facts=ws)
                pushed.append("email")
    except NumericGroundingError:
        raise
    except Exception as e:  # noqa: BLE001
        log.warning("周期研报自动预审推送异常: %s", e)

    return clean_json({
        "ok": True,
        "skipped": False,
        "granularity": g_key,
        "period_key_date": key_date,
        "source_mode": rep.get("source_mode") or "rule_baseline",
        "pushed": pushed,
    })
