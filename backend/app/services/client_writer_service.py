"""对客多场景内容生成子模块：
支持基于盘后大盘复盘数据（指数、量能较昨日变化、赚钱效应、连板阶梯、领涨板块、宽基 ETF 动向、市场催化），
一键生成面向客户的：盘后大盘复盘 / 晚报 / 午报 / 早报 / 盘前 文稿。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Iterator

from . import llm
from .fact_guard import verify_numeric_grounding
from .market_calendar import latest_trade_date
from .review_service import build_market_review_data
from .style_memory_service import build_few_shot_style_prompt

log = logging.getLogger(__name__)

SCENE_GUIDES: dict[str, str] = {
    "盘后大盘复盘": "定位为收盘后发送给客户的《每日盘后大盘复盘》，重点汇报指数收盘、较昨日量能变化、赚钱效应与连板高度、领涨主线、宽基 ETF 动向，并以『阶段定调 + 核心变量 + 关键观察路标』收尾。",
    "晚报": "定位为晚间发送给客户的《财经晚报》，重点串联今日收盘大盘表现、盘后重要政策/行业催化，以及次日核心变量与观察信号。",
    "午报": "定位为午间或盘中汇总的《市场速览》，语言精炼，突出指数强弱、量能节奏与后半程关键观察信号。",
    "早报": "定位为早间发给客户的《晨间市场早报》，结合上一交易日大盘底色与最新消息催化，给出鲜明阶段定调与今日重点观察信号。",
    "盘前": "定位为开盘前 30 分钟对客沟通口径，干脆清晰，强调当前阶段定调、今日最大变量与观察路标。",
}


def _prepare_client_write_messages(
    target_date: str | None = None,
    scene_type: str = "盘后大盘复盘",
    custom_focus: str = "",
) -> tuple[str, list[dict[str, str]]]:
    date_str = target_date or latest_trade_date()
    data = build_market_review_data(date_str, force=False)
    style_desc = SCENE_GUIDES.get(scene_type, SCENE_GUIDES["盘后大盘复盘"])

    card = data.get("client_card") or {}
    facts: dict[str, Any] = {
        "日期": date_str,
        "文体类型": scene_type,
        "核心指数": (data.get("indices") or [])[:5],
        "两市总成交额(亿元)": data.get("total_turnover_yi"),
        "昨日成交额(亿元)": data.get("prev_turnover_yi"),
        "较昨日量能变化": {
            "增减额(亿元)": data.get("turnover_diff_yi"),
            "增减幅(%)": data.get("turnover_diff_pct"),
        },
        "赚钱效应与涨跌停": {
            **(data.get("breadth") or {}),
            "情绪温度": (data.get("sentiment") or {}).get("temperature"),
            "情绪阶段": (data.get("sentiment") or {}).get("stage"),
        },
        "涨停连板阶梯": card.get("ladder_summary") or [],
        "领涨行业TOP5": (data.get("industry_top") or [])[:5],
        "回调行业TOP3": (data.get("industry_bottom") or [])[:3],
        "宽基ETF资金动向": data.get("etf_flow_summary") or {},
        "核心市场消息": [
            {"来源": c.get("source"), "时间": c.get("pub_time"), "标题": c.get("title")}
            for c in (data.get("news_catalysts") or [])[:5]
        ],
    }
    if data.get("prior_verification"):
        pv = data["prior_verification"]
        facts["前序观察路标客观验真"] = {
            "来源": pv.get("source_label"),
            "实际触发分支": pv.get("hit_label"),
            "原预设条件": pv.get("prior_signpost"),
            "收盘对照": pv.get("actual_summary"),
        }

    few_shot_block = build_few_shot_style_prompt(scene_type=scene_type, max_examples=2)
    system_prompt = (
        f"你是一位专业、克制的证券投顾与客户服务内容编辑。{style_desc}\n"
        "请严格依据提供的真实市场数据撰写（Markdown格式），严禁捏造未出现的数字、指数或个股，语言平实、条理清晰、适合直接发给客户阅读：\n"
        "1. **大盘与量能**：清晰汇报主要指数涨跌幅与两市成交额较昨日放缩量变化（若有『前序观察路标客观验真』，可在开头自然带出一句前日预期与今日实际走势的印证对照）；\n"
        "2. **情绪与赚钱效应**：结合涨跌家数、涨停/炸板/封板率、昨涨停今溢价与连板阶梯高度，客观描述盘面冷暖；\n"
        "3. **主线板块与市场消息**：说明领涨/回调板块及主要消息催化；\n"
        "4. **宽基 ETF 与阶段定调观察（🎯当前盘面定调 / ⚡核心变量 / 👀关键观察与应对路标）**：简述宽基 ETF 资金节奏，彻底废除涨跌平两头堵的绿/黄/红三态套话，态度鲜明地钉死当前市场所处阶段，点出最大核心变量并给出 2~3 条真正关键的观察与应对信号。\n"
        "文末附一行合规提示：以上内容基于公开市场数据整理，仅供日常交流参考，不构成任何投资建议。"
        + few_shot_block
    )
    extra_note = f"\n补充要求/客户关注重点：{custom_focus.strip()}" if custom_focus.strip() else ""
    facts_json = json.dumps(facts, ensure_ascii=False, separators=(",", ":"))
    user_prompt = f"以下是 {date_str} 的结构化大盘数据：\n```json\n{facts_json}\n```{extra_note}\n请生成面向客户的《{scene_type}》文稿。"
    return date_str, facts, [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]


def generate_client_write_draft(
    target_date: str | None = None,
    scene_type: str = "盘后大盘复盘",
    custom_focus: str = "",
    provider: str | None = None,
) -> dict[str, Any]:
    date_str, facts, messages = _prepare_client_write_messages(
        target_date=target_date,
        scene_type=scene_type,
        custom_focus=custom_focus,
    )
    ai_text, model_name = llm.chat(
        messages,
        scene="market_review",
        provider=provider,
        temperature=0.35,
    )
    grounding = verify_numeric_grounding(ai_text, facts)
    if not grounding["passed"]:
        log.warning("对客写作(%s)检测到未核验数字/代码: %s", scene_type, grounding)
    return {
        "date": date_str,
        "scene_type": scene_type,
        "content": ai_text,
        "model": model_name,
        "grounding": grounding,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def stream_client_write_draft(
    target_date: str | None = None,
    scene_type: str = "盘后大盘复盘",
    custom_focus: str = "",
    provider: str | None = None,
) -> Iterator[str]:
    _, _, messages = _prepare_client_write_messages(
        target_date=target_date,
        scene_type=scene_type,
        custom_focus=custom_focus,
    )
    return llm.chat_stream(
        messages,
        scene="market_review",
        provider=provider,
        temperature=0.35,
    )
