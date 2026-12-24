"""知行合一 · 公开模拟盘服务：
- 数据源专一：全部实时行情与基准指数均来自 akshare_source.source（腾讯极速同一套口径），绝不混拼平台；
- 交易规则仿真：A 股 100 股整数倍、T+1 可用股数刷新、真实佣金（万2.5最低5元）与印花税（卖出千0.5，ETF 免印花税）；
- 知行合一闭环：每笔买卖强制关联调仓理由，自动核算浮动盈亏、累计收益、沪深300基准对照、超额收益(Alpha)、最大回撤与胜率，并生成可复制的对客实盘汇报文案。
"""
from __future__ import annotations

from .fact_guard import require_numeric_grounding

import logging
import re
from datetime import datetime
from typing import Any

from sqlalchemy import asc, desc, select

from ..datasource.akshare_source import is_etf_code, source
from . import market_facts
from ..db import InvestmentThesis, SessionLocal, SimAccount, SimNavHistory, SimPosition, SimTrade
from .utils import clean_json

log = logging.getLogger(__name__)

COMMISSION_RATE = 0.00025  # 万2.5 佣金
MIN_COMMISSION = 5.0       # 最低 5 元
STAMP_DUTY_RATE = 0.0005   # 卖出千分之0.5 印花税（ETF 免）


def _normalize_code(raw: str) -> str:
    txt = str(raw or "").strip().upper()
    m = re.search(r"(\d{6})", txt)
    if not m:
        raise ValueError(f"无法识别的 6 位 A 股/ETF 代码：{raw}")
    return m.group(1)


def _calc_fee(code: str, side: str, amount: float) -> float:
    comm = max(MIN_COMMISSION, round(amount * COMMISSION_RATE, 2))
    stamp = 0.0
    if side == "SELL" and not is_etf_code(code):
        stamp = round(amount * STAMP_DUTY_RATE, 2)
    return round(comm + stamp, 2)


def _get_or_create_default_account(s: Any) -> SimAccount:
    acc = s.execute(select(SimAccount).order_by(asc(SimAccount.id)).limit(1)).scalar_one_or_none()
    if acc is None:
        acc = SimAccount(
            name="知行合一 · 公开模拟盘",
            philosophy="高股息红利打底 + 景气成长波段轮动，严格执行看错修正线",
            initial_cash=1000000.0,
            cash=1000000.0,
            benchmark_code="000300",
        )
        s.add(acc)
        s.commit()
        s.refresh(acc)
    return acc


def _refresh_t1_if_needed(s: Any, acc: SimAccount, today_str: str) -> None:
    """若当前日期已跨过上次刷新日，则将所有持仓可用股数解冻为总持仓股数（A 股 T+1）。"""
    if (acc.last_t1_refresh_date or "") >= today_str:
        return
    positions = s.execute(select(SimPosition).where(SimPosition.account_id == acc.id)).scalars().all()
    for pos in positions:
        pos.available_shares = int(pos.shares or 0)
    acc.last_t1_refresh_date = today_str
    s.commit()


def _fetch_live_quotes(codes: list[str]) -> dict[str, dict[str, Any]]:
    if not codes:
        return {}
    try:
        df = source.spot_quotes(codes)
        if df is None or df.empty:
            return {}
        out: dict[str, dict[str, Any]] = {}
        for _, r in df.iterrows():
            c = str(r.get("code") or "").zfill(6)
            out[c] = {
                "code": c,
                "name": str(r.get("name") or c).strip(),
                "price": float(r["price"]) if r.get("price") is not None else None,
                "pre_close": float(r["pre_close"]) if r.get("pre_close") is not None else None,
                "pct": float(r["pct"]) if r.get("pct") is not None else None,
            }
        return out
    except Exception as e:
        log.warning("模拟盘实时行情获取异常: %s", e)
        return {}


