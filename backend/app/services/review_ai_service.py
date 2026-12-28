"""每日盘后复盘 AI 报告生成、流式输出与黄金三段式润色子模块。"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Any, Iterator

from sqlalchemy import select

from ..db import Report, SessionLocal
from . import llm
from .anti_ai_slop import ANTI_AI_SLOP_PROMPT_BLOCK, HUMAN_COMPLIANCE_FOOTER, audit_anti_ai_slop
from .fact_gate import gate_market_review_facts
from .fact_guard import verify_numeric_grounding
from .ledger_scorecard_service import build_ai_self_calibration_prompt
from .market_calendar import latest_trade_date
from .scenario_tracker_service import record_review_scenarios
from .style_memory_service import build_few_shot_style_prompt
from .utils import clean_json

log = logging.getLogger(__name__)


def _assert_review_gate_passed(data: dict[str, Any]) -> None:
    gate = data.get("fact_gate") or gate_market_review_facts(data)
    if not gate.get("conclusion_allowed"):
        reasons = "；".join(gate.get("blocked_reasons") or ["核心行情事实未通过前置质检"])
        raise ValueError(f"核心事实质检未通过，已熔断拦截 AI 结论生成：{reasons}")


def _build_review_ai_messages(date_str: str, data: dict[str, Any]) -> list[dict[str, str]]:
    etf_ok = bool((data.get("etf_flow_summary") or {}).get("available"))
    facts: dict[str, Any] = {
        "复盘日期": date_str,
        "核心指数": data["indices"],
        "两市总成交额(亿元)": data["total_turnover_yi"],
        "昨日成交额(亿元)": data.get("prev_turnover_yi"),
        "较昨日量能变化": f"{data.get('turnover_diff_yi')}亿 ({data.get('turnover_diff_pct')}%)",
        "涨跌家数与情绪": {**data["breadth"], **data["sentiment"]},
        "当日识别主线题材": data["main_themes"],
        "领涨行业TOP6": data["industry_top"][:6],
        "领跌行业TOP4": data["industry_bottom"][:4],
        "核心消息催化": [c["title"] for c in (data.get("news_catalysts") or [])[:5]],
    }
    if etf_ok:
        facts["宽基ETF资金动向"] = data.get("etf_flow_summary")
    if data.get("prior_verification"):
        facts["前序三态路标客观验真"] = data["prior_verification"]
    try:
        from .thesis_service import build_theses_prompt_context

        theses_ctx = build_theses_prompt_context(limit=5)
        if theses_ctx:
            facts["个人投研追踪假设"] = theses_ctx
    except Exception:
        pass

    few_shot_block = build_few_shot_style_prompt(scene_type="盘后大盘复盘", max_examples=2)
    calibration_block = build_ai_self_calibration_prompt(days=30)
    from .tiger_memory import phase_prompt
    from .tiger_research import research
    system_prompt = phase_prompt(date_str,"review",research(data)) + (
        "你是一位专业、克制的证券投顾与客户服务内容编辑，负责撰写面向客户的《每日盘后大盘复盘》报告。\n"
        "请严格依据提供的当日真实收盘数据撰写（Markdown格式），严禁捏造未出现的数字、指数或个股，语言清晰平实、适合直接对客交流：\n"
        "1. **大盘与量能总览**：汇报上证、深证、创业板、科创50收盘点位与涨跌幅，以及两市全天成交额与较昨日放缩量变化（若有『前序三态路标客观验真』，可简明对照前序预期与今日实际落点）；\n"
        "2. **盘面结构与主线板块**：简明说明涨跌家数、涨停/炸板/连板情绪、领涨与回调板块及背后消息催化；\n"
        + ("3. **宽基 ETF 资金动向**：结合沪市核心宽基 ETF 份额变化说明中长期资金节奏；\n" if etf_ok else "")
        + "3. **阶段定调与次日关键观察（🎯当前盘面定调 / ⚡核心变量 / 👀关键观察与应对路标）**：彻底废除涨跌平两头堵的绿/黄/红三态套话，态度鲜明地钉死当前市场所处阶段与水温，只抓核心变量与 2~3 条真正值得盯的量能/主线续航锚点及中性仓位纪律（单边普跌没行情的板块直接跳过不硬写，严禁无条件硬塞红利底仓）。\n"
        + calibration_block
        + ANTI_AI_SLOP_PROMPT_BLOCK
        + f"文末附一行合规提示：{HUMAN_COMPLIANCE_FOOTER}"
        + few_shot_block
    )
    facts_json = json.dumps(facts, ensure_ascii=False, separators=(",", ":"))
    user_prompt = f"以下是 {date_str} 的结构化收盘统计数据：\n```json\n{facts_json}\n```\n请生成今日盘后深度复盘报告。"
    return [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]


def _persist_review_ai_report(date_str: str, data: dict[str, Any], ai_text: str, model_name: str) -> None:
    with SessionLocal() as s:
        row = s.execute(
            select(Report).where(Report.kind == "market_review", Report.ref == "daily", Report.date == date_str)
        ).scalar_one_or_none()
        if row is None:
            row = Report(kind="market_review", ref="daily", date=date_str, data=data)
            s.add(row)
        row.ai_text = ai_text
        row.ai_model = model_name
        row.updated_at = datetime.now()
        s.commit()


def generate_review_ai_report(
    target_date: str | None = None,
    provider: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    from .review_service import build_market_review_data

    date_str = target_date or latest_trade_date()
    data = build_market_review_data(date_str, force=False)
    _assert_review_gate_passed(data)

    if not force and data.get("ai_report") and data["ai_report"].get("content"):
        return data["ai_report"]

    messages = _build_review_ai_messages(date_str, data)
    ai_text, model_name = llm.chat(
        messages,
        scene="market_review",
        provider=provider,
        temperature=0.35,
    )
    grounding = verify_numeric_grounding(ai_text, data)
    style_audit = audit_anti_ai_slop(ai_text)
    if not grounding["passed"]:
        log.warning("盘后AI复盘报告(%s)检测到未核验数字/代码: %s", date_str, grounding)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _persist_review_ai_report(date_str, data, ai_text, model_name)
    return {"content": ai_text, "model": model_name, "grounding": grounding, "style_audit": style_audit, "updated_at": now_str}


def stream_review_ai_report(
    target_date: str | None = None,
    provider: str | None = None,
) -> Iterator[str]:
    from .review_service import build_market_review_data

    date_str = target_date or latest_trade_date()
    data = build_market_review_data(date_str, force=False)
    _assert_review_gate_passed(data)
    messages = _build_review_ai_messages(date_str, data)
    return llm.chat_stream(
        messages,
        scene="market_review",
        provider=provider,
        temperature=0.35,
        on_complete=lambda txt, mdl: _persist_review_ai_report(date_str, data, txt, mdl),
    )


def polish_or_generate_review_scenarios(payload: dict[str, Any]) -> dict[str, Any]:
    """根据当日真实收盘数据 + 投顾看盘心法 + 历史改稿记忆，由 AI 生成/润色标题与定调并记录 AI 原稿供 Diff 学习。"""
    from .advisor_playbook_service import build_playbook_prompt_block, save_ai_draft_snapshot
    from .review_service import build_market_review_data

    date_str = str(payload.get("date") or latest_trade_date()).strip()
    custom_focus = str(payload.get("custom_focus") or "").strip()
    draft_headline = str(payload.get("headline") or "").strip()
    draft_verdict = str(payload.get("stage_verdict") or payload.get("interpretation") or "").strip()
    draft_vars = str(payload.get("key_variables") or "").strip()
    raw_sigs = payload.get("watch_signals")
    if isinstance(raw_sigs, list):
        draft_sigs = [str(x).strip() for x in raw_sigs if str(x or "").strip()]
    elif isinstance(raw_sigs, str) and raw_sigs.strip():
        draft_sigs = [ln.strip() for ln in raw_sigs.splitlines() if ln.strip()]
    else:
        draft_sigs = []

    rev = build_market_review_data(date_str, force=False)
    _assert_review_gate_passed(rev)
    sh = next((x for x in (rev.get("indices") or []) if "上证" in str(x.get("name"))), {})
    ladder_leaders = [
        {
            "label": t.get("label"),
            "total_count": t.get("total_count"),
            "stocks": [f"{s.get('name')}({s.get('industry')})" for s in (t.get("stocks") or [])[:4]],
        }
        for t in (rev.get("ladder") or [])[:3]
    ]
    facts_ctx = {
        "复盘日期": date_str,
        "核心指数": (rev.get("indices") or [])[:6],
        "两市成交额(亿)": rev.get("total_turnover_yi"),
        "较昨日放缩量": f"{rev.get('turnover_diff_yi')}亿 ({rev.get('turnover_diff_pct')}%)",
        "涨跌与情绪": {**(rev.get("breadth") or {}), **(rev.get("sentiment") or {})},
        "板块风向标": rev.get("sector_vane"),
        "领涨前四行业": [
            {k: x.get(k) for k in ("name", "pct", "zt_count", "leader", "persistence_tag")}
            for x in (rev.get("industry_top") or [])[:4]
        ],
        "领跌前四行业": [
            {k: x.get(k) for k in ("name", "pct", "dt_count", "zb_count", "leader", "persistence_tag")}
            for x in (rev.get("industry_bottom") or [])[:4]
        ],
        "涨停连板前排": ladder_leaders,
        "跌停核心票": [f"{x.get('name')}({x.get('industry')})" for x in (rev.get("limit_down_stocks") or [])[:6]],
        "炸板大面代表": [f"{x.get('name')}({x.get('industry')},{x.get('pct')}%)" for x in (rev.get("broken_stocks") or [])[:4]],
        "爆发板块": (rev.get("zt_sector_top") or [])[:3],
        "被砸板块": (rev.get("smash_sector_top") or [])[:3],
        **({"宽基ETF份额动向": rev.get("etf_flow_summary")} if (rev.get("etf_flow_summary") or {}).get("available") else {}),
        "今日核实催化": [f"[{c.get('sector')}] {c.get('title')}" for c in (rev.get("news_catalysts") or [])[:4]],
        "投顾一句话定调": custom_focus,
        "当前待润色草稿(若有)": {
            "headline": draft_headline,
            "stage_verdict": draft_verdict,
            "key_variables": draft_vars,
            "watch_signals": draft_sigs,
        },
    }
    from .tiger_memory import phase_prompt
    from .tiger_research import research
    playbook_block = phase_prompt(date_str, "review", research(rev))
    calibration_block = build_ai_self_calibration_prompt(days=30)
    sys_prompt = (
        "你是该投顾本人的专属盘后复盘写手。请严格按其看盘体系、推导顺序与语言锐度，结合今日真实收盘数据与投顾『一句话定调』，"
        "写出极具对客吸引力的【标题 + 当前盘面定调 + 核心变量 + 应对姿态】。\n"
        + playbook_block
        + calibration_block
        + "\n【硬性准则】：\n"
        "1. 标题必须是「前半句重要事实/反差，后半句鲜明观点」（14~26字），有画面感和点击欲，禁止平庸流水账；\n"
        "2. 若投顾提供了『一句话定调』，必须以其判断逻辑为核心主轴；\n"
        "3. 允许直接点名当日真实连板龙头、行业龙头、跌停/炸板亏钱核心票（须100%出自输入数据包，严禁编造或荐股喊单）；\n"
        + ANTI_AI_SLOP_PROMPT_BLOCK
        + "4. 严格返回 JSON 对象（无多余解释）：\n"
        '{"headline": "前半句重要事实/反差，后半句鲜明观点（14~26字）", "stage_verdict": "按先指数→再板块→后个股龙头推导的收盘定调（1~2句，90~180字，态度鲜明）", "key_variables": "核心矛盾与当前应对（1句，35~75字）", "watch_signals": ["验证条件1（明确可观察的变化及对判断的影响，不带序号）", "必要时补充第二条验证条件"]}'
    )
    parsed, model_name = llm.chat_json(
        messages=[
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": f"```json\n{json.dumps(facts_ctx, ensure_ascii=False, separators=(',', ':'))}\n```"},
        ],
        scene="market_review",
        temperature=0.25,
        expected_type=dict,
    )

    from .tiger_card import choose_headline
    out_headline = choose_headline(rev, str(parsed.get("headline") or draft_headline).strip()[:60])
    out_verdict = str(parsed.get("stage_verdict") or draft_verdict).strip()
    out_vars = str(parsed.get("key_variables") or draft_vars).strip()
    p_sigs = parsed.get("watch_signals")
    if isinstance(p_sigs, list):
        out_sigs = [re.sub(r"^[\d①②③④•·.\s、]+", "", str(x).strip()).strip() for x in p_sigs if str(x or "").strip()][:3]
    else:
        out_sigs = draft_sigs[:3]

    # 静默记录 AI 原稿快照，若用户随后手工修改保存，自动触发 Diff 学习闭环
    save_ai_draft_snapshot(
        date_str=date_str,
        headline=out_headline,
        stage_verdict=out_verdict,
        key_variables=out_vars,
        watch_signals=out_sigs,
    )

    record_review_scenarios(
        trade_date=date_str,
        total_turnover_yi=rev.get("total_turnover_yi"),
        sh_pct=sh.get("pct"),
        headline=out_headline,
        stage_verdict=out_verdict,
        key_variables=out_vars,
        watch_signals=out_sigs,
        source_mode="ai",
    )
    return clean_json({
        "ok": True,
        "date": date_str,
        "model": model_name,
        "headline": out_headline,
        "stage_verdict": out_verdict,
        "key_variables": out_vars,
        "watch_signals": out_sigs,
    })
