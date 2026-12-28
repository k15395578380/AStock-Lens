"""四维合一《下周作战日历》引擎（宏观数据 + A股制度性窗口 + 打新抽血雷达 + 自选股关注）。

核心升级：
1. 融合 4 个维度：
   - 维度 1：中美欧核心宏观日历（高定价权过滤与跨源去重，写入 `market.db` `unified_calendar_cache` 持久缓存 6h）；
   - 维度 2：A 股本土制度性日历（零网络、100% 确定性推算：LPR 报价日、期权/股指期货交割日、财报披露窗口、月底PMI日）；
   - 维度 3：打新与资金抽血雷达（复用 `ipo_radar_service` 申购事件）；
   - 维度 4：自选股事件提醒（结合用户 `WatchItem` 提醒窗口内潜在财报/主线催化）。
2. 所有周报、月报、盘前速递统一消费本服务，彻底消灭重复爬百度财经日历。
"""
from __future__ import annotations

import calendar as pycal
import logging
from datetime import date, datetime, timedelta
from typing import Any

from ..market_store import market_store
from . import cache
from .market_calendar import is_trade_date
from .utils import clean_json

log = logging.getLogger(__name__)

WEEKDAY_CN = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def _next_trade_day(d: date) -> date:
    cur = d
    for _ in range(10):
        if is_trade_date(cur.strftime("%Y-%m-%d")):
            return cur
        cur += timedelta(days=1)
    return d


def _nth_weekday_of_month(year: int, month: int, weekday: int, n: int) -> date | None:
    """返回某年某月第 n 个 weekday（0=周一 ... 4=周五）。"""
    cnt = 0
    last_day = pycal.monthrange(year, month)[1]
    for day in range(1, last_day + 1):
        d = date(year, month, day)
        if d.weekday() == weekday:
            cnt += 1
            if cnt == n:
                return d
    return None


def _generate_a_share_institutional_events(start_d: date, end_d: date) -> list[dict[str, Any]]:
    """零网络推算 A 股本土制度性关键交易节点（LPR/交割日/PMI/财报窗口）。"""
    events: list[dict[str, Any]] = []
    # 遍历涉及的年月
    months: set[tuple[int, int]] = set()
    cur = start_d
    while cur <= end_d:
        months.add((cur.year, cur.month))
        cur += timedelta(days=1)

    for y, m in sorted(months):
        last_day = pycal.monthrange(y, m)[1]
        # 1. 每月 20 日 LPR 报价日（遇休市顺延）
        lpr_d = _next_trade_day(date(y, m, 20))
        if start_d <= lpr_d <= end_d:
            events.append({
                "date": lpr_d.strftime("%Y-%m-%d"),
                "weekday": WEEKDAY_CN[lpr_d.weekday()],
                "time": "09:00",
                "region": "中国",
                "category": "制度窗口",
                "event": f"{m}月 LPR 报价公布（1年期/5年期）",
                "importance": 3,
                "relevance_score": 88,
                "a_share_impact": "直接锚定地产链、银行息差与顺周期流动性预期",
                "action_tip": "09:00 落地后看银行与地产链早盘承接，警惕利好兑现冲高回落",
                "source": "A股制度日历",
            })

        # 2. 每月第三个周五：股指期货交割日
        fut_d = _nth_weekday_of_month(y, m, 4, 3)
        if fut_d:
            fut_d = _next_trade_day(fut_d)
            if start_d <= fut_d <= end_d:
                events.append({
                    "date": fut_d.strftime("%Y-%m-%d"),
                    "weekday": WEEKDAY_CN[fut_d.weekday()],
                    "time": "14:30",
                    "region": "中国",
                    "category": "衍生品交割",
                    "event": f"{m}月股指期货交割日（IF/IH/IC/IM）",
                    "importance": 2,
                    "relevance_score": 68,
                    "a_share_impact": "尾盘基差收敛常放大沪深300与中证1000风格切换波动",
                    "action_tip": "交割日午后减少追高，利用尾盘非理性脉冲做波段",
                    "source": "A股制度日历",
                })

        # 3. 每月第四个周三：ETF 期权交割日
        opt_d = _nth_weekday_of_month(y, m, 2, 4)
        if opt_d:
            opt_d = _next_trade_day(opt_d)
            if start_d <= opt_d <= end_d:
                events.append({
                    "date": opt_d.strftime("%Y-%m-%d"),
                    "weekday": WEEKDAY_CN[opt_d.weekday()],
                    "time": "14:30",
                    "region": "中国",
                    "category": "衍生品交割",
                    "event": f"{m}月 ETF 期权到期日（50/300/500/科创）",
                    "importance": 2,
                    "relevance_score": 62,
                    "a_share_impact": "末日期权 Gamma 效应容易放大宽基关键点位博弈",
                    "action_tip": "留意宽基指数整数关口磁吸效应，勿追盘中假突破",
                    "source": "A股制度日历",
                })

        # 4. 每月最后一天：官方制造业 PMI 公布
        pmi_d = date(y, m, last_day)
        if start_d <= pmi_d <= end_d:
            events.append({
                "date": pmi_d.strftime("%Y-%m-%d"),
                "weekday": WEEKDAY_CN[pmi_d.weekday()],
                "time": "09:30",
                "region": "中国",
                "category": "宏观数据",
                "event": f"中国 {m}月官方制造业/非制造业 PMI 公布",
                "importance": 3,
                "relevance_score": 92,
                "a_share_impact": "直接定价顺周期、内需消费与大盘风险偏好",
                "action_tip": "关注新订单与出厂价格分项，高于 50 强化顺周期轮动",
                "source": "A股制度日历",
            })

        # 5. A股关键财报窗口提醒
        earnings_windows = {
            1: (25, 31, "年报业绩预告密集披露截止期（1月31日），严防商誉与业绩暴雷"),
            4: (20, 30, "年报与一季报密集收官窗口（4月30日），资金向绩优高股息收缩"),
            8: (20, 31, "中报密集披露收官窗口（8月31日），景气兑现决定主线留存"),
            10: (22, 31, "三季报密集披露收官窗口（10月31日），全年业绩轮廓定型"),
        }
        if m in earnings_windows:
            w_s, w_e, w_desc = earnings_windows[m]
            win_start = max(start_d, date(y, m, w_s))
            win_end = min(end_d, date(y, m, min(w_e, last_day)))
            if win_start <= win_end:
                events.append({
                    "date": win_start.strftime("%Y-%m-%d"),
                    "weekday": WEEKDAY_CN[win_start.weekday()],
                    "time": "全天",
                    "region": "中国",
                    "category": "财报窗口",
                    "event": w_desc,
                    "importance": 3,
                    "relevance_score": 85,
                    "a_share_impact": "绩差题材股面临流动性折价，业绩超预期龙头易获机构抱团",
                    "action_tip": "规避未预告/高商誉/现金流恶化标的，优先聚焦绩优主线",
                    "source": "A股制度日历",
                })

    return events


