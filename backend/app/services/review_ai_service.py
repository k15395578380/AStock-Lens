"""每日盘后复盘 AI 报告生成、流式输出与黄金三段式润色子模块。"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Iterator

from sqlalchemy import select

from ..db import Report, SessionLocal
from . import llm
from .anti_ai_slop import ANTI_AI_SLOP_PROMPT_BLOCK, HUMAN_COMPLIANCE_FOOTER, audit_anti_ai_slop
from .fact_gate import grounded_stream, require_numeric_grounding
from .market_calendar import latest_trade_date
from .scenario_tracker_service import record_review_scenarios
from .style_memory_service import build_few_shot_style_prompt
from .utils import clean_json



def _assert_review_gate_passed(data: dict[str, Any]) -> dict[str, Any]:
    from .fact_gate import gate_market_review_facts

    gate = data.get("fact_gate") or gate_market_review_facts(data)
    if not gate.get("conclusion_allowed"):
        raise ValueError("复盘质检未通过：" + "、".join(gate.get("blocked_reasons") or []))
    return gate


def _build_review_ai_messages(date_str: str, data: dict[str, Any]) -> list[dict[str, str]]:
    gate = _assert_review_gate_passed(data)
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
    etf = data.get("etf_flow_summary") or {}
    if etf.get("available") and not etf.get("quarantined") and "etf_flow_summary" not in gate.get("quarantined_fields", []):
        facts["宽基ETF份额动向"] = etf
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
    system_prompt = (
        "你是一位专业、克制的证券投顾与客户服务内容编辑，负责撰写面向客户的《每日盘后大盘复盘》报告。\n"
        "请严格依据提供的当日真实收盘数据撰写（Markdown格式），严禁捏造未出现的数字、指数或个股，语言清晰平实、适合直接对客交流：\n"
        "1. **大盘与量能总览**：汇报上证、深证、创业板、科创50收盘点位与涨跌幅，以及两市全天成交额与较昨日放缩量变化（若有『前序三态路标客观验真』，可简明对照前序预期与今日实际落点）；\n"
        "2. **盘面结构与主线板块**：简明说明涨跌家数、涨停/炸板/连板情绪、领涨与回调板块及背后消息催化；\n"
        "3. **宽基 ETF 资金动向**：结合沪市核心宽基 ETF 份额变化说明中长期资金节奏；\n"
        "4. **阶段定调与次日关键观察（🎯当前盘面定调 / ⚡核心变量 / 👀关键观察与应对路标）**：彻底废除涨跌平两头堵的绿/黄/红三态套话，态度鲜明地钉死当前市场所处阶段与水温，只抓核心变量与 2~3 条真正值得盯的量能/主线续航锚点及中性仓位纪律（单边普跌没行情的板块直接跳过不硬写，严禁无条件硬塞红利底仓）。\n"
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

    if not force and data.get("ai_report") and data["ai_report"].get("content"):
        _assert_review_gate_passed(data)
        require_numeric_grounding(data["ai_report"]["content"], data)
        return data["ai_report"]

    messages = _build_review_ai_messages(date_str, data)
    ai_text, model_name = llm.chat(
        messages,
        scene="market_review",
        provider=provider,
        temperature=0.35,
    )
    grounding = require_numeric_grounding(ai_text, data)
    style_audit = audit_anti_ai_slop(ai_text)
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
    messages = _build_review_ai_messages(date_str, data)
    events = llm.chat_stream(
        messages,
        scene="market_review",
        provider=provider,
        temperature=0.35,
    )
    return grounded_stream(
        events, data, on_complete=lambda txt, mdl: _persist_review_ai_report(date_str, data, txt, mdl),
    )


def polish_or_generate_review_scenarios(payload: dict[str, Any]) -> dict[str, Any]:
    """根据当日真实收盘数据 + 投顾一句话定调（或手改草稿），由 AI 生成/润色黄金三段式并归档供次日回溯。"""
    from .review_service import build_market_review_data

    date_str = str(payload.get("date") or latest_trade_date()).strip()
    custom_focus = str(payload.get("custom_focus") or "").strip()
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
    sh = next((x for x in (rev.get("indices") or []) if "上证" in str(x.get("name"))), {})
    facts_ctx = {
        "复盘日期": date_str,
        "核心指数": (rev.get("indices") or [])[:5],
        "两市成交额(亿)": rev.get("total_turnover_yi"),
        "较昨日放缩量": f"{rev.get('turnover_diff_yi')}亿 ({rev.get('turnover_diff_pct')}%)",
        "涨跌与情绪": {**(rev.get("breadth") or {}), **(rev.get("sentiment") or {})},
        "领涨前四行业": (rev.get("industry_top") or [])[:4],
        "领跌前三行业": (rev.get("industry_bottom") or [])[:3],
        "宽基ETF份额动向": rev.get("etf_flow_summary"),
        "今日核实催化": [c.get("title") for c in (rev.get("news_catalysts") or [])[:4]],
        "投顾一句话定调": custom_focus,
        "当前待润色草稿(若有)": {
            "stage_verdict": draft_verdict,
            "key_variables": draft_vars,
            "watch_signals": draft_sigs,
        },
    }
    sys_prompt = (
        "你是一位实战派买方首席与私人银行投顾主编。请结合今日 A 股真实收盘数据与投顾的『一句话定调』（或待润色草稿），"
        "撰写干脆、说人话、有明确主心骨且符合证券合规规范的【黄金三段式：当前盘面定调 + 核心变量 + 次日关键观察与应对路标】。\n"
        "【硬性准则】：\n"
        "1. 若投顾提供了『一句话定调』，必须以其判断逻辑为核心主轴（将『空仓/满仓/抄底/做空』等个人口语转译为合规专业的机构表达）；\n"
        "2. 彻底废除涨跌平两头堵的绿/黄/红三态套话，严禁编造数据、游资黑话或具体个股代码；\n"
        + ANTI_AI_SLOP_PROMPT_BLOCK
        + "3. 严格返回 JSON 对象（无多余解释）：\n"
        '{"stage_verdict": "🎯当前盘面定调（1~2句，40~85字）", "key_variables": "⚡核心变量与矛盾（1~2句，35~75字）", "watch_signals": ["次日关键观察与应对信号1（28~60字，不带序号）", "次日关键观察与应对信号2"]}'
    )
    parsed, model_name = llm.chat_json(
        messages=[
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": f"```json\n{json.dumps(facts_ctx, ensure_ascii=False, separators=(',', ':'))}\n```"},
        ],
        scene="market_review",
        temperature=0.2,
        expected_type=dict,
    )

    out_verdict = str(parsed.get("stage_verdict") or draft_verdict).strip()
    out_vars = str(parsed.get("key_variables") or draft_vars).strip()
    p_sigs = parsed.get("watch_signals")
    if isinstance(p_sigs, list):
        out_sigs = [re.sub(r"^[\d①②③④•·.\s、]+", "", str(x).strip()).strip() for x in p_sigs if str(x or "").strip()][:3]
    else:
        out_sigs = draft_sigs[:3]

    require_numeric_grounding(
        {"stage_verdict": out_verdict, "key_variables": out_vars, "watch_signals": out_sigs}, rev
    )
    record_review_scenarios(
        trade_date=date_str,
        total_turnover_yi=rev.get("total_turnover_yi"),
        sh_pct=sh.get("pct"),
        stage_verdict=out_verdict,
        key_variables=out_vars,
        watch_signals=out_sigs,
        source_mode="custom",
    )
    return clean_json({
        "ok": True,
        "date": date_str,
        "model": model_name,
        "stage_verdict": out_verdict,
        "key_variables": out_vars,
        "watch_signals": out_sigs,
    })
