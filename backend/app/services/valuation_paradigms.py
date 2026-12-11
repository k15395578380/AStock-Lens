"""分行业估值范式注册表（声明式配置驱动 + 支持设置页扩展与个股手动改挂）。

设计原则：
1. 将全市场行业收敛为 10 个可复用的估值元模型（Meta-Paradigms），覆盖银行、保险、券商、消费、互联网平台、硬科技、新消费成长、周期资源、公用事业红利与通用兜底。
2. 每个范式通过声明式 metrics_slots / price_anchors / red_flags / manual_anchors / ai_focus 驱动前后端渲染与 AI 提示词，新增行业无需修改业务代码。
3. 支持 SQLite 持久化自定义范式与单只个股的范式覆写。
"""
from __future__ import annotations

import copy
from typing import Any

from ..db import get_setting, set_setting

PARADIGMS_SETTING_KEY = "valuation_paradigms_v1"
STOCK_OVERRIDES_KEY = "stock_paradigm_overrides_v1"

DEFAULT_PARADIGMS: list[dict[str, Any]] = [
    {
        "id": "bank_pb_roe",
        "name": "银行（PB-ROE 与股息率）",
        "short_tag": "银行金融",
        "primary_anchor": "pb",
        "anchor_label": "市净率 PB + 股息率",
        "price_anchors": ["pb_band", "dividend_floor"],
        "peer_multiples": [{"label": "行业底部", "value": 0.45}, {"label": "同业中枢", "value": 0.65}, {"label": "优质溢价", "value": 0.90}],
        "target_dividend_yields": [4.5, 5.0, 5.5],
        "match_ths_industries": ["银行", "国有大型银行", "股份制银行", "城商行", "农商行"],
        "hk_name_hints": ["银行", "汇丰", "中银香港", "渣打"],
        "metrics_slots": [
            {"key": "pb", "label": "市净率 PB", "format": "2f"},
            {"key": "roe", "label": "ROE", "format": "pct"},
            {"key": "div_yield_pct", "label": "TTM股息率", "format": "pct"},
            {"key": "rev_yoy", "label": "营收同比", "format": "pct_sign"},
            {"key": "profit_yoy", "label": "归母净利同比", "format": "pct_sign"},
        ],
        "red_flags": ["negative_rev_growth", "roe_below_8"],
        "manual_anchors": ["净息差(NIM)边际", "不良贷款率", "拨备覆盖率", "核心一级资本充足率"],
        "ai_focus": "重点评估净息差企稳拐点、资产质量与拨备安全垫、分红可持续性及 PB-ROE 折溢价合理性。",
    },
    {
        "id": "insurer_pev",
        "name": "保险（P/EV 与 NBV 弹性）",
        "short_tag": "综合保险",
        "primary_anchor": "pb",
        "anchor_label": "PB / 内含价值参考",
        "price_anchors": ["pb_band", "dividend_floor"],
        "peer_multiples": [{"label": "保守底", "value": 0.60}, {"label": "同业中枢", "value": 0.90}, {"label": "景气溢价", "value": 1.30}],
        "target_dividend_yields": [3.5, 4.5, 5.5],
        "match_ths_industries": ["保险", "保险Ⅱ"],
        "hk_name_hints": ["平安", "人寿", "太保", "新华", "友邦", "财险", "保诚"],
        "metrics_slots": [
            {"key": "pb", "label": "市净率 PB", "format": "2f"},
            {"key": "pe", "label": "市盈率 PE", "format": "1f"},
            {"key": "div_yield_pct", "label": "TTM股息率", "format": "pct"},
            {"key": "roe", "label": "ROE", "format": "pct"},
            {"key": "profit_yoy", "label": "净利同比", "format": "pct_sign"},
        ],
        "red_flags": ["negative_profit_growth"],
        "manual_anchors": ["新业务价值(NBV)增速", "P/EV倍数", "十年期国债收益率", "综合投资收益率"],
        "ai_focus": "重点拆解负债端 NBV 增长质量、资产端长端利率与权益弹性、以及高分红托底价值。",
    },
    {
        "id": "broker_pb_roe",
        "name": "券商（PB 周期分位与自营弹性）",
        "short_tag": "非银券商",
        "primary_anchor": "pb",
        "anchor_label": "PB 周期分位",
        "price_anchors": ["pb_band"],
        "peer_multiples": [{"label": "熊市底", "value": 1.00}, {"label": "周期中枢", "value": 1.40}, {"label": "活跃溢价", "value": 1.90}],
        "target_dividend_yields": [2.5, 3.5],
        "match_ths_industries": ["证券", "多元金融"],
        "hk_name_hints": ["证券", "中金", "中信建投", "港交所"],
        "metrics_slots": [
            {"key": "pb", "label": "市净率 PB", "format": "2f"},
            {"key": "roe", "label": "ROE", "format": "pct"},
            {"key": "pe", "label": "动态 PE", "format": "1f"},
            {"key": "rev_yoy", "label": "营收同比", "format": "pct_sign"},
            {"key": "profit_yoy", "label": "净利同比", "format": "pct_sign"},
        ],
        "red_flags": ["roe_below_8"],
        "manual_anchors": ["两市日均成交额", "两融余额", "自营固收/权益配置比", "投行/财富管理收入占比"],
        "ai_focus": "重点结合市场成交活跃度评估贝塔弹性、轻资产财富管理转型进度及当前 PB 处于历史周期的位置。",
    },
    {
        "id": "consumer_cashcow",
        "name": "消费现金牛（PE 分位与分红托底）",
        "short_tag": "大消费龙头",
        "primary_anchor": "pe",
        "anchor_label": "PE-TTM 分位 + 股息",
        "price_anchors": ["pe_band", "dividend_floor"],
        "peer_multiples": [{"label": "悲观底", "value": 12.0}, {"label": "成熟同业中枢", "value": 18.0}, {"label": "龙头溢价", "value": 24.0}],
        "target_dividend_yields": [3.0, 4.0, 4.5],
        "match_ths_industries": [
            "白酒", "饮料乳品", "调味发酵品", "食品加工", "白色家电", "服装家纺", "体育用品", "中药",
        ],
        "hk_name_hints": ["茅台", "农夫山泉", "安踏", "李宁", "蒙牛", "海底捞", "华润啤酒", "百威", "申洲"],
        "metrics_slots": [
            {"key": "pe", "label": "PE-TTM", "format": "1f"},
            {"key": "fwd_pe", "label": "前瞻 PE", "format": "1f"},
            {"key": "div_yield_pct", "label": "股息率", "format": "pct"},
            {"key": "gross_margin", "label": "毛利率", "format": "pct"},
            {"key": "roe", "label": "ROE", "format": "pct"},
            {"key": "profit_yoy", "label": "净利同比", "format": "pct_sign"},
        ],
        "red_flags": ["negative_rev_growth", "negative_profit_growth", "valuation_overheated"],
        "manual_anchors": ["核心单品批价/终端动销", "渠道库存天数", "合同负债(蓄水池)增速", "分红率承诺"],
        "ai_focus": "重点分析品牌定价权、渠道库存去化与终端动销趋势、自由现金流及分红率提升带来的估值底。",
    },
    {
        "id": "platform_ev",
        "name": "互联网平台与本地生活（前瞻 PE / 现金流）",
        "short_tag": "互联网平台",
        "primary_anchor": "pe",
        "anchor_label": "前瞻 PE / 现金流",
        "price_anchors": ["pe_band"],
        "peer_multiples": [{"label": "低估底", "value": 10.0}, {"label": "平台中枢", "value": 15.0}, {"label": "成长溢价", "value": 22.0}],
        "target_dividend_yields": [],
        "match_ths_industries": ["互联网电商", "游戏", "广告营销", "旅游及酒店", "酒店餐饮"],
        "hk_name_hints": ["腾讯", "美团", "携程", "阿里", "京东", "网易", "快手", "百度", "同程"],
        "metrics_slots": [
            {"key": "pe", "label": "PE-TTM", "format": "1f"},
            {"key": "fwd_pe", "label": "前瞻 PE", "format": "1f"},
            {"key": "pb", "label": "市净率 PB", "format": "2f"},
            {"key": "gross_margin", "label": "毛利率", "format": "pct"},
            {"key": "rev_yoy", "label": "营收同比", "format": "pct_sign"},
            {"key": "profit_yoy", "label": "净利同比", "format": "pct_sign"},
        ],
        "red_flags": ["negative_rev_growth", "valuation_overheated"],
        "manual_anchors": ["Non-IFRS 净利润增速", "年度回购注销+分红回报率", "AI 资本开支与商业化变现", "核心业务竞争格局"],
        "ai_focus": "重点评估主业护城河稳固度、经营杠杆释放（利润增速是否跑赢营收）、股东回购+分红总回报率。",
    },
    {
        "id": "tech_growth_peg",
        "name": "硬科技与智能制造（前瞻 PE / 景气度）",
        "short_tag": "硬科技制造",
        "primary_anchor": "pe",
        "anchor_label": "前瞻 PE + 景气度",
        "price_anchors": ["pe_band"],
        "peer_multiples": [{"label": "周期底", "value": 15.0}, {"label": "科技中枢", "value": 25.0}, {"label": "高景气溢价", "value": 35.0}],
        "target_dividend_yields": [],
        "match_ths_industries": [
            "半导体", "消费电子", "计算机设备", "通信设备", "光学光电子", "元件",
            "乘用车", "汽车零部件", "电池", "光伏设备", "自动化设备", "软件开发",
        ],
        "hk_name_hints": ["小米", "理想", "比亚迪", "中芯", "舜宇", "瑞声", "小鹏", "蔚来", "吉利", "联想"],
        "metrics_slots": [
            {"key": "pe", "label": "PE-TTM", "format": "1f"},
            {"key": "fwd_pe", "label": "前瞻 PE", "format": "1f"},
            {"key": "gross_margin", "label": "毛利率", "format": "pct"},
            {"key": "rev_yoy", "label": "营收同比", "format": "pct_sign"},
            {"key": "profit_yoy", "label": "净利同比", "format": "pct_sign"},
            {"key": "roe", "label": "ROE", "format": "pct"},
        ],
        "red_flags": ["negative_profit_growth", "gross_margin_thin", "valuation_overheated"],
        "manual_anchors": ["在手订单/出货量", "新品周期/单车毛利", "大客户份额与出海增量", "研发费用率与存货周转"],
        "ai_focus": "重点拆解技术卡位与客户绑定深度、产品毛利率边际变化、订单兑现节奏与高估值对业绩增速的敏感度。",
    },
    {
        "id": "new_consumption_growth",
        "name": "高成长新消费（PEG 与同店扩张）",
        "short_tag": "新消费成长",
        "primary_anchor": "pe",
        "anchor_label": "成长 PE / 同店扩张",
        "price_anchors": ["pe_band"],
        "peer_multiples": [{"label": "传统周期底", "value": 8.0}, {"label": "成熟同业中枢", "value": 12.0}, {"label": "品牌溢价", "value": 18.0}],
        "target_dividend_yields": [],
        "match_ths_industries": ["饰品", "美容护理", "专业连锁", "休闲食品", "一般零售"],
        "hk_name_hints": ["老铺黄金", "泡泡玛特", "蜜雪", "名创优品", "毛戈平"],
        "metrics_slots": [
            {"key": "pe", "label": "PE-TTM", "format": "1f"},
            {"key": "gross_margin", "label": "毛利率", "format": "pct"},
            {"key": "net_margin", "label": "净利率", "format": "pct"},
            {"key": "rev_yoy", "label": "营收同比", "format": "pct_sign"},
            {"key": "profit_yoy", "label": "净利同比", "format": "pct_sign"},
            {"key": "roe", "label": "ROE", "format": "pct"},
        ],
        "red_flags": ["negative_rev_growth", "valuation_overheated"],
        "manual_anchors": ["同店销售增速(SSSG)", "净开店数与单店店效", "品牌溢价/克重毛利率", "存货周转天数"],
        "ai_focus": "重点辨析品牌势能处于拓店红利期还是见顶期、同店增速与存货健康度，以及高成长对估值倍数的消化能力。",
    },
    {
        "id": "cyclical_pb_ebitda",
        "name": "周期资源（PB 周期分位与资源壁垒）",
        "short_tag": "周期资源",
        "primary_anchor": "pb",
        "anchor_label": "PB 周期分位 + 股息",
        "price_anchors": ["pb_band", "dividend_floor"],
        "peer_multiples": [{"label": "周期底部", "value": 0.90}, {"label": "周期中枢", "value": 1.30}, {"label": "景气高位", "value": 1.80}],
        "target_dividend_yields": [4.0, 5.0, 6.0],
        "match_ths_industries": ["煤炭开采", "工业金属", "贵金属", "小金属", "油气开采", "化学原料", "航运港口"],
        "hk_name_hints": ["紫金", "神华", "中海油", "中石油", "洛阳钼业", "中远海控", "招金", "山东黄金"],
        "metrics_slots": [
            {"key": "pb", "label": "市净率 PB", "format": "2f"},
            {"key": "pe", "label": "PE-TTM", "format": "1f"},
            {"key": "div_yield_pct", "label": "股息率", "format": "pct"},
            {"key": "gross_margin", "label": "毛利率", "format": "pct"},
            {"key": "profit_yoy", "label": "净利同比", "format": "pct_sign"},
        ],
        "red_flags": ["negative_profit_growth"],
        "manual_anchors": ["商品现货/长协价格", "单吨完全成本与资源品位", "资本开支周期", "分红比例"],
        "ai_focus": "重点分析大宗商品价格周期位置、资源储量与成本曲线位置，以及资本开支回落后的自由现金流分红能力。",
    },
    {
        "id": "utility_dividend",
        "name": "公用事业红利（股息率安全垫）",
        "short_tag": "红利底仓",
        "primary_anchor": "pb",
        "anchor_label": "股息率锚 + PB",
        "price_anchors": ["dividend_floor", "pb_band"],
        "peer_multiples": [{"label": "防守底", "value": 1.10}, {"label": "稳态中枢", "value": 1.50}, {"label": "高息溢价", "value": 2.00}],
        "target_dividend_yields": [4.0, 4.5, 5.0],
        "match_ths_industries": ["电力", "燃气", "铁路公路", "通信服务", "水务"],
        "hk_name_hints": ["中国移动", "中国电信", "中国联通", "长江电力", "中广核", "电能实业"],
        "metrics_slots": [
            {"key": "pe", "label": "PE-TTM", "format": "1f"},
            {"key": "pb", "label": "市净率 PB", "format": "2f"},
            {"key": "div_yield_pct", "label": "TTM股息率", "format": "pct"},
            {"key": "roe", "label": "ROE", "format": "pct"},
            {"key": "profit_yoy", "label": "净利同比", "format": "pct_sign"},
        ],
        "red_flags": ["roe_below_8"],
        "manual_anchors": ["来水/发电量/利用小时", "电价/费率政策", "分红承诺比例", "无风险利率差"],
        "ai_focus": "重点评估现金流稳定性、派息率持续性与相对十年期国债收益率的股息溢价空间。",
    },
    {
        "id": "general_core",
        "name": "通用均衡基本面（PE/PB 综合）",
        "short_tag": "综合赛道",
        "primary_anchor": "pe",
        "anchor_label": "PE-TTM 历史分位",
        "price_anchors": ["pe_band", "pb_band"],
        "peer_multiples": [{"label": "保守底", "value": 10.0}, {"label": "同业中枢", "value": 15.0}, {"label": "优质溢价", "value": 22.0}],
        "target_dividend_yields": [3.0, 4.0],
        "match_ths_industries": [],
        "hk_name_hints": [],
        "metrics_slots": [
            {"key": "pe", "label": "PE-TTM", "format": "1f"},
            {"key": "pb", "label": "市净率 PB", "format": "2f"},
            {"key": "roe", "label": "ROE", "format": "pct"},
            {"key": "gross_margin", "label": "毛利率", "format": "pct"},
            {"key": "rev_yoy", "label": "营收同比", "format": "pct_sign"},
            {"key": "profit_yoy", "label": "净利同比", "format": "pct_sign"},
        ],
        "red_flags": ["negative_rev_growth", "negative_profit_growth", "valuation_overheated"],
        "manual_anchors": ["核心产品竞争力", "订单与产能利用率", "分红与现金流"],
        "ai_focus": "综合拆解商业模式、盈利质量与历史估值水位。",
    },
]