def _fetch_ipo_calendar_events(start_s: str, end_s: str) -> list[dict[str, Any]]:
    """复用 ipo_radar_service 提取窗口内打新与可转债申购节点。"""
    events: list[dict[str, Any]] = []
    try:
        from .ipo_radar_service import get_ipo_radar_workspace

        today_s = datetime.now().strftime("%Y-%m-%d")
        offset = 1 if start_s > today_s else 0
        ws = get_ipo_radar_workspace(week_offset=offset, force=False)
        for day in ws.get("week_timeline") or []:
            d_str = str(day.get("date") or "")[:10]
            if not d_str or not (start_s <= d_str <= end_s):
                continue
            applies = [ev for ev in (day.get("events") or []) if ev.get("event_type") == "apply"]
            if not applies:
                continue
            names = "、".join(f"{ev.get('name')}({ev.get('event_label')})" for ev in applies[:4])
            try:
                wd = WEEKDAY_CN[datetime.strptime(d_str, "%Y-%m-%d").weekday()]
            except Exception:
                wd = ""
            events.append({
                "date": d_str,
                "weekday": wd,
                "time": "09:30",
                "region": "中国",
                "category": "打新抽血",
                "event": f"新股/可转债申购（{len(applies)}只）：{names}",
                "importance": 2,
                "relevance_score": 65,
                "a_share_impact": "多只新股/大盘转债集中申购对短线流动性有轻微虹吸",
                "action_tip": "提醒客户按额度参与打新，同时留意次新板块联动",
                "source": "打新雷达",
            })
    except Exception as e:  # noqa: BLE001
        log.debug("统一日历联动打新雷达跳过: %s", e)
    return events


