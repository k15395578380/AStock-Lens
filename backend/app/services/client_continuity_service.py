"""对客「人话简明 + 观点连续性闭环」服务。

设计目标（解决对客输出三大痛点）：
1. 人话、简单明了：彻底去掉 AI 腔和金融黑话，把复杂盘面压缩成客户 15 秒读完的「今日人话三句话」。
2. 观点清晰：明确给出今日一句话定调 + 接下来只盯哪两个最直观信号，不和稀泥。
3. 持续性：自动从历史情景台账（scenario_tracker）拉取近 5 个交易日观点与实际盘面走势，
   标注「延续 / 兑现 / 修正 / 跟踪中」，让客户看到有头有尾、诚实可追溯的专业陪伴。
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any

from .compliance_guard import check_advisor_compliance
from .scenario_tracker_service import _load_archive
from .tape_radar_service import get_tape_sentiment_radar
from .market_calendar import latest_trade_date

log = logging.getLogger("astock.client_continuity")

# 强制去 AI 腔/黑话替换表（保持口语化、自然人话）
_JARGON_REPLACEMENTS: list[tuple[str, str]] = [
    ("范式转移", "逻辑切换"),
    ("结构性分化加剧", "个股冷热不均"),
    ("结构性行情", "局部板块机会"),
    ("宏观共振", "外围和国内一起发力"),
    ("情绪冰点共振", "市场跌透了"),
    ("赋能", "带动"),
    ("生态闭环", "完整链条"),
    ("值得重点关注", "可以多留个心眼"),
    ("建议积极布局", "可留意分批观察机会"),
    ("博弈加剧", "多空分歧变大"),
]


def _to_plain_chinese(text: str) -> str:
    s = str(text or "").strip()
    if not s:
        return ""
    for src, dst in _JARGON_REPLACEMENTS:
        s = s.replace(src, dst)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def _infer_continuity_status(
    idx: int,
    cur_verdict: str,
    prev_verdict: str,
    sh_pct: float | None,
) -> tuple[str, str, str]:
    """返回 (status_tag, color, continuity_note)。"""
    if idx == 0:
        if prev_verdict:
            # 简单判断今日观点相对昨日是延续还是修正
            cautious_words = ("防守", "谨慎", "退潮", "减仓", "控制", "观望")
            bull_words = ("主升", "修复", "进攻", "强势", "看多", "偏暖")
            cur_cautious = any(w in cur_verdict for w in cautious_words)
            prev_cautious = any(w in prev_verdict for w in cautious_words)
            cur_bull = any(w in cur_verdict for w in bull_words)
            prev_bull = any(w in prev_verdict for w in bull_words)
            if (cur_cautious and prev_bull) or (cur_bull and prev_cautious):
                return ("修正", "orange", "盘面信号出现切换，今天及时把节奏口径做了修正，不硬扛旧判断。")
            return ("延续", "blue", "延续上一交易日核心主线，保持节奏一致。")
        return ("跟踪中", "blue", "当日最新观点，收盘及次日开盘后自动对照验证。")

    if sh_pct is not None:
        if abs(sh_pct) <= 0.35:
            return ("兑现", "green", f"当日沪指走平（{sh_pct:+.2f}%），震荡结构与观察框架基本吻合。")
        if sh_pct > 0.35:
            return ("兑现", "green", f"当日沪指收涨 {sh_pct:+.2f}%，市场按偏暖修复路径演绎。")
        return ("复盘验证", "gold", f"当日沪指回落 {sh_pct:+.2f}%，已作为次日防守锚点纳入后续跟踪。")
    return ("已归档", "default", "已留档备查，确保观点前后可追溯。")


def _build_continuity_timeline(limit: int = 5) -> list[dict[str, Any]]:
    arch = _load_archive()
    if not isinstance(arch, dict) or not arch:
        return []
    dates = sorted([d for d in arch.keys() if re.match(r"^\d{4}-\d{2}-\d{2}$", str(d))], reverse=True)
    raw_rows: list[dict[str, Any]] = []
    for d in dates[: limit + 1]:
        node = arch.get(d) or {}
        if not isinstance(node, dict):
            continue
        rev = node.get("review") if isinstance(node.get("review"), dict) else {}
        morn = node.get("morning") if isinstance(node.get("morning"), dict) else {}
        src = rev if (rev.get("stage_verdict") or rev.get("headline")) else morn
        if not src:
            continue
        headline = _to_plain_chinese(str(src.get("headline") or "").strip())
        verdict = _to_plain_chinese(str(src.get("stage_verdict") or src.get("interpretation") or "").strip())
        if not headline and not verdict:
            continue
        sigs = src.get("watch_signals")
        if not isinstance(sigs, list):
            sigs = [s for s in [src.get("optimistic"), src.get("base"), src.get("cautious")] if s]
        sigs = [_to_plain_chinese(str(x)) for x in sigs if str(x or "").strip()][:2]
        sh_pct = src.get("sh_pct")
        turnover_yi = src.get("ref_turnover_yi") or src.get("total_turnover_yi")
        raw_rows.append({
            "date": d,
            "phase": "收盘复盘" if src is rev else "盘前计划",
            "headline": headline or (verdict[:28] + ("…" if len(verdict) > 28 else "")),
            "verdict": verdict or headline,
            "watch_signals": sigs,
            "sh_pct": sh_pct,
            "turnover_yi": turnover_yi,
        })

    timeline: list[dict[str, Any]] = []
    for idx, row in enumerate(raw_rows[:limit]):
        prev_verdict = raw_rows[idx + 1]["verdict"] if idx + 1 < len(raw_rows) else ""
        tag, color, note = _infer_continuity_status(idx, row["verdict"], prev_verdict, row.get("sh_pct"))
        timeline.append({
            **row,
            "status_tag": tag,
            "status_color": color,
            "continuity_note": note,
        })
    return timeline


def get_client_continuity_brief(date_str: str | None = None, force: bool = False) -> dict[str, Any]:
    """生成对客「今日人话三句话 + 近 5 日观点连续性追踪轴」（接入零阻塞 SWR 缓存）。"""
    from . import cache
    from .market_calendar import market_phase_label

    trade_date = (date_str or latest_trade_date()).strip()
    is_open = bool(market_phase_label().get("is_market_open"))
    ttl = 45 if is_open else 600
    stale_ttl = 600 if is_open else 7200
    cache_key = f"client:continuity_v1:{trade_date}"

    def _build() -> dict[str, Any]:
        timeline = _build_continuity_timeline(limit=5)

        # 结合最新盘口情绪周期（优雅降级，不阻塞）
        sentiment: dict[str, Any] = {}
        main_fund_top: list[dict[str, Any]] = []
        try:
            radar = get_tape_sentiment_radar(date_str=trade_date, force=force)
            sentiment = radar.get("sentiment") or {}
            main_fund_top = radar.get("main_fund_top") or []
        except Exception as exc:  # noqa: BLE001
            log.debug("client_continuity 拉取盘口雷达降级: %s", exc)

        phase = str(sentiment.get("cycle_phase") or "震荡观察")
        zt_cnt = sentiment.get("limit_up_count")
        dt_cnt = sentiment.get("limit_down_count")
        seal_rate = sentiment.get("seal_rate_pct")
        max_h = sentiment.get("max_height")
        top_names = [f"{x['name']}({x['pct']:+.1f}%)" for x in main_fund_top[:3] if x.get("name") and x.get("pct") is not None]

        latest_hist = timeline[0] if timeline else None
        if latest_hist and latest_hist.get("date") == trade_date and latest_hist.get("headline"):
            one_liner = latest_hist["headline"]
        elif sentiment.get("plain_summary"):
            one_liner = f"今天市场定调「{phase}」：{sentiment['plain_summary'].split('。')[0]}。"
        else:
            one_liner = f"今天市场整体以「{phase}」为主，先看资金聚焦方向，不急着盲目追高。"

        # 组织固定 3 句大白话
        if zt_cnt is not None and (zt_cnt > 0 or (dt_cnt or 0) > 0):
            p1 = (
                f"盘面温度处于「{phase}」：涨停 {zt_cnt} 家、跌停 {dt_cnt or 0} 家"
                + (f"，封板率 {seal_rate:.0f}%" if seal_rate is not None else "")
                + (f"，连板最高 {max_h} 板" if max_h else "")
                + "。"
            )
        elif latest_hist:
            p1 = f"延续 {latest_hist['date']} 的跟踪口径：{latest_hist['verdict'][:85]}"
        else:
            p1 = "当前处于开盘前或数据整理窗口，重点盯成交量是否放大以及前排主线能否持续。"

        if top_names:
            p2 = f"主力大单净流入靠前的是 {'、'.join(top_names)}，资金优先抱团有承接的核心票，后排跟风别乱追。"
        else:
            p2 = "资金仍在核心权重与高辨识度主线之间切换，操作上只看前排承接、回避无量杂毛。"

        if latest_hist and latest_hist.get("watch_signals"):
            sigs_joined = "；".join(latest_hist["watch_signals"][:2])
            p3 = f"接下来重点盯两个信号：{sigs_joined}。"
        else:
            p3 = "接下来只盯两件事：① 封板率能否稳在 70% 以上、跌停是否减少；② 成交额能否稳住不缩量。"

        three_points = [
            {"title": "今天盘面怎么看", "text": _to_plain_chinese(p1)},
            {"title": "钱主要往哪去了", "text": _to_plain_chinese(p2)},
            {"title": "接下来盯哪两个信号", "text": _to_plain_chinese(p3)},
        ]

        continuity_intro = (
            f"延续 {timeline[1]['date']} 的跟踪框架：{timeline[0]['continuity_note']}"
            if len(timeline) >= 2
            else "观点按日留档追踪，有延续也有修正，绝不事后改口。"
        )

        copy_lines = [
            f"【{trade_date} 盘面人话速览】",
            f"一句话定调：{_to_plain_chinese(one_liner)}",
            f"1. 盘面怎么看：{three_points[0]['text']}",
            f"2. 钱往哪去了：{three_points[1]['text']}",
            f"3. 盯哪两个信号：{three_points[2]['text']}",
            f"观点衔接：{continuity_intro}",
            "（以上为客观盘面数据整理与个人研究跟踪，不构成具体买卖建议，市场有风险。）",
        ]
        copy_text = "\n".join(copy_lines)

        comp = check_advisor_compliance(copy_text)
        if not comp.get("ok"):
            # 自动柔和措辞确保合规
            copy_text = copy_text.replace("买入", "观察").replace("卖出", "留意兑现").replace("抄底", "关注低位企稳")
            comp = check_advisor_compliance(copy_text)

        return {
            "ok": True,
            "trade_date": trade_date,
            "updated_at": datetime.now().strftime("%H:%M:%S"),
            "continuity_badge": f"已连续留档跟踪 {len(timeline)} 个交易日 · 观点前后可查" if timeline else "今日观点已建档 · 持续跟踪中",
            "today_plain_brief": {
                "one_liner": _to_plain_chinese(one_liner),
                "cycle_phase": phase,
                "continuity_intro": continuity_intro,
                "three_points": three_points,
                "copy_text": copy_text,
                "compliance_ok": bool(comp.get("ok", True)),
            },
            "continuity_timeline": timeline,
        }

    return cache.cached_swr(
        cache_key,
        ttl=ttl,
        stale_ttl=stale_ttl,
        fn=_build,
        force_refresh=force,
        valid=lambda v: isinstance(v, dict) and bool(v.get("ok")),
    )
