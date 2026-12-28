"""每日盘后复盘扩展模块：宽基 ETF 摘要、核心消息催化、黄金三段式定调与对客汇报长卡结构化数据。"""
from __future__ import annotations

import concurrent.futures
import logging
from typing import Any

from .anti_ai_slop import HUMAN_COMPLIANCE_FOOTER, audit_anti_ai_slop
from .etf_flow_service import get_etf_flow_overview
from .fact_guard import build_review_fact_trace
from .review_catalyst_service import extract_market_catalysts_async
from .scenario_tracker_service import get_saved_review_scenarios, record_review_scenarios

log = logging.getLogger(__name__)


def _build_watchlist_digest() -> dict[str, Any]:
    return {
        "groups": [],
        "top_gainers": [],
        "top_losers": [],
        "all_items": [],
    }


def _build_rule_headline(
    sh_pct: float,
    cy_pct: float,
    tot_yi: float | None,
    diff_yi: float | None,
    up_cnt: int,
    down_cnt: int,
    zt_cnt: int,
    dt_cnt: int,
    seal_rate: Any,
    prev_zt_prem: float | None,
    top_ind_name: str,
    bot_ind_name: str,
) -> str:
    """生成「前半句重要事实/反差，后半句鲜明观点」的对客高吸引力标题（16~26字，零套话）。"""
    tot_stocks = max(1, up_cnt + down_cnt)
    up_ratio = up_cnt / tot_stocks * 100.0
    prem = float(prev_zt_prem) if prev_zt_prem is not None else 0.0
    seal_num = float(seal_rate) if isinstance(seal_rate, (int, float)) else 70.0
    vol_str = f"{tot_yi / 10000:.2f}万亿" if (tot_yi and tot_yi >= 10000) else (f"{tot_yi:.0f}亿" if tot_yi else "缩量")

    if up_ratio <= 35.0 or sh_pct <= -0.8 or cy_pct <= -1.6:
        if diff_yi is not None and diff_yi < -1000:
            return f"缩量至{vol_str}普跌，地量未现先管住手"
        if dt_cnt >= 15:
            return f"跌停扩至{dt_cnt}家，情绪退潮别伸手接飞刀"
        return f"超{down_cnt}股收绿承压，防守优先不抄底"
    if seal_num < 60.0 or prem < -0.5:
        return f"封板率跌至{seal_num:.0f}%，冲高兑现别追后排"
    if up_ratio >= 65.0 and zt_cnt >= 60:
        if diff_yi is not None and diff_yi > 800:
            return f"放量{vol_str}{top_ind_name}领涨，做多窗口已打开"
        return f"超{up_cnt}股普涨回暖，盯紧{top_ind_name}前排"
    if diff_yi is not None and diff_yi < -1000:
        return f"缩量{abs(diff_yi):.0f}亿轮动，没先手千万别追高"
    if bot_ind_name and top_ind_name and bot_ind_name != top_ind_name:
        return f"{top_ind_name}走强{bot_ind_name}承压，高低切换节奏明显"
    return f"两市成交{vol_str}震荡，只盯主线不追脉冲"