def list_paradigms() -> list[dict[str, Any]]:
    saved = get_setting(PARADIGMS_SETTING_KEY, None)
    if isinstance(saved, list) and len(saved) > 0:
        return saved
    return copy.deepcopy(DEFAULT_PARADIGMS)


def save_paradigms(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(items, list) or not items:
        return list_paradigms()
    cleaned: list[dict[str, Any]] = []
    for it in items[:20]:
        pid = str(it.get("id") or "").strip()
        if not pid:
            continue
        cleaned.append({
            "id": pid,
            "name": str(it.get("name") or pid).strip(),
            "short_tag": str(it.get("short_tag") or pid).strip(),
            "primary_anchor": str(it.get("primary_anchor") or "pe").strip(),
            "anchor_label": str(it.get("anchor_label") or "PE/PB 估值").strip(),
            "price_anchors": list(it.get("price_anchors") or ["pe_band"]),
            "peer_multiples": list(it.get("peer_multiples") or []),
            "target_dividend_yields": [float(x) for x in (it.get("target_dividend_yields") or []) if x],
            "match_ths_industries": [str(x).strip() for x in (it.get("match_ths_industries") or []) if str(x).strip()],
            "hk_name_hints": [str(x).strip() for x in (it.get("hk_name_hints") or []) if str(x).strip()],
            "metrics_slots": list(it.get("metrics_slots") or []),
            "red_flags": list(it.get("red_flags") or []),
            "manual_anchors": [str(x).strip() for x in (it.get("manual_anchors") or []) if str(x).strip()],
            "ai_focus": str(it.get("ai_focus") or "").strip(),
        })
    if not cleaned:
        cleaned = copy.deepcopy(DEFAULT_PARADIGMS)
    set_setting(PARADIGMS_SETTING_KEY, cleaned)
    return cleaned


def reset_paradigms() -> list[dict[str, Any]]:
    fresh = copy.deepcopy(DEFAULT_PARADIGMS)
    set_setting(PARADIGMS_SETTING_KEY, fresh)
    return fresh


def get_stock_paradigm_overrides() -> dict[str, str]:
    saved = get_setting(STOCK_OVERRIDES_KEY, {}) or {}
    return saved if isinstance(saved, dict) else {}


def set_stock_paradigm_override(canonical: str, paradigm_id: str | None) -> dict[str, str]:
    cur = get_stock_paradigm_overrides()
    key = str(canonical or "").strip().upper()
    if not key:
        return cur
    if not paradigm_id:
        cur.pop(key, None)
    else:
        cur[key] = str(paradigm_id).strip()
    set_setting(STOCK_OVERRIDES_KEY, cur)
    return cur


def resolve_stock_paradigm(
    canonical: str,
    name: str,
    ths_l1: str = "",
    ths_l2: str = "",
    request_override: str | None = None,
) -> dict[str, Any]:
    """按 显式覆写 -> 持久化个股覆写 -> 同花顺行业映射 -> 港股/名称关键词 -> 通用兜底 解析估值范式。"""
    paradigms = list_paradigms()
    by_id = {p["id"]: p for p in paradigms}

    if request_override and request_override in by_id:
        return by_id[request_override]

    overrides = get_stock_paradigm_overrides()
    ov_id = overrides.get(canonical.upper())
    if ov_id and ov_id in by_id:
        return by_id[ov_id]

    l2 = str(ths_l2 or "").strip()
    l1 = str(ths_l1 or "").strip()
    for p in paradigms:
        inds = p.get("match_ths_industries") or []
        if l2 and any(ind == l2 or ind in l2 or l2 in ind for ind in inds):
            return p
    for p in paradigms:
        inds = p.get("match_ths_industries") or []
        if l1 and any(ind == l1 or ind in l1 or l1 in ind for ind in inds):
            return p

    nm = str(name or "").strip()
    for p in paradigms:
        hints = p.get("hk_name_hints") or []
        if nm and any(h in nm for h in hints):
            return p

    return by_id.get("general_core") or paradigms[-1]
