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


def _build_rule_headline(*, diff_yi, up_cnt, down_cnt, top_ind_name, bot_ind_name, **metrics):
    volume = "量能持平" if diff_yi == 0 else "量能待核" if diff_yi is None else "放量" if diff_yi > 0 else "缩量"
    if up_cnt > down_cnt:
        return f"{volume}，上涨家数占优，{top_ind_name or '强势行业'}领涨"
    if down_cnt > up_cnt:
        return f"{volume}，下跌家数占优，{bot_ind_name or '弱势行业'}承压"
    return f"{volume}，涨跌家数持平，板块分化"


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
    """按当日真实收盘市况生成黄金三段式（收盘阶段定调 + 核心变量 + 次日关键观察信号），彻底告别绿黄红三态两头堵。"""
    tot_stocks = max(1, up_cnt + down_cnt)
    up_ratio = up_cnt / tot_stocks * 100.0
    vd = float(diff_pct) if diff_pct is not None else 0.0
    prem = float(prev_zt_prem) if prev_zt_prem is not None else 0.0
    tot_ref = f"{tot_yi:.0f}亿" if tot_yi else "今日量能"
    etf_diff = etf_summary.get("latest_diff_yi") if etf_summary.get("available") else None
    etf_hint = f"，宽基ETF单日份额{etf_diff:+.2f}亿份" if etf_diff is not None else ""

    if top_leader_name:
        top_ind_str += f"（{top_leader_name}）"
    if dt_leader_name:
        bot_ind_str += f"（{dt_leader_name}）"

    # 分档 1：普跌调整日
    if up_ratio <= 35.0 or sh_pct <= -0.8 or cy_pct <= -1.6:
        vol_nature = "放量砸盘宣泄" if vd >= 6.0 else "还没跌出恐慌盘出清和极致缩量"
        stage_verdict = (
            f"今天不是良性回调，而是普跌寻底（上涨占比只有 {up_ratio:.0f}%，温度降到 {temp}℃），"
            f"盘面{vol_nature}，短期以防守为主，先别急着左侧伸手接飞刀。"
        )
        key_variables = f"全天成交 {vol_desc}{etf_hint}，{bot_ind_str} 领跌砸盘，跌停 {dt_cnt} 家。"
        watch_signals = [
            f"承接锚点：明天早盘先看惯性下杀后，宽基 ETF 或 {top_ind_name} 能不能带量把上涨家数拉回 2500 家以上；单边普跌没行情的板块直接跳过。",
            "应对思路：连续回调后的低位不情绪化越跌越减，真要调仓等反抽阳线顺势做减法；单根反抽阳线也不急着追高加回，先看持续放量能否扭转趋势。",
        ]
        return stage_verdict, key_variables, watch_signals

    # 分档 2：短线高分歧 / 冲高兑现日
    seal_num = float(seal_rate) if isinstance(seal_rate, (int, float)) else 70.0
    if seal_num < 60.0 or prem < -0.5 or (vd >= 10.0 and up_ratio < 50.0):
        stage_verdict = (
            f"今天表面热闹、实则分歧加大（封板率 {seal_rate}%、昨涨停溢价 {prem:+.2f}%），"
            "高位获利盘正在借拉升兑现，节奏上只做去弱留强，管住追高的手。"
        )
        key_variables = f"两市成交 {vol_desc}，资金在 {top_ind_str} 和 {bot_ind_str} 之间剧烈高低切。"
        watch_signals = [
            f"承接锚点：明天盯紧成交额能不能稳在 {tot_ref} 附近、{top_ind_name} 前排核心能不能弱转强，防今天炸板股开盘直接按跌停。",
            "应对思路：后排跟风脉冲趁冲高先兑现，只看有真实政策或订单催化的核心前排承接。",
        ]
        return stage_verdict, key_variables, watch_signals

    # 分档 3：放量普涨进攻日
    if up_ratio >= 65.0 and temp >= 58:
        stage_verdict = (
            f"今天放量普涨（上涨占比 {up_ratio:.0f}%，温度升到 {temp}℃），做多窗口已经打开，"
            "主线核心底仓拿稳不动，明天早盘一致高开时别去追后排。"
        )
        key_variables = f"两市成交 {vol_desc}，昨涨停溢价 {prem:+.2f}%，资金合力集中在 {top_ind_str}。"
        watch_signals = [
            f"接力锚点：普涨次日必有淘汰赛，明天看成交额能不能稳在 {tot_ref} 上方温和换手，以及 {top_ind_name} 连板晋级成色。",
            "应对思路：借明天盘中正常分歧低吸主线前排，遇到缩量滞涨或放巨量长上影果断先落袋一部分。",
        ]
        return stage_verdict, key_variables, watch_signals

    # 分档 4：存量结构轮动日
    stage_verdict = (
        f"今天不是趋势单边市，而是存量电风扇轮动（涨跌比 {up_cnt}:{down_cnt}，温度 {temp}℃），"
        "指数上下空间都有限，打法上坚持买分歧、不追日内一致拉升。"
    )
    key_variables = f"两市成交 {vol_desc}{etf_hint}，{top_ind_str} 局部走强，{bot_ind_str} 拖累盘面。"
    watch_signals = [
        f"破局锚点：明天盯紧成交额能不能较 {tot_ref} 放大一成以上，同时看今天领涨的 {top_ind_name} 能不能打破一日游。",
        "应对思路：底仓只留业绩扎实或逆势抗跌的方向，机动仓沿着政策与产业节点分歧低吸，绝不追日内脉冲高点；弱势无量板块先放一边。",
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
            return etf_res
        stats = etf_res.get("stats") or {}
        series = etf_res.get("series") or []
        latest_diff = None
        if len(series) >= 2:
            latest_diff = round(float(series[-1]["shares_yi"]) - float(series[-2]["shares_yi"]), 2)
        return {
            "available": True,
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

    market_stats_ctx = {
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
        else (etf_summary.get("summary_text") or "宽基 ETF 日频份额将在上交所收盘披露后自动更新")
    )

    headline = _build_rule_headline(
        diff_yi=diff_yi, up_cnt=up_cnt, down_cnt=down_cnt,
        top_ind_name=ind_top[0]["name"] if ind_top else "",
        bot_ind_name=ind_bottom[0]["name"] if ind_bottom else "",
    )
    key_points = [
        {
            "tag": "大盘与交投",
            "title": f"上证 {sh.get('pct', 0):+.2f}% / 创业板 {cy.get('pct', 0):+.2f}%，两市成交 {vol_desc}" if sh.get("pct") is not None else f"两市成交 {vol_desc}",
            "hint": f"情绪温度 {sentiment.get('temperature', '--')}℃，{sentiment.get('stage', '常规震荡')}",
        },
        {"tag": "涨跌停与情绪", "title": f"涨停 {zt_cnt} / 跌停 {dt_cnt} / 炸板 {zb_cnt}",
         "hint": f"封板率 {seal_rate}% · {ladder_struct_label}"},
        {"tag": "赚钱效应", "title": f"涨 {up_cnt} / 跌 {down_cnt}",
         "hint": f"昨涨停今溢价 {prem_str}（晋级率 {promo_str}）"},
        {"tag": "领涨爆发", "title": top_ind_str, "hint": (payload.get("sector_vane") or {}).get("style_label", "")},
        {"tag": "领跌被砸", "title": bot_ind_str, "hint": etf_line},
        {"tag": "核心消息面", "title": catalysts[0]["title"] if catalysts else "暂无已核实催化",
         "hint": catalysts[0].get("source", "") if catalysts else ""},
    ]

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
        top_ind_name=str(ind_top[0]["name"]) if ind_top else "核心主线",
        top_ind_str=top_ind_str,
        bot_ind_str=bot_ind_str,
        etf_summary=etf_summary,
    )

    top_ind_name = str(ind_top[0]["name"]) if ind_top else "核心主线"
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
        stage_verdict = str(saved_sc.get("stage_verdict") or rule_verdict).strip()
        key_variables = str(saved_sc.get("key_variables") or rule_vars).strip()
        watch_signals = [str(x).strip() for x in (saved_sc.get("watch_signals") or []) if str(x).strip()][:3] or rule_sigs
        counter_thesis = str(saved_sc.get("counter_thesis") or rule_counter).strip()
        falsify_line = str(saved_sc.get("falsify_line") or rule_falsify).strip()
    else:
        stage_verdict, key_variables, watch_signals = rule_verdict, rule_vars, rule_sigs
        counter_thesis, falsify_line = rule_counter, rule_falsify
        if persist:
            record_review_scenarios(
                trade_date=date_str,
                total_turnover_yi=tot_yi,
                sh_pct=sh.get("pct"),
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
        f"【盘后大盘复盘｜{date_str}】",
        f"1. 指数与量能：上证 {sh.get('pct', 0):+.2f}%（{sh.get('price', '--')}），深成 {sz.get('pct', 0):+.2f}%，创业板 {cy.get('pct', 0):+.2f}%，科创50 {kc.get('pct', 0):+.2f}%；两市成交 {vol_desc}。",
        f"2. 情绪与赚钱效应：涨 {up_cnt} / 跌 {down_cnt}，涨停 {zt_cnt} / 跌停 {dt_cnt} / 炸板 {zb_cnt}（封板率 {seal_rate}%），昨涨停今溢价 {prem_str}（红盘率 {red_str} / 晋级率 {promo_str}），情绪温度 {sentiment.get('temperature', '--')}℃。",
        f"3. 涨停连板阶梯（{ladder_struct_label}）：{ladder_line}。",
        f"4. 领涨主线：{top_ind_str}；回调方向：{bot_ind_str}。",
        f"5. 宽基ETF资金：{etf_line}。",
    ]
    next_idx = 6
    if lhb_summary.get("available") and lhb_summary.get("conclusion"):
        wechat_lines.append(f"{next_idx}. 龙虎榜主力动向：{lhb_summary['conclusion']}")
        next_idx += 1
    if catalysts:
        wechat_lines.append(f"{next_idx}. 市场消息催化：" + "；".join(f"[{c['source']}] {c['title']}" for c in catalysts[:3]))
        next_idx += 1
    if transmission_graph.get("summary"):
        wechat_lines.append(f"{next_idx}. 盘面传导脉络：{transmission_graph['summary']}")
        next_idx += 1
    wechat_lines.append(f"{next_idx}. 当前盘面定调：{stage_verdict}")
    wechat_lines.append(f"{next_idx + 1}. 核心变量：{key_variables}")
    wechat_lines.append(
        f"{next_idx + 2}. 应对与执行姿态：\n"
        + "\n".join(f"   • {s}" for s in watch_signals)
    )
    if hard_defenses.get("signposts"):
        hd_txt = "；".join(f"{x['axis']}：{x['trigger']}" for x in hard_defenses["signposts"][:2])
        wechat_lines.append(f"{next_idx + 3}. 次日硬防线：{hd_txt}")
        next_idx += 1
    if falsify_line:
        wechat_lines.append(f"{next_idx + 3}. {falsify_line}")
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
            "headline": headline,
            "header_summary_line": f"两市成交 {vol_desc} · 上涨 {up_cnt} 家 · 下跌 {down_cnt} 家",
            "sector_vane": payload.get("sector_vane") or {},
            "limit_down_stocks": payload.get("limit_down_stocks") or [],
            "broken_stocks": payload.get("broken_stocks") or [],
            "zt_sector_top": payload.get("zt_sector_top") or [],
            "smash_sector_top": payload.get("smash_sector_top") or [],
            "subtitle": "大盘复盘 · 赚钱效应 · 阶段定调与次日关键观察",
            "card_hero": card_hero,
            "key_points": key_points,
            "ladder_summary": ladder_summary,
            "ladder_structure": ladder_structure,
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