def _build_dynamic_rule_review_verdict(
    sh_pct: float,
    cy_pct: float,
    tot_yi: float | None,
    diff_pct: float | None,
    vol_desc: str,
    up_cnt: int,
    down_cnt: int,
    zt_cnt: int,
    dt_cnt: int,
    zb_cnt: int,
    seal_rate: Any,
    prev_zt_prem: float | None,
    temp: int,
    top_ind_name: str,
    top_ind_str: str,
    bot_ind_str: str,
    etf_summary: dict[str, Any],
    top_leader_name: str = "",
    dt_leader_name: str = "",
) -> tuple[str, str, list[str]]:
    """按投顾三层框架（指数大环境→板块支撑→核心龙头/亏钱效应）输出定调与应对，零「若/明日观察/才算/能否」。"""
    tot_stocks = max(1, up_cnt + down_cnt)
    up_ratio = up_cnt / tot_stocks * 100.0
    vd = float(diff_pct) if diff_pct is not None else 0.0
    prem = float(prev_zt_prem) if prev_zt_prem is not None else 0.0
    etf_diff = etf_summary.get("latest_diff_yi") if etf_summary.get("available") else None
    etf_hint = f"，宽基ETF单日份额{etf_diff:+.2f}亿份" if etf_diff is not None else ""
    leader_hint = f"（情绪前排看{top_leader_name}）" if top_leader_name else ""
    dt_hint = f"（{dt_leader_name}等跌停砸出亏钱效应）" if dt_leader_name else ""

    # 分档 1：普跌调整日
    if up_ratio <= 35.0 or sh_pct <= -0.8 or cy_pct <= -1.6:
        vol_nature = "放量砸盘宣泄" if vd >= 6.0 else "缩量阴跌还没出恐慌盘和极致地量"
        stage_verdict = (
            f"大盘环境明确偏弱，今天不是良性回调而是普跌寻底（上涨仅 {up_ratio:.0f}%，温度 {temp}℃），"
            f"量价属于{vol_nature}；短线情绪退潮、跌停 {dt_cnt} 家{dt_hint}，当前以防守看戏为主，别急着左侧接飞刀。"
        )
        key_variables = f"两市成交 {vol_desc}{etf_hint}，{bot_ind_str} 领跌拖累盘面，资金缺乏持续进攻共识。"
        watch_signals = [
            f"仓位纪律：普跌环境没有合适买点，耐心等恐慌盘出清或极致缩量后再动手；单边弱势板块直接跳过。",
            "持仓应对：连续急跌后的低位不情绪化割肉，真要调仓留到反抽阳线顺势做减法，反抽也别急着追高加回。",
        ]
        return stage_verdict, key_variables, watch_signals

    # 分档 2：短线高分歧 / 冲高兑现日
    seal_num = float(seal_rate) if isinstance(seal_rate, (int, float)) else 70.0
    if seal_num < 60.0 or prem < -0.5 or (vd >= 10.0 and up_ratio < 50.0):
        stage_verdict = (
            f"指数表面稳住、内里已是高分歧兑现（封板率仅 {seal_rate}%、昨涨停溢价 {prem:+.2f}%、炸板 {zb_cnt} 家），"
            f"资金在 {top_ind_name} 与高位股之间剧烈高低切；没有先手筹码别追高，只做去弱留强。"
        )
        key_variables = f"两市成交 {vol_desc}，{top_ind_str} 局部承接{leader_hint}，{bot_ind_str} 兑现回调{dt_hint}。"
        watch_signals = [
            f"短线节奏：炸板和大面集中在后排跟风股，持仓里拉高不封板或掉队品种趁冲高兑现，绝不盲目接力后排。",
            f"方向锚定：只盯有资金和业绩/政策共振的 {top_ind_name} 前排核心{leader_hint}，弱势退潮方向先放一边。",
        ]
        return stage_verdict, key_variables, watch_signals

    # 分档 3：放量普涨进攻日
    if up_ratio >= 65.0 and temp >= 58:
        stage_verdict = (
            f"大盘量价共振走强（上涨占比 {up_ratio:.0f}%，温度 {temp}℃），短线情绪与赚钱效应同步回暖，"
            f"资金合力聚焦 {top_ind_name}{leader_hint}；做多窗口打开，主线核心底仓拿稳，早盘一致高开不追后排。"
        )
        key_variables = f"两市成交 {vol_desc}，昨涨停溢价 {prem:+.2f}%，涨停 {zt_cnt} 家带动接力回暖。"
        watch_signals = [
            f"进攻姿态：围绕 {top_ind_name} 核心行业龙头与情绪前排{leader_hint}借盘中分歧低吸，远离无量杂毛。",
            "止盈纪律：普涨后必然分化淘汰，遇到缩量滞涨或放巨量长上影果断先落袋一部分，保住利润垫。",
        ]
        return stage_verdict, key_variables, watch_signals

    # 分档 4：存量结构轮动日
    stage_verdict = (
        f"指数处于存量震荡区间（涨跌比 {up_cnt}:{down_cnt}，温度 {temp}℃），量能不够支撑全面单边行情，"
        f"盘面核心是 {top_ind_name}{leader_hint} 与 {bot_ind_str} 的高低切换；打法上坚持买分歧、绝不追日内脉冲。"
    )
    key_variables = f"两市成交 {vol_desc}{etf_hint}，局部主线走强但缺增量资金全面跟进。"
    watch_signals = [
        f"选向原则：只看有资金流入、量价配合且具政策/业绩支撑的 {top_ind_name} 前排{leader_hint}，无量阴跌板块直接跳过。",
        "节奏控制：存量博弈下追高极易站山顶，没有先手就耐心看戏，等分歧回踩再找低吸点。",
    ]
    return stage_verdict, key_variables, watch_signals