def _fetch_benchmark_point(benchmark_code: str = "000300") -> tuple[float | None, float | None]:
    """从统一指数接口获取基准指数当前点位与当日涨跌幅。"""
    try:
        df = market_facts.Fact("index_spot").live()
        if df is not None and not df.empty:
            hit = df[df["code"].astype(str) == str(benchmark_code).zfill(6)]
            if not hit.empty:
                r = hit.iloc[0]
                px = float(r["price"]) if r.get("price") is not None else None
                pct = float(r["pct"]) if r.get("pct") is not None else None
                return px, pct
    except Exception as e:
        log.warning("模拟盘基准指数获取异常: %s", e)
    return None, None


def _compute_max_drawdown(nav_list: list[float]) -> float:
    if len(nav_list) < 2:
        return 0.0
    peak = nav_list[0]
    max_dd = 0.0
    for v in nav_list:
        if v > peak:
            peak = v
        if peak > 0:
            dd = (v - peak) / peak * 100.0
            if dd < max_dd:
                max_dd = dd
    return round(max_dd, 2)


def _upsert_today_nav(
    s: Any,
    acc: SimAccount,
    today_str: str,
    total_assets: float,
    market_value: float,
    bench_px: float | None,
) -> None:
    init_cash = float(acc.initial_cash or 1000000.0)
    nav = round(total_assets / init_cash, 4) if init_cash > 0 else 1.0
    cum_pct = round((nav - 1.0) * 100.0, 2)
    pos_pct = round((market_value / total_assets * 100.0) if total_assets > 0 else 0.0, 1)

    if bench_px and not acc.benchmark_start_nav:
        acc.benchmark_start_nav = bench_px
        s.commit()

    bench_pct = 0.0
    if bench_px and acc.benchmark_start_nav and acc.benchmark_start_nav > 0:
        bench_pct = round((bench_px - acc.benchmark_start_nav) / acc.benchmark_start_nav * 100.0, 2)
    alpha_pct = round(cum_pct - bench_pct, 2)

    prev_row = s.execute(
        select(SimNavHistory)
        .where(SimNavHistory.account_id == acc.id, SimNavHistory.nav_date < today_str)
        .order_by(desc(SimNavHistory.nav_date))
        .limit(1)
    ).scalar_one_or_none()
    daily_pct = 0.0
    if prev_row and prev_row.nav and prev_row.nav > 0:
        daily_pct = round((nav - prev_row.nav) / prev_row.nav * 100.0, 2)

    cur_row = s.execute(
        select(SimNavHistory).where(SimNavHistory.account_id == acc.id, SimNavHistory.nav_date == today_str)
    ).scalar_one_or_none()
    if cur_row is None:
        cur_row = SimNavHistory(
            account_id=acc.id,
            nav_date=today_str,
            total_assets=round(total_assets, 2),
            cash=round(float(acc.cash or 0.0), 2),
            market_value=round(market_value, 2),
            nav=nav,
            daily_pct=daily_pct,
            cum_pct=cum_pct,
            benchmark_pct=bench_pct,
            alpha_pct=alpha_pct,
            position_pct=pos_pct,
        )
        s.add(cur_row)
    else:
        cur_row.total_assets = round(total_assets, 2)
        cur_row.cash = round(float(acc.cash or 0.0), 2)
        cur_row.market_value = round(market_value, 2)
        cur_row.nav = nav
        cur_row.daily_pct = daily_pct
        cur_row.cum_pct = cum_pct
        cur_row.benchmark_pct = bench_pct
        cur_row.alpha_pct = alpha_pct
        cur_row.position_pct = pos_pct
    s.commit()