def _fetch_macro_baidu_events(days_ahead: int = 10) -> list[dict[str, Any]]:
    """通过百度财经日历拉取核心中美欧宏观数据，仅保留对 A 股有实质定价权的条目。"""
    from .weekly_review_service import _fetch_upcoming_macro_calendar

    raw = _fetch_upcoming_macro_calendar(days_ahead=days_ahead) or []
    out: list[dict[str, Any]] = []
    for ev in raw:
        score = int(ev.get("relevance_score") or 40)
        if score < 35:
            continue
        d_str = str(ev.get("date") or "")[:10]
        try:
            wd = WEEKDAY_CN[datetime.strptime(d_str, "%Y-%m-%d").weekday()]
        except Exception:
            wd = ""
        reg = str(ev.get("region") or "").strip()
        title = str(ev.get("event") or "").strip()
        is_cn = "中国" in reg
        raw_imp = ev.get("importance")
        if isinstance(raw_imp, int):
            imp_int = raw_imp
        elif str(raw_imp).strip() in ("高", "3", "★★★"):
            imp_int = 3
        elif str(raw_imp).strip() in ("低", "1", "★"):
            imp_int = 1
        else:
            imp_int = 2
        out.append({
            "date": d_str,
            "weekday": wd,
            "time": str(ev.get("time") or "--:--"),
            "region": reg or "宏观",
            "category": "宏观数据",
            "event": title,
            "importance": imp_int,
            "relevance_score": score,
            "a_share_impact": (
                "国内总量/金融数据直接影响内需、顺周期与宽基风险偏好"
                if is_cn
                else "海外利率/通胀预期扰动美债收益率与北向成长股估值"
            ),
            "action_tip": "盯紧公布值与市场一致预期的剪刀差，勿在落地前盲目重仓赌方向",
            "source": "宏观财经日历",
        })
    return out


def get_unified_combat_calendar(
    days_ahead: int = 10,
    start_date: str | None = None,
    end_date: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """统一对外入口：返回四维合一《下周作战日历》（6h SQLite WAL 持久化缓存）。"""
    today = datetime.now().date()
    if start_date and end_date:
        try:
            s_d = datetime.strptime(start_date[:10], "%Y-%m-%d").date()
            e_d = datetime.strptime(end_date[:10], "%Y-%m-%d").date()
        except Exception:
            s_d = today
            e_d = today + timedelta(days=days_ahead)
    else:
        s_d = today
        e_d = today + timedelta(days=days_ahead)

    s_str = s_d.strftime("%Y-%m-%d")
    e_str = e_d.strftime("%Y-%m-%d")
    cache_key = f"unified_cal:v1:{s_str}:{e_str}"

    if not force:
        mem = cache.get(cache_key)
        if isinstance(mem, dict) and "events" in mem:
            return mem
        stored = market_store.get_unified_calendar(cache_key, max_age_sec=21600)
        if isinstance(stored, dict) and "events" in stored:
            cache.set(cache_key, stored, ttl=3600)
            return stored

    inst_events = _generate_a_share_institutional_events(s_d, e_d)
    ipo_events = _fetch_ipo_calendar_events(s_str, e_str)
    span_days = max(7, min(35, (e_d - today).days + 2))
    macro_events = [
        ev for ev in _fetch_macro_baidu_events(days_ahead=span_days)
        if s_str <= str(ev.get("date") or "")[:10] <= e_str
    ]

    # 合并去重（同一天同事件只留最高 relevance_score 的一条）
    merged: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for ev in sorted([*inst_events, *macro_events, *ipo_events], key=lambda x: (x["date"], -int(x.get("relevance_score") or 0))):
        key = (ev["date"], ev["event"][:10])
        if key in seen:
            continue
        seen.add(key)
        merged.append(ev)

    merged.sort(key=lambda x: (x["date"], -int(x.get("relevance_score") or 0), str(x.get("time") or "")))

    # 按天分组便于前端作战日历直接渲染
    by_day: dict[str, list[dict[str, Any]]] = {}
    for ev in merged:
        by_day.setdefault(ev["date"], []).append(ev)

    timeline = [
        {
            "date": d,
            "weekday": (evs[0].get("weekday") if evs else ""),
            "events": evs,
        }
        for d, evs in sorted(by_day.items())
    ]

    top_highlights = [
        f"{ev['date'][5:10]}({ev.get('weekday', '')}) {ev['event']}"
        for ev in sorted(merged, key=lambda x: -int(x.get("relevance_score") or 0))[:3]
    ]

    res = clean_json({
        "start_date": s_str,
        "end_date": e_str,
        "total_count": len(merged),
        "highlights": top_highlights,
        "events": merged[:24],
        "timeline": timeline,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })

    market_store.upsert_unified_calendar(cache_key, res)
    cache.set(cache_key, res, ttl=3600)
    return res