def _build_counter_thesis_and_falsify(
    sh_pct: float,
    cy_pct: float,
    tot_yi: float | None,
    up_cnt: int,
    down_cnt: int,
    seal_rate: Any,
    prev_zt_prem: float | None,
    temp: int,
    top_ind_name: str,
) -> tuple[str, str]:
    """单轮反向压力测试 -> 量化认错/证伪线（纯代码零AI腔兜底，直接对应次日可核验锚点）。"""
    tot_stocks = max(1, up_cnt + down_cnt)
    up_ratio = up_cnt / tot_stocks * 100.0
    prem = float(prev_zt_prem) if prev_zt_prem is not None else 0.0
    seal_num = float(seal_rate) if isinstance(seal_rate, (int, float)) else 70.0
    up_vol = f"{round(tot_yi * 1.08, -2):,.0f}亿" if tot_yi and tot_yi >= 1000 else "昨日放量一成"
    dn_vol = f"{round(tot_yi * 0.88, -2):,.0f}亿" if tot_yi and tot_yi >= 1000 else "昨日缩量一成"

    if up_ratio <= 35.0 or sh_pct <= -0.8 or cy_pct <= -1.6:
        return (
            "反向检验：单日急杀宣泄后容易触发次日早盘资金抢修复，不能把一天普跌直接等同于中线破位。",
            f"认错线：明天两市成交额放大至 {up_vol} 以上且上涨家数拉回 3000 家上方，防守判断作废，盘面切回修复节奏。",
        )
    if seal_num < 60.0 or prem < -0.5:
        return (
            f"反向检验：高分歧日往往也是筹码换手日，只要 {top_ind_name} 核心前排次日迅速反包，分歧就会转成二次加速。",
            f"认错线：明天封板率回到 75% 以上且 {top_ind_name} 领涨延续，谨慎防退潮的判断作废。",
        )
    if up_ratio >= 65.0 and temp >= 58:
        return (
            "反向检验：普涨次日获利盘集中兑现，量能一旦跟不上，早盘一致高开很容易演变成高开低走。",
            f"认错线：明天两市成交额缩回 {dn_vol} 以下且上涨家数跌破 2000 家，进攻窗口判断作废，立刻切回防守。",
        )
    return (
        f"反向检验：存量轮动市里只要增量资金进场，{top_ind_name} 领涨叠加放量就能打破电风扇格局。",
        f"认错线：明天成交额放量站上 {up_vol} 且 {top_ind_name} 连续两日领涨，震荡轮动判断作废，按主线趋势跟踪。",
    )