def get_portfolio_dashboard() -> dict[str, Any]:
    """获取知行合一模拟盘完整看板数据（自动 T+1 解冻、实时估值与净值快照）。"""
    today_str = datetime.now().strftime("%Y-%m-%d")
    with SessionLocal() as s:
        acc = _get_or_create_default_account(s)
        _refresh_t1_if_needed(s, acc, today_str)

        positions = s.execute(
            select(SimPosition)
            .where(SimPosition.account_id == acc.id, SimPosition.shares > 0)
            .order_by(desc(SimPosition.shares))
        ).scalars().all()

        codes = [p.code for p in positions]
        quotes = _fetch_live_quotes(codes)
        bench_px, bench_day_pct = _fetch_benchmark_point(acc.benchmark_code or "000300")

        thesis_map: dict[str, InvestmentThesis] = {}
        if codes:
            t_rows = s.execute(
                select(InvestmentThesis).where(InvestmentThesis.user_id == 1, InvestmentThesis.code.in_(codes))
            ).scalars().all()
            thesis_map = {str(r.code).zfill(6): r for r in t_rows}

        pos_list: list[dict[str, Any]] = []
        total_mv = 0.0
        total_cost_val = 0.0
        today_float_pnl = 0.0

        for p in positions:
            q = quotes.get(p.code, {})
            cur_px = q.get("price") or float(p.avg_cost or 0.0)
            pre_close = q.get("pre_close") or cur_px
            mv = round(cur_px * p.shares, 2)
            cost_val = round(float(p.avg_cost or 0.0) * p.shares, 2)
            pnl = round(mv - cost_val, 2)
            pnl_pct = round((pnl / cost_val * 100.0) if cost_val > 0 else 0.0, 2)
            day_pnl = round((cur_px - pre_close) * p.shares, 2)

            total_mv += mv
            total_cost_val += cost_val
            today_float_pnl += day_pnl

            t_row = thesis_map.get(str(p.code).zfill(6))
            t_status = "none"
            f_px = round(float(t_row.falsify_price), 2) if (t_row and t_row.falsify_price is not None) else None
            tgt_px = round(float(t_row.target_price), 2) if (t_row and t_row.target_price is not None) else None
            if t_row is not None:
                t_status = "tracking"
                if f_px is not None and cur_px > 0 and cur_px <= f_px:
                    t_status = "falsify_triggered"
                elif tgt_px is not None and cur_px > 0 and cur_px >= tgt_px:
                    t_status = "target_reached"

            pos_list.append({
                "id": p.id,
                "code": p.code,
                "name": q.get("name") or p.name or p.code,
                "is_etf": is_etf_code(p.code),
                "shares": int(p.shares),
                "available_shares": int(p.available_shares or 0),
                "avg_cost": round(float(p.avg_cost or 0.0), 3),
                "price": round(cur_px, 3),
                "day_pct": q.get("pct"),
                "market_value": mv,
                "pnl": pnl,
                "pnl_pct": pnl_pct,
                "day_pnl": day_pnl,
                "weight_pct": 0.0,  # below
                "thesis": p.thesis or "",
                "falsify_price": f_px,
                "target_price": tgt_px,
                "falsify_triggers": (t_row.falsify_triggers or "") if t_row else "",
                "verify_signposts": (t_row.verify_signposts or "") if t_row else "",
                "thesis_status": t_status,
            })

        cash = round(float(acc.cash or 0.0), 2)
        total_assets = round(cash + total_mv, 2)
        for item in pos_list:
            item["weight_pct"] = round((item["market_value"] / total_assets * 100.0) if total_assets > 0 else 0.0, 1)
        pos_list.sort(key=lambda x: x["market_value"], reverse=True)

        _upsert_today_nav(s, acc, today_str, total_assets, total_mv, bench_px)

        nav_rows = s.execute(
            select(SimNavHistory)
            .where(SimNavHistory.account_id == acc.id)
            .order_by(asc(SimNavHistory.nav_date))
            .limit(365)
        ).scalars().all()

        trades = s.execute(
            select(SimTrade)
            .where(SimTrade.account_id == acc.id)
            .order_by(desc(SimTrade.id))
            .limit(100)
        ).scalars().all()

        sell_trades = [t for t in trades if t.side == "SELL" and t.realized_pnl is not None]
        win_count = sum(1 for t in sell_trades if (t.realized_pnl or 0) > 0)
        win_rate = round((win_count / len(sell_trades) * 100.0), 1) if sell_trades else None
        realized_total = round(sum(float(t.realized_pnl or 0.0) for t in sell_trades), 2)
        total_fees = round(sum(float(t.fee or 0.0) for t in trades), 2)

        init_cash = float(acc.initial_cash or 1000000.0)
        cum_pnl = round(total_assets - init_cash, 2)
        cum_pct = round((cum_pnl / init_cash * 100.0) if init_cash > 0 else 0.0, 2)
        pos_pct = round((total_mv / total_assets * 100.0) if total_assets > 0 else 0.0, 1)

        latest_nav_row = nav_rows[-1] if nav_rows else None
        bench_pct = float(latest_nav_row.benchmark_pct) if latest_nav_row else 0.0
        alpha_pct = round(cum_pct - bench_pct, 2)
        max_dd = _compute_max_drawdown([float(r.nav) for r in nav_rows])

        nav_curve = [
            {
                "date": r.nav_date,
                "nav": r.nav,
                "total_assets": r.total_assets,
                "cum_pct": r.cum_pct,
                "benchmark_pct": r.benchmark_pct,
                "alpha_pct": r.alpha_pct,
                "position_pct": r.position_pct,
            }
            for r in nav_rows
        ]

        trade_list = [
            {
                "id": t.id,
                "trade_date": t.trade_date,
                "executed_at": t.executed_at.strftime("%Y-%m-%d %H:%M") if t.executed_at else t.trade_date,
                "code": t.code,
                "name": t.name,
                "side": t.side,
                "price": round(float(t.price), 3),
                "shares": int(t.shares),
                "amount": round(float(t.amount), 2),
                "fee": round(float(t.fee or 0.0), 2),
                "realized_pnl": round(float(t.realized_pnl), 2) if t.realized_pnl is not None else None,
                "reason": t.reason or "",
                "review_ref": t.review_ref or "",
            }
            for t in trades
        ]

        # 对客实盘汇报简报（一键复制发微信）
        top_pos_str = "、".join(
            f"{'代码 ' if x['name'] == x['code'] else ''}{x['name']}({x['weight_pct']}%)"
            for x in pos_list[:4]
        ) or "空仓观望"
        recent_t = trade_list[0] if trade_list else None
        recent_str = (
            f"最近调仓：{recent_t['trade_date']} {'买入' if recent_t['side'] == 'BUY' else '卖出'} "
            f"{recent_t['name']}({recent_t['code']}) {recent_t['shares']}股 @ {recent_t['price']}元"
            + (f"（理由：{recent_t['reason']}）" if recent_t["reason"] else "")
            if recent_t
            else "暂无调仓记录"
        )
        wechat_report = (
            f"【{acc.name} · 实盘跟踪汇报】\n"
            f"📅 截至 {today_str}\n"
            f"📊 累计收益：{cum_pct:+.2f}%（同期沪深300 {bench_pct:+.2f}%，超额 {alpha_pct:+.2f}%）\n"
            f"💼 当前仓位：{pos_pct}%（持仓：{top_pos_str}）\n"
            f"📝 {recent_str}\n"
            f"🎯 核心思路：{acc.philosophy}\n"
            f"（模拟盘坚持公开透明记录，知行合一，盈亏同源，仅供投研交流参考）"
        )

        trade_codes = _trade_codes(s, acc.id)
        require_numeric_grounding(wechat_report, {
            "trade_codes": trade_codes,
            "cum_pct": cum_pct, "benchmark_pct": bench_pct, "alpha_pct": alpha_pct, "position_pct": pos_pct,
            "positions": pos_list, "trades": [{k: v for k, v in trade.items() if k != "reason"} for trade in trade_list],
        })
        return clean_json({
            "account": {
                "id": acc.id,
                "name": acc.name,
                "philosophy": acc.philosophy,
                "initial_cash": init_cash,
                "cash": cash,
                "market_value": round(total_mv, 2),
                "total_assets": total_assets,
                "nav": round(total_assets / init_cash, 4) if init_cash > 0 else 1.0,
                "cum_pnl": cum_pnl,
                "cum_pct": cum_pct,
                "today_float_pnl": round(today_float_pnl, 2),
                "position_pct": pos_pct,
                "benchmark_code": acc.benchmark_code or "000300",
                "benchmark_price": bench_px,
                "benchmark_day_pct": bench_day_pct,
                "benchmark_pct": bench_pct,
                "alpha_pct": alpha_pct,
                "max_drawdown_pct": max_dd,
                "win_rate_pct": win_rate,
                "closed_trades": len(sell_trades),
                "realized_pnl": realized_total,
                "total_fees": total_fees,
            },
            "positions": pos_list,
            "trades": trade_list,
            "trade_codes": trade_codes,
            "nav_curve": nav_curve,
            "wechat_report": wechat_report,
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })


def lookup_security_quote(raw_code: str) -> dict[str, Any]:
    """查询单个标的实时价格与名称（供模拟盘下单前自动回填价格）。"""
    code = _normalize_code(raw_code)
    quotes = _fetch_live_quotes([code])
    q = quotes.get(code)
    if not q or not q.get("price"):
        raise ValueError(f"未查到 {code} 的有效行情，请核对 6 位代码")
    return q


def _trade_codes(s: Any, account_id: int) -> list[str]:
    """交易流水展示只取最近 100 笔，代码出处可追溯到同一账户的全部交割单。"""
    return list(s.scalars(select(SimTrade.code).where(SimTrade.account_id == account_id).distinct()))


def _validate_account_copy(s: Any, acc: SimAccount, pending_code: str = "") -> None:
    held = s.scalars(
        select(SimPosition.code).where(SimPosition.account_id == acc.id, SimPosition.shares > 0)
    ).all()
    require_numeric_grounding(
        {"account": acc.name, "philosophy": acc.philosophy},
        {"held_codes": held, "trade_codes": _trade_codes(s, acc.id), "pending_code": pending_code},
    )


def execute_sim_trade(payload: dict[str, Any]) -> dict[str, Any]:
    """执行模拟买入或卖出（100 股整数倍 + T+1 + 真实手续费 + 调仓理由）。"""
    side = str(payload.get("side") or "BUY").strip().upper()
    if side not in ("BUY", "SELL"):
        raise ValueError("交易方向仅支持 BUY（买入）或 SELL（卖出）")

    code = _normalize_code(str(payload.get("code") or ""))
    shares = int(payload.get("shares") or 0)
    if shares <= 0 or shares % 100 != 0:
        raise ValueError("委托数量必须为 100 股（1手）的正整数倍")

    reason = str(payload.get("reason") or "").strip()
    if not reason:
        raise ValueError("请填写本次调仓理由（知行合一要求每笔操作有据可查）")

    raw_price = payload.get("price")
    quotes = _fetch_live_quotes([code])
    q = quotes.get(code, {})
    price = float(raw_price) if (raw_price is not None and str(raw_price).strip() != "" and float(raw_price) > 0) else q.get("price")
    if not price or price <= 0:
        raise ValueError(f"无法获取 {code} 有效成交价，请手动填写委托价格")
    price = round(float(price), 3)
    sec_name = str(payload.get("name") or q.get("name") or code).strip()

    today_str = datetime.now().strftime("%Y-%m-%d")
    amount = round(price * shares, 2)
    fee = _calc_fee(code, side, amount)
    require_numeric_grounding(
        {"name": sec_name, "reason": reason},
        {"code": code, "price": price, "shares": shares, "amount": amount},
    )

    with SessionLocal() as s:
        acc = _get_or_create_default_account(s)
        _validate_account_copy(s, acc, code)
        _refresh_t1_if_needed(s, acc, today_str)

        pos = s.execute(
            select(SimPosition).where(SimPosition.account_id == acc.id, SimPosition.code == code)
        ).scalar_one_or_none()

        realized_pnl: float | None = None
        if side == "BUY":
            total_out = round(amount + fee, 2)
            if float(acc.cash or 0.0) < total_out:
                raise ValueError(f"可用现金不足：需 ¥{total_out:,.2f}（含手续费 ¥{fee:.2f}），当前可用 ¥{float(acc.cash or 0):,.2f}")
            acc.cash = round(float(acc.cash) - total_out, 2)
            if pos is None:
                avg_cost = round((amount + fee) / shares, 4)
                pos = SimPosition(
                    account_id=acc.id,
                    code=code,
                    name=sec_name,
                    shares=shares,
                    available_shares=0,  # A股 T+1 当日买入不可卖
                    avg_cost=avg_cost,
                    thesis=reason,
                )
                s.add(pos)
            else:
                old_cost_total = float(pos.avg_cost or 0.0) * int(pos.shares or 0)
                new_shares = int(pos.shares or 0) + shares
                pos.avg_cost = round((old_cost_total + amount + fee) / new_shares, 4)
                pos.shares = new_shares
                pos.name = sec_name or pos.name
                if reason:
                    pos.thesis = reason
        else:
            if pos is None or int(pos.shares or 0) <= 0:
                raise ValueError(f"当前未持有 {sec_name}({code})")
            avail = int(pos.available_shares or 0)
            if shares > avail:
                raise ValueError(f"可用股数不足（T+1 限制）：当前可卖 {avail} 股，委托卖出 {shares} 股")
            net_in = round(amount - fee, 2)
            acc.cash = round(float(acc.cash or 0.0) + net_in, 2)
            realized_pnl = round(net_in - float(pos.avg_cost or 0.0) * shares, 2)
            pos.shares = int(pos.shares) - shares
            pos.available_shares = avail - shares
            if pos.shares <= 0:
                pos.shares = 0
                pos.available_shares = 0

        trade = SimTrade(
            account_id=acc.id,
            trade_date=today_str,
            code=code,
            name=sec_name,
            side=side,
            price=price,
            shares=shares,
            amount=amount,
            fee=fee,
            realized_pnl=realized_pnl,
            reason=reason,
            review_ref=str(payload.get("review_ref") or today_str),
        )
        s.add(trade)
        s.commit()

    has_thesis_fields = any(
        payload.get(k) not in (None, "")
        for k in ("falsify_price", "target_price", "falsify_triggers", "verify_signposts")
    )
    sync_thesis = payload.get("sync_thesis")
    should_sync = (side == "BUY") and (bool(sync_thesis) if sync_thesis is not None else has_thesis_fields)
    if should_sync:
        try:
            from .thesis_service import upsert_thesis

            upsert_thesis({
                "code": code,
                "name": sec_name,
                "stance": str(payload.get("stance") or "看多跟踪"),
                "core_thesis": reason,
                "verify_signposts": str(payload.get("verify_signposts") or ""),
                "falsify_triggers": str(payload.get("falsify_triggers") or ""),
                "falsify_price": payload.get("falsify_price"),
                "target_price": payload.get("target_price"),
            })
        except Exception as e:  # noqa: BLE001
            log.warning("模拟盘买入同步逻辑证伪账本跳过(%s): %s", code, e)

    return get_portfolio_dashboard()


