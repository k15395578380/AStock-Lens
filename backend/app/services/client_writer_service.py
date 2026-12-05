"""对客多场景内容生成子模块：
支持基于盘后大盘复盘数据（指数、量能较昨日变化、赚钱效应、连板阶梯、领涨板块、宽基 ETF 动向、市场催化），
一键生成面向客户的：盘后大盘复盘 / 晚报 / 午报 / 早报 / 盘前 文稿。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from . import llm
from .market_calendar import latest_trade_date
from .review_service import build_market_review_data

SCENE_GUIDES: dict[str, str] = {
    "盘后大盘复盘": "定位为收盘后发送给客户的《每日盘后大盘复盘》，重点汇报指数收盘、较昨日量能变化、赚钱效应与连板高度、领涨主线、宽基 ETF 动向及次日三态观察。",
    "晚报": "定位为晚间发送给客户的《财经晚报》，重点串联今日收盘大盘表现、盘后重要政策/行业催化，以及需要关注的次日风向。",
    "午报": "定位为午间或盘中汇总的《市场速览》，语言精炼，突出指数强弱、量能节奏与主线轮动。",
    "早报": "定位为早间发给客户的《晨间市场早报》，结合上一交易日大盘底色与最新消息催化，给出今日开盘观察要点。",
    "盘前": "定位为开盘前 30 分钟对客沟通口径，简洁清晰，强调昨日大盘定调与今日重点观察信号。",
}


def generate_client_write_draft(
    target_date: str | None = None,
    scene_type: str = "盘后大盘复盘",
    custom_focus: str = "",
    provider: str | None = None,
) -> dict[str, Any]:
    date_str = target_date or latest_trade_date()
    data = build_market_review_data(date_str, force=False)
    style_desc = SCENE_GUIDES.get(scene_type, SCENE_GUIDES["盘后大盘复盘"])

    card = data.get("client_card") or {}
    facts = {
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

    system_prompt = (
        f"你是一位专业、克制的证券投顾与客户服务内容编辑。{style_desc}\n"
        "请严格依据提供的真实市场数据撰写（Markdown格式），严禁捏造未出现的数字、指数或个股，语言平实、条理清晰、适合直接发给客户阅读：\n"
        "1. **大盘与量能**：清晰汇报主要指数涨跌幅与两市成交额较昨日放缩量变化；\n"
        "2. **情绪与赚钱效应**：结合涨跌家数、涨停/炸板/封板率、昨涨停今溢价与连板阶梯高度，客观描述盘面冷暖；\n"
        "3. **主线板块与市场消息**：说明领涨/回调板块及主要消息催化；\n"
        "4. **宽基 ETF 与后市观察**：简述宽基 ETF 资金节奏，并给出 🟢偏强 / 🔵震荡 / 🟠谨慎 三态观察要点（不做绝对化预测）。\n"
        "文末附一行合规提示：以上内容基于公开市场数据整理，仅供日常交流参考，不构成任何投资建议。"
    )
    extra_note = f"\n补充要求/客户关注重点：{custom_focus.strip()}" if custom_focus.strip() else ""
    user_prompt = f"以下是 {date_str} 的结构化大盘数据：\n```json\n{facts}\n```{extra_note}\n请生成面向客户的《{scene_type}》文稿。"

    ai_text, model_name = llm.chat(
        [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
        scene="market_review",
        provider=provider,
        temperature=0.35,
    )
    return {
        "date": date_str,
        "scene_type": scene_type,
        "content": ai_text,
        "model": model_name,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