def build_review_extras(
    payload: dict[str, Any],
    force: bool = False,
    persist: bool = True,
    extras_timeout_sec: float = 6.0,
) -> dict[str, Any]:
    """组装宽基 ETF 摘要、核心消息催化与对客汇报长卡结构化数据（ETF/硬防线/龙虎榜并发非阻塞）。"""
    date_str = str(payload.get("date") or "")
    indices: list[dict[str, Any]] = payload.get("indices") or []
    tot_yi = payload.get("total_turnover_yi")
    diff_yi = payload.get("turnover_diff_yi")
    diff_pct = payload.get("turnover_diff_pct")
    breadth: dict[str, Any] = payload.get("breadth") or {}
    sentiment: dict[str, Any] = payload.get("sentiment") or {}
    ind_top: list[dict[str, Any]] = payload.get("industry_top") or []
    ind_bottom: list[dict[str, Any]] = payload.get("industry_bottom") or []
    ladder: list[dict[str, Any]] = payload.get("ladder") or []

    top_ind_name_pre = str(ind_top[0]["name"]) if ind_top else "核心主线"
    zt_pre = int(breadth.get("limit_up") or 0)
    zb_pre = int(breadth.get("broken") or 0)
    broken_rate_pre = round(float(zb_pre) / max(1, zt_pre + zb_pre) * 100.0, 1)
    temp_pre = int(sentiment.get("temperature") or 50)
    prev_zt_prem_pre = breadth.get("prev_zt_premium_pct")

    def _fetch_etf() -> dict[str, Any]:
        etf_res = get_etf_flow_overview(window="3m", force=False, include_spot=False)
        if not etf_res.get("available"):
            return {
                "available": False,
                "quarantined": bool(etf_res.get("quarantined")),
                "message": str(etf_res.get("message") or ""),
            }
        stats = etf_res.get("stats") or {}
        series = etf_res.get("series") or []
        latest_diff = None
        if len(series) >= 2:
            latest_diff = round(float(series[-1]["shares_yi"]) - float(series[-2]["shares_yi"]), 2)
        return {
            "available": True,
            "quarantined": False,
            "latest_date": stats.get("latest_date"),
            "latest_shares_yi": stats.get("latest_shares_yi"),
            "latest_diff_yi": latest_diff,
            "phase_label": etf_res.get("phase_label"),
            "recovery_ratio_pct": stats.get("recovery_ratio_pct"),
            "summary_text": etf_res.get("summary_text"),
        }

    def _fetch_hard_defenses() -> dict[str, Any]:
        from .hard_defense_service import compute_next_day_hard_defenses
        return compute_next_day_hard_defenses(
            date_str=date_str,
            today_turnover_yi=tot_yi,
            sentiment_temp=temp_pre,
            broken_rate=broken_rate_pre,
            prev_lu_avg_pct=prev_zt_prem_pre,
            top_sector=top_ind_name_pre,
        )

    def _fetch_lhb() -> dict[str, Any]:
        from .lhb_service import get_daily_lhb_summary
        return get_daily_lhb_summary(date_str, force=False)

    etf_summary: dict[str, Any] = {"available": False}
    hard_defenses: dict[str, Any] = {"date": date_str, "indices": [], "volume": {}, "signposts": [], "numeric_anchors": {}}
    lhb_summary: dict[str, Any] = {"available": False, "date": date_str, "status_note": ""}

    pool = concurrent.futures.ThreadPoolExecutor(max_workers=3)
    try:
        fut_etf = pool.submit(_fetch_etf)
        fut_hd = pool.submit(_fetch_hard_defenses)
        fut_lhb = pool.submit(_fetch_lhb)
        done_futs, not_done_futs = concurrent.futures.wait(
            {fut_etf, fut_hd, fut_lhb},
            timeout=max(0.1, float(extras_timeout_sec)),
        )
        for f in not_done_futs:
            f.cancel()
        if fut_etf in done_futs:
            try:
                etf_summary = fut_etf.result()
            except Exception as e:
                log.debug("盘后汇总宽基ETF摘要跳过: %s", e)
        else:
            log.debug("盘后汇总宽基ETF摘要超时跳过 (>%gs)", extras_timeout_sec)
        if fut_hd in done_futs:
            try:
                hard_defenses = fut_hd.result()
            except Exception as e:
                log.debug("计算次日硬防线跳过: %s", e)
        else:
            log.debug("计算次日硬防线超时跳过 (>%gs)", extras_timeout_sec)
        if fut_lhb in done_futs:
            try:
                lhb_summary = fut_lhb.result()
            except Exception as e:
                log.debug("拉取龙虎榜摘要跳过: %s", e)
        else:
            log.debug("拉取龙虎榜摘要超时跳过 (>%gs)", extras_timeout_sec)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    try:
        from .signal_backtest_service import compute_sentiment_backtest_evidence

        signal_backtest = compute_sentiment_backtest_evidence(
            as_of_date=date_str,
            temperature=temp_pre,
            turnover_yi=tot_yi,
        )
    except Exception as e:
        log.debug("情绪同温层历史胜率回测计算跳过: %s", e)
        signal_backtest = {"available": False}

    from .tiger_research import research
    market_stats_ctx = {
        "research": research(payload),
        "signal_backtest": signal_backtest if signal_backtest.get("available") else None,
        "total_turnover_yi": tot_yi,
        "turnover_diff_yi": diff_yi,
        "turnover_diff_pct": diff_pct,
        "up_count": breadth.get("up"),
        "down_count": breadth.get("down"),
        "limit_up": breadth.get("limit_up"),
        "limit_down": breadth.get("limit_down"),
        "broken": breadth.get("broken"),
        "seal_rate_pct": breadth.get("seal_rate_pct"),
        "prev_zt_premium_pct": breadth.get("prev_zt_premium_pct"),
        "sentiment_temp": sentiment.get("temperature"),
        "sentiment_stage": sentiment.get("stage"),
        "etf_latest_diff_yi": etf_summary.get("latest_diff_yi") if etf_summary.get("available") else None,
    }
    # 刷新大盘数据时禁止同步阻塞 LLM 归因（节省 8~25 秒 + 零 Token 浪费）；
    # 若当日尚无归因缓存则自动后台异步补算，用户需要重算时点「重新归因盘面催化」即可。
    catalysts, catalyst_note, ai_pending = extract_market_catalysts_async(
        date_str=date_str,
        indices=indices,
        ind_top=ind_top,
        ind_bottom=ind_bottom,
        force=False,
        allow_sync_ai=False,
        market_stats=market_stats_ctx,
    )

    sh = next((x for x in indices if "上证" in str(x.get("name"))), {})
    sz = next((x for x in indices if "深证" in str(x.get("name"))), {})
    cy = next((x for x in indices if "创业板" in str(x.get("name"))), {})
    kc = next((x for x in indices if "科创50" in str(x.get("name")) or "科创" in str(x.get("name"))), {})

    vol_desc = "--"
    if tot_yi is not None:
        if diff_yi is not None and diff_pct is not None:
            sign = "+" if diff_yi >= 0 else ""
            act = "放量" if diff_yi >= 0 else "缩量"
            vol_desc = f"{tot_yi:,.1f} 亿元（较昨日{act} {sign}{diff_yi:,.1f}亿 / {sign}{diff_pct:.1f}%）"
        else:
            vol_desc = f"{tot_yi:,.1f} 亿元"

    top_ind_str = "、".join(f"{x['name']}({x.get('pct', 0):+.2f}%)" for x in ind_top[:3]) or "--"
    bot_ind_str = "、".join(f"{x['name']}({x.get('pct', 0):+.2f}%)" for x in ind_bottom[:2]) or "--"
    up_cnt = breadth.get("up", 0)
    down_cnt = breadth.get("down", 0)
    zt_cnt = breadth.get("limit_up", 0)
    dt_cnt = breadth.get("limit_down", 0)
    zb_cnt = breadth.get("broken", 0)
    seal_rate = breadth.get("seal_rate_pct", "--")
    max_board = breadth.get("max_board", 1)
    prev_zt_prem = breadth.get("prev_zt_premium_pct")
    prev_zt_red = breadth.get("prev_zt_red_rate_pct")
    promo_rate = breadth.get("promotion_rate_pct")
    prem_str = f"{prev_zt_prem:+.2f}%" if prev_zt_prem is not None else "--"
    promo_str = f"{promo_rate:.1f}%" if isinstance(promo_rate, (int, float)) else "--"
    red_str = f"{prev_zt_red:.0f}%" if isinstance(prev_zt_red, (int, float)) else "--"

    ladder_structure = payload.get("ladder_structure")
    if not isinstance(ladder_structure, dict) and ladder:
        present = {int(x.get("streak") or 0): int(x.get("total_count") or 0) for x in ladder}
        missing = [b for b in range(int(max_board or 1) - 1, 1, -1) if present.get(b, 0) == 0]
        top_cnt = present.get(int(max_board or 1), 0)
        top_desc = f"最高{max_board}板(独苗)" if top_cnt == 1 else f"最高{max_board}板({top_cnt}家)"
        s_label = (
            f"{top_desc} · {'/'.join(f'{b}板' for b in missing)}断层"
            if missing
            else (f"{top_desc} · 梯队完整" if int(max_board or 1) >= 3 else f"{top_desc} · 高度偏低")
        )
        ladder_structure = {
            "max_board": max_board,
            "top_board_count": top_cnt,
            "missing_tiers": missing,
            "has_gap": len(missing) > 0,
            "structure_label": s_label,
        }
    ladder_struct_label = (ladder_structure or {}).get("structure_label") or f"最高{max_board}板"

    ladder_summary = [
        {
            "streak": x.get("streak"),
            "label": x.get("label"),
            "total_count": x.get("total_count"),
            "stocks": [
                f"{s.get('name')}({s.get('industry') or '综合'})"
                + (f"[{s.get('board_tag')}]" if s.get("board_tag") != "10cm" else "")
                for s in (x.get("stocks") or [])[:6]
            ],
        }
        for x in ladder[:4]
    ]
    ladder_line = "；".join(
        f"{x['label']}({x['total_count']}家): {'、'.join(x['stocks'][:4])}"
        for x in ladder_summary
        if x.get("stocks")
    ) or "暂无连板数据"

    etf_line = (
        f"沪市8只核心宽基ETF合计份额 {etf_summary['latest_shares_yi']} 亿份（较前日 {etf_summary['latest_diff_yi']:+.2f} 亿份，{etf_summary['phase_label']}）"
        if etf_summary.get("available") and etf_summary.get("latest_diff_yi") is not None
        else (etf_summary.get("summary_text") if etf_summary.get("available") else "")
    )

    limit_down_stocks: list[dict[str, Any]] = payload.get("limit_down_stocks") or []
    broken_stocks: list[dict[str, Any]] = payload.get("broken_stocks") or []
    zt_sector_top: list[dict[str, Any]] = payload.get("zt_sector_top") or []
    smash_sector_top: list[dict[str, Any]] = payload.get("smash_sector_top") or []
    sector_vane: dict[str, Any] = payload.get("sector_vane") or {}

    top_leader_name = ""
    if ladder and (ladder[0].get("stocks") or []):
        top_leader_name = str(ladder[0]["stocks"][0].get("name") or "")
    elif ind_top and ind_top[0].get("leader"):
        top_leader_name = str(ind_top[0]["leader"])
    dt_leader_name = str(limit_down_stocks[0].get("name") or "") if limit_down_stocks else ""
    zb_leader_name = str(broken_stocks[0].get("name") or "") if broken_stocks else ""

    # 交投活跃度人话标签
    if tot_yi is None:
        activity_tag = "交投待定"
    elif tot_yi >= 20000:
        activity_tag = "交投极度活跃"
    elif tot_yi >= 15000:
        activity_tag = "交投活跃"
    elif tot_yi >= 10000:
        activity_tag = "交投温和"
    else:
        activity_tag = "交投清淡缩量"

    # 赚钱效应人话定性
    tot_stocks_all = max(1, int(up_cnt or 0) + int(down_cnt or 0))
    up_ratio_val = int(up_cnt or 0) / tot_stocks_all * 100.0
    prem_val = float(prev_zt_prem) if prev_zt_prem is not None else 0.0
    if up_ratio_val >= 65 and prem_val >= 1.0:
        money_tag = "赚钱效应强（普涨+高溢价）"
    elif up_ratio_val <= 35 or int(dt_cnt or 0) >= 20 or prem_val <= -1.0:
        money_tag = "亏钱效应抬头（追高易吃面）"
    else:
        money_tag = "局部结构赚钱（只认前排）"

    stage_short = str(sentiment.get("stage") or "震荡轮动").split("（")[0]
    header_summary_line = (
        f"{activity_tag} · {stage_short}（{sentiment.get('temperature', '--')}℃） · "
        f"{money_tag} · 最高{max_board}板"
        + (f"（{top_leader_name}）" if top_leader_name else "")
    )

    smash_names_str = "、".join(
        f"{x['name']}({x['pct']:+.1f}%)" if x.get("pct") is not None else x["name"]
        for x in smash_sector_top[:2]
    ) or bot_ind_str
    zt_sec_str = "、".join(
        f"{x['name']}({x['zt_count']}板)" if x.get("zt_count") else x["name"]
        for x in zt_sector_top[:2]
    ) or top_ind_str
    loss_stock_hint = (
        f"跌停代表：{', '.join(x['name'] for x in limit_down_stocks[:3])}"
        if limit_down_stocks
        else (f"炸板大面：{zb_leader_name}" if zb_leader_name else f"领跌方向：{bot_ind_str}")
    )

    key_points = [
        {
            "tag": "大盘与交投",
            "title": (
                f"上证 {sh.get('pct', 0):+.2f}% / 创业板 {cy.get('pct', 0):+.2f}% / 科创 {kc.get('pct', 0):+.2f}%"
                if sh.get("pct") is not None
                else f"两市成交 {vol_desc}"
            ),
            "hint": f"成交 {vol_desc} · {activity_tag}",
        },
        {
            "tag": "涨跌停与情绪",
            "title": f"涨 {up_cnt} / 跌 {down_cnt}，涨停 {zt_cnt} / 跌停 {dt_cnt} / 炸板 {zb_cnt}",
            "hint": f"温度 {sentiment.get('temperature', '--')}℃（{stage_short}） · 封板率 {seal_rate}%",
        },
        {
            "tag": "赚钱效应",
            "title": f"{money_tag}，昨涨停今溢价 {prem_str}（晋级率 {promo_str}）",
            "hint": f"{ladder_struct_label}" + (f" · 高度龙头：{top_leader_name}" if top_leader_name else ""),
        },
        {
            "tag": "领涨爆发",
            "title": f"主线领涨：{top_ind_str}",
            "hint": f"涨停集中：{zt_sec_str}",
        },
        {
            "tag": "领跌被砸",
            "title": f"承压被砸：{smash_names_str}",
            "hint": loss_stock_hint,
        },
        {
            "tag": "核心消息面",
            "title": (
                f"[{catalysts[0].get('tag', '催化')}] {catalysts[0]['title'][:44]}"
                if catalysts
                else "全天无单一重磅消息，盘面纯由场内资金与量价驱动"
            ),
            "hint": (
                f"对应异动：{catalysts[0].get('sector') or '大盘'} · {catalysts[0].get('reason_hint') or ''}"[:56]
                if catalysts
                else (sector_vane.get("style_label") or etf_line[:44])
            ),
        },
    ]

    top_ind_name = str(ind_top[0]["name"]) if ind_top else "核心主线"
    bot_ind_name = str(ind_bottom[0]["name"]) if ind_bottom else ""
    rule_headline = _build_rule_headline(
        sh_pct=float(sh.get("pct") or 0.0),
        cy_pct=float(cy.get("pct") or 0.0),
        tot_yi=tot_yi,
        diff_yi=diff_yi,
        up_cnt=int(up_cnt or 0),
        down_cnt=int(down_cnt or 0),
        zt_cnt=int(zt_cnt or 0),
        dt_cnt=int(dt_cnt or 0),
        seal_rate=seal_rate,
        prev_zt_prem=prev_zt_prem,
        top_ind_name=top_ind_name,
        bot_ind_name=bot_ind_name,
    )

    rule_verdict, rule_vars, rule_sigs = _build_dynamic_rule_review_verdict(
        sh_pct=float(sh.get("pct") or 0.0),
        cy_pct=float(cy.get("pct") or 0.0),
        tot_yi=tot_yi,
        diff_pct=diff_pct,
        vol_desc=vol_desc,
        up_cnt=int(up_cnt or 0),
        down_cnt=int(down_cnt or 0),
        zt_cnt=int(zt_cnt or 0),
        dt_cnt=int(dt_cnt or 0),
        zb_cnt=int(zb_cnt or 0),
        seal_rate=seal_rate,
        prev_zt_prem=prev_zt_prem,
        temp=int(sentiment.get("temperature") or 50),
        top_ind_name=top_ind_name,
        top_ind_str=top_ind_str,
        bot_ind_str=bot_ind_str,
        etf_summary=etf_summary,
        top_leader_name=top_leader_name,
        dt_leader_name=dt_leader_name,
    )

    rule_counter, rule_falsify = _build_counter_thesis_and_falsify(
        sh_pct=float(sh.get("pct") or 0.0),
        cy_pct=float(cy.get("pct") or 0.0),
        tot_yi=tot_yi,
        up_cnt=int(up_cnt or 0),
        down_cnt=int(down_cnt or 0),
        seal_rate=seal_rate,
        prev_zt_prem=prev_zt_prem,
        temp=int(sentiment.get("temperature") or 50),
        top_ind_name=top_ind_name,
    )

    # 四级盘面传导图谱（复用上方已并发拉取的 lhb_summary，0 额外等待）
    try:
        from .market_transmission_service import build_daily_transmission_graph
        broken_rate = round(float(zb_cnt or 0) / max(1, int(zt_cnt or 0) + int(zb_cnt or 0)) * 100.0, 1)
        transmission_graph = build_daily_transmission_graph(
            date_str=date_str,
            indices=indices,
            total_turnover_yi=tot_yi,
            turnover_diff_pct=diff_pct,
            breadth=breadth,
            industry_top=ind_top,
            industry_bottom=ind_bottom,
            sentiment_temp=int(sentiment.get("temperature") or 50),
            broken_rate=broken_rate,
            lhb_summary=lhb_summary,
        )
    except Exception as e:  # noqa: BLE001
        log.debug("构建盘面传导图谱跳过: %s", e)
        transmission_graph = {"date": date_str, "summary": "", "chain": []}

    saved_sc = get_saved_review_scenarios(date_str) or {}
    saved_mode = str(saved_sc.get("source_mode") or "")
    use_saved = saved_mode in ("custom", "ai") and bool(saved_sc.get("stage_verdict") or saved_sc.get("watch_signals"))
    if use_saved and saved_mode == "ai":
        ai_blob = "\n".join([
            str(saved_sc.get("stage_verdict") or ""),
            str(saved_sc.get("key_variables") or ""),
            str(saved_sc.get("counter_thesis") or ""),
            str(saved_sc.get("falsify_line") or ""),
            *[str(x) for x in (saved_sc.get("watch_signals") or [])],
        ])
        slop_chk = audit_anti_ai_slop(ai_blob)
        if not slop_chk["passed"]:
            log.info("盘后复盘 %s 旧版 AI 情景归档命中反AI腔规则 %s，自动回退干净规则基线", date_str, slop_chk["hits"])
            use_saved = False
    if use_saved:
        headline_text = str(saved_sc.get("headline") or rule_headline).strip()
        stage_verdict = str(saved_sc.get("stage_verdict") or rule_verdict).strip()
        key_variables = str(saved_sc.get("key_variables") or rule_vars).strip()
        watch_signals = [str(x).strip() for x in (saved_sc.get("watch_signals") or []) if str(x).strip()][:3] or rule_sigs
        counter_thesis = str(saved_sc.get("counter_thesis") or rule_counter).strip()
        falsify_line = str(saved_sc.get("falsify_line") or rule_falsify).strip()
    else:
        from .tiger_card import choose_headline, close_read
        headline_text = choose_headline(payload)
        stage_verdict, key_variables, watch_signals = close_read(payload, market_stats_ctx["research"])
        counter_thesis, falsify_line = "", ""
        if persist:
            record_review_scenarios(
                trade_date=date_str,
                total_turnover_yi=tot_yi,
                sh_pct=sh.get("pct"),
                headline=headline_text,
                stage_verdict=stage_verdict,
                key_variables=key_variables,
                watch_signals=watch_signals,
                source_mode="rule",
                top_sector=top_ind_name,
                counter_thesis=counter_thesis,
                falsify_line=falsify_line,
                hard_defenses=hard_defenses,
            )

    fact_trace = build_review_fact_trace({
        **payload,
        "ladder_structure": ladder_structure,
    })

    wechat_lines = [
        f"【盘后大盘复盘｜{date_str}】{headline_text}",
        f"▶ 当前盘面定调：{stage_verdict}",
        f"▶ 核心变量：{key_variables}",
        "▶ 应对与执行姿态：\n" + "\n".join(f"   • {s}" for s in watch_signals),
        f"1. 指数与量能：上证 {sh.get('pct', 0):+.2f}%（{sh.get('price', '--')}），深成 {sz.get('pct', 0):+.2f}%，创业板 {cy.get('pct', 0):+.2f}%，科创50 {kc.get('pct', 0):+.2f}%；两市成交 {vol_desc}（{activity_tag}）。",
        f"2. 情绪与赚钱效应：涨 {up_cnt} / 跌 {down_cnt}，涨停 {zt_cnt} / 跌停 {dt_cnt} / 炸板 {zb_cnt}（封板率 {seal_rate}%），昨涨停今溢价 {prem_str}（红盘率 {red_str} / 晋级率 {promo_str}），情绪温度 {sentiment.get('temperature', '--')}℃。",
        f"3. 涨停连板阶梯（{ladder_struct_label}）：{ladder_line}。",
        f"4. 板块风向标：领涨 {top_ind_str}；被砸 {smash_names_str}" + (f"；{sector_vane['style_label']}" if sector_vane.get("style_label") else "") + "。",
    ]
    next_idx = 5
    if limit_down_stocks:
        dt_str = "、".join(f"{x['name']}({x['industry']})" for x in limit_down_stocks[:6])
        wechat_lines.append(f"{next_idx}. 跌停亏钱核心：{dt_str}。")
        next_idx += 1
    if catalysts:
        wechat_lines.append(f"{next_idx}. 盘面核心催化：" + "；".join(f"[{c['sector']}] {c['title']}" for c in catalysts[:3]))
        next_idx += 1
    if etf_summary.get("available") and etf_line:
        wechat_lines.append(f"{next_idx}. 宽基ETF资金：{etf_line}。")
    wechat_lines.append(f"（{HUMAN_COMPLIANCE_FOOTER}）")

    from .compliance_guard import build_review_card_hero

    card_hero = build_review_card_hero(
        indices=[sh] if sh else [],
        total_turnover_yi=tot_yi,
        turnover_diff_yi=diff_yi,
        up_count=int(up_cnt or 0),
        down_count=int(down_cnt or 0),
        limit_up_count=int(zt_cnt or 0),
    )

    return {
        "etf_flow_summary": etf_summary,
        "lhb_summary": lhb_summary,
        "hard_defenses": hard_defenses,
        "signal_backtest": signal_backtest,
        "transmission_graph": transmission_graph,
        "news_catalysts": catalysts,
        "catalyst_note": catalyst_note,
        "ai_pending": ai_pending,
        "ladder_structure": ladder_structure,
        "fact_trace": fact_trace,
        "counter_thesis": counter_thesis,
        "falsify_line": falsify_line,
        "card_hero": card_hero,
        "client_card": {
            "headline": headline_text,
            "header_summary_line": header_summary_line,
            "subtitle": header_summary_line,
            "card_hero": card_hero,
            "key_points": key_points,
            "ladder_summary": ladder_summary,
            "ladder_structure": ladder_structure,
            "limit_down_stocks": limit_down_stocks[:10],
            "broken_stocks": broken_stocks[:8],
            "zt_sector_top": zt_sector_top,
            "smash_sector_top": smash_sector_top,
            "sector_vane": sector_vane,
            "fact_trace": fact_trace,
            "money_effect": {
                "up": up_cnt,
                "down": down_cnt,
                "limit_up": zt_cnt,
                "limit_down": dt_cnt,
                "broken": zb_cnt,
                "seal_rate_pct": seal_rate,
                "max_board": max_board,
                "prev_zt_premium_pct": prev_zt_prem,
                "prev_zt_red_rate_pct": prev_zt_red,
                "promotion_rate_pct": promo_rate,
                "temperature": sentiment.get("temperature"),
                "stage": sentiment.get("stage"),
                "activity_tag": activity_tag,
                "money_tag": money_tag,
            },
            "stage_verdict": stage_verdict,
            "key_variables": key_variables,
            "watch_signals": watch_signals,
            "counter_thesis": counter_thesis,
            "falsify_line": falsify_line,
            "wechat_text": "\n".join(wechat_lines),
            "compliance_footer": HUMAN_COMPLIANCE_FOOTER,
        },
    }