def update_sim_account(payload: dict[str, Any]) -> dict[str, Any]:
    with SessionLocal() as s:
        acc = _get_or_create_default_account(s)
        if payload.get("name") is not None and str(payload["name"]).strip():
            acc.name = str(payload["name"]).strip()[:80]
        if payload.get("philosophy") is not None:
            acc.philosophy = str(payload["philosophy"]).strip()
        _validate_account_copy(s, acc)
        s.commit()
    return get_portfolio_dashboard()


def reset_sim_account(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    p = payload or {}
    init_cash = float(p.get("initial_cash") or 1000000.0)
    if init_cash < 10000:
        raise ValueError("初始模拟资金不能低于 10,000 元")
    with SessionLocal() as s:
        acc = _get_or_create_default_account(s)
        s.query(SimPosition).filter(SimPosition.account_id == acc.id).delete()
        s.query(SimTrade).filter(SimTrade.account_id == acc.id).delete()
        s.query(SimNavHistory).filter(SimNavHistory.account_id == acc.id).delete()
        acc.initial_cash = init_cash
        acc.cash = init_cash
        acc.benchmark_start_nav = None
        if p.get("name"):
            acc.name = str(p["name"]).strip()[:80]
        if p.get("philosophy"):
            acc.philosophy = str(p["philosophy"]).strip()
        require_numeric_grounding({"account": acc.name, "philosophy": acc.philosophy})
        s.commit()
    return get_portfolio_dashboard()
