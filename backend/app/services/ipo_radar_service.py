"""A股每周打新监控与对客转化引擎（沪深新股 + 北交所 + 可转债）：

核心设计（白盒、强熔断、零幻觉、零新增付费源）：
1. 统一东财三通道数据源 + 严格主键去重与融合：
   - 沪深新股：datacenter-web.eastmoney.com (`RPTA_APP_IPOAPPLY`)
   - 北交所新股：datacenter-web.eastmoney.com (`RPT_NEEQ_ISSUEINFO_LIST`)，按证券代码与沪深表合并去重
   - 可转债打新：datacenter-web.eastmoney.com (`RPT_BOND_CB_LIST`)，全生命周期覆盖申购/缴款/上市与老股东抢权配售
2. 破发排雷 2.0 + 强熔断 + 专业算账引擎：
   - 证券代码前缀铁律判板块（688/689科创、300/301创业、920/8/4北交、60沪主、00深主）
   - 四维破发排雷：估值折溢价（发行PE/行业PE）+ 单签缴款成本 + 募资盘子（小/中/大盘）+ 近30日破发水温；缺核心定价要素强熔断
   - 北交所打新资金计算器：参考获配股数、冻资日历（跨周末计占款天数）、撞车预警、解冻衔接逆回购提示
   - 可转债老股东抢权配售雷达：百元含权、配1手所需股数与市值、中性安全垫估算
   - 上市首日历史节奏参考：分板块近30日首日涨幅/破发/翻倍分布 + 交易所临停规则白盒提示
3. 对客转化与空窗周闭环：
   - 空窗周自动切换为《近30日打新战绩盘点 + 账户权限体检》
   - 全市场白盒模拟打新账本（单签最高/中位盈利、公开中签率统计）
   - 三类客户资产分群合规微信话术（小资金 <10万 / 成长客 10-50万 / 高净值 ≥50万），零 Token 本地直出 + AI 按需增强
"""
from __future__ import annotations

import concurrent.futures
import json
import logging
import math
import re
from datetime import date, datetime, timedelta
from statistics import median
from typing import Any

from ..db import get_setting, set_setting
from . import cache, llm, notifier
from .compliance_guard import check_advisor_compliance
from .http_pool import get_http_client
from .utils import clean_json, safe_round

log = logging.getLogger(__name__)

IPO_CONFIG_KEY = "ipo_radar_config_v1"
DATACENTER_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
HK_IPO_URL = "https://hk.eastmoney.com/ipolist.html"
HK_IPO_THS_URL = "https://data.10jqka.com.cn/ipo/xgsgyzq/hkstock/"
WEEKDAY_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

DEFAULT_IPO_COMPLIANCE_FOOTER = (
    "风险提示：以上 A 股新股与可转债申购信息均整理自公开市场数据，估值对比、资金测算与破发风险等级仅作客观参考，"
    "不构成任何申购建议或收益承诺；新股上市首日存在破发可能，请结合自身风险承受能力审慎决策。"
)

CLIENT_TIER_META: dict[str, dict[str, str]] = {
    "all": {
        "label": "通用群发版",
        "audience": "全体客户 / 微信群",
        "hook": "周度全景排期 + 缴款防弃购纪律",
    },
    "starter": {
        "label": "小资金客 (<10万)",
        "audience": "普通账户 / 新手客户",
        "hook": "零门槛可转债 + 1万市值打主板 + 底仓门票配置",
    },
    "growth": {
        "label": "成长客 (10~50万)",
        "audience": "沪深双边持仓客户",
        "hook": "创业板权限核对（10万+2年）+ 沪深市值均衡防浪费",
    },
    "hnw": {
        "label": "高净值客 (≥50万)",
        "audience": "科创/北交权限客户",
        "hook": "北交所现金冻资效率 + 抢权配售 + 解冻无缝衔接逆回购",
    },
}

_INDUSTRY_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("硅光 / 光通信", ("硅光", "光通信", "光模块", "光纤", "光器件", "激光通信")),
    ("半导体 / 芯片", ("半导体", "集成电路", "芯片", "晶圆", "封测", "光刻", "碳化硅", "功率器件")),
    ("人工智能 / 算力", ("人工智能", "大模型", "算力", "服务器", "GPU", "机器视觉", "智算")),
    ("工控 / 工业自动化", ("可编程逻辑控制器", "PLC", "工业自动化", "智能生产装备", "工业机器人", "伺服", "数控", "自动化设备")),
    ("电子材料 / 电子元件", ("电子装联", "覆铜板", "PCB", "印制电路板", "连接器", "电容器", "传感器", "电子元器件", "显示面板")),
    ("生物医药 / 创新药", ("生物药", "大分子", "创新药", "单抗", "疫苗", "制药", "化学药", "原料药", "医药研发", "中药")),
    ("医疗器械", ("医疗器械", "体外诊断", "IVD", "影像设备", "手术机器人", "康复器械", "耗材")),
    ("汽车零部件", ("汽车零部件", "车身", "底盘", "热管理", "汽车电子", "动力总成", "制动", "转向", "工装装备")),
    ("新能源 / 储能光伏", ("锂电池", "正极", "负极", "隔膜", "电解液", "储能", "光伏", "逆变器", "风电", "氢能")),
    ("电力设备 / 电网", ("变压器", "开关柜", "特高压", "配电网", "电力设备", "继电保护", "智能电表")),
    ("家电 / 办公电器", ("家用电器", "办公电器", "小家电", "厨电", "制冷", "空调", "扫地机")),
    ("新材料 / 精细化工", ("新材料", "高分子", "复合材料", "特种气体", "精细化工", "催化剂", "涂料", "胶粘剂", "树脂")),
    ("军工 / 航空航天", ("航空", "航天", "雷达", "导弹", "舰船", "无人机", "卫星", "军工")),
    ("通信设备", ("通信设备", "基站", "射频", "天线", "物联网", "路由", "交换机")),
    ("软件 / 信创", ("软件", "云计算", "网络安全", "数据库", "操作系统", "SaaS", "信息化")),
    ("高端装备 / 机械", ("液压", "泵阀", "轴承", "减速器", "机床", "压缩机", "轨道交通", "工程机械", "精密机械")),
    ("消费 / 食品零售", ("食品", "饮料", "乳制品", "调味品", "餐饮", "日化", "美妆", "服饰", "家居")),
    ("环保 / 公用事业", ("环保", "水务", "固废", "污水处理", "燃气", "电力供应")),
    ("金属 / 矿产资源", ("铜", "铝", "稀土", "黄金", "锂矿", "金属制品", "特钢", "合金")),
]


def _resolve_a_board(code: str, trade_market: str = "") -> str:
    """以证券代码前缀为第一性原理铁律判定板块，彻底规避东财 MARKET_TYPE='非科创板' 误匹配。"""
    c = str(code or "").strip()
    tm = str(trade_market or "").strip()
    if c.startswith(("688", "689")):
        return "科创板"
    if c.startswith(("300", "301")):
        return "创业板"
    if c.startswith(("920", "8", "4")) or "北交" in tm or "北京" in tm:
        return "北交所"
    if c.startswith("60"):
        return "沪市主板"
    if c.startswith(("00", "001", "002", "003")):
        return "深市主板"
    if "科创" in tm:
        return "科创板"
    if "创业" in tm:
        return "创业板"
    if "上海" in tm:
        return "沪市主板"
    return "深市主板"


def _infer_ipo_industry(main_business: str, name: str = "") -> str:
    """根据官方主营业务描述确定性识别所属细分行业板块。"""
    txt = f"{main_business or ''} {name or ''}"
    for label, kws in _INDUSTRY_RULES:
        if any(k in txt for k in kws):
            return label
    return "制造业 / 综合"


def get_ipo_radar_config() -> dict[str, Any]:
    saved = get_setting(IPO_CONFIG_KEY, {}) or {}
    return {
        "auto_sunday_push": bool(saved.get("auto_sunday_push", True)),
        "push_channels": str(saved.get("push_channels") or "auto"),
        "include_kzz": bool(saved.get("include_kzz", True)),
        "last_sent_week": str(saved.get("last_sent_week") or ""),
        "last_sent_at": str(saved.get("last_sent_at") or ""),
    }


def save_ipo_radar_config(payload: dict[str, Any]) -> dict[str, Any]:
    cur = get_ipo_radar_config()
    for k in ("auto_sunday_push", "include_kzz"):
        if k in payload and payload[k] is not None:
            cur[k] = bool(payload[k])
    if "push_channels" in payload and payload["push_channels"]:
        cur["push_channels"] = str(payload["push_channels"]).strip()
    set_setting(IPO_CONFIG_KEY, cur)
    return cur


def _mark_ipo_push_sent(week_key: str) -> None:
    cur = get_ipo_radar_config()
    cur["last_sent_week"] = week_key
    cur["last_sent_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    set_setting(IPO_CONFIG_KEY, cur)


def _to_float(val: Any) -> float | None:
    if val is None or val == "" or val == "-":
        return None
    try:
        s = str(val).replace(",", "").replace("%", "").strip()
        if not s or s == "-":
            return None
        return float(s)
    except (TypeError, ValueError):
        return None


def _norm_date(val: Any) -> str:
    if not val:
        return ""
    s = str(val).strip().replace("/", "-")
    m = re.search(r"(\d{4}-\d{1,2}-\d{1,2})", s)
    if not m:
        return ""
    parts = m.group(1).split("-")
    return f"{parts[0]}-{int(parts[1]):02d}-{int(parts[2]):02d}"


def _parse_date(s: str) -> date | None:
    if not s:
        return None
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _add_business_days(d: date, n: int) -> date:
    """按周一至周五工作日推进 n 个交易日（用于北交所 T+2 解冻日与可转债 T+2 缴款日白盒估算）。"""
    cur = d
    added = 0
    while added < n:
        cur += timedelta(days=1)
        if cur.weekday() < 5:
            added += 1
    return cur


def _get_week_bounds(today: date, week_offset: int = 0) -> tuple[date, date]:
    monday = today - timedelta(days=today.weekday()) + timedelta(days=7 * week_offset)
    sunday = monday + timedelta(days=6)
    return monday, sunday


def _weekday_label(d_str: str) -> str:
    d = _parse_date(d_str)
    if not d:
        return ""
    return f"{d.strftime('%m-%d')} {WEEKDAY_CN[d.weekday()]}"


def _derive_raise_yi(issue_num: float | None, issue_price: float | None, total_raise_funds: float | None = None) -> float | None:
    """确定性推导发行募资规模（亿元），容错东财 股 / 万股 / 元 / 万元 单位差异。"""
    if total_raise_funds is not None and total_raise_funds > 0:
        if total_raise_funds >= 1e6:
            return safe_round(total_raise_funds / 1e8, 2)
        if total_raise_funds >= 100:
            return safe_round(total_raise_funds / 1e4, 2)
        return safe_round(total_raise_funds, 2)
    if issue_num and issue_price and issue_num > 0 and issue_price > 0:
        # 东财 RPTA_APP_IPOAPPLY 中 ISSUE_NUM 通常为万股（如 2500.0）或股（如 25000000）
        shares_wan = issue_num / 1e4 if issue_num >= 1e5 else issue_num
        return safe_round(shares_wan * issue_price / 1e4, 2)
    return None


def _fetch_datacenter_rows(params: dict[str, Any], timeout: float = 10.0) -> list[dict[str, Any]]:
    resp = get_http_client().get(
        DATACENTER_URL,
        params=params,
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://data.eastmoney.com/"},
        timeout=timeout,
    )
    resp.raise_for_status()
    payload = resp.json() or {}
    if payload.get("success") is False:
        raise RuntimeError(
            f"eastmoney code={payload.get('code')}: {payload.get('message') or 'unknown error'}"
        )
    result = payload.get("result")
    if not isinstance(result, dict):
        raise RuntimeError(
            f"eastmoney empty result (code={payload.get('code')}, message={payload.get('message')})"
        )
    rows = result.get("data") or []
    return rows if isinstance(rows, list) else []


def _fetch_a_hs_ipos() -> tuple[list[dict[str, Any]], str]:
    try:
        rows = _fetch_datacenter_rows({
            "sortColumns": "APPLY_DATE,SECURITY_CODE",
            "sortTypes": "-1,-1",
            "pageSize": "60",
            "pageNumber": "1",
            "reportName": "RPTA_APP_IPOAPPLY",
            "columns": "ALL",
            "source": "WEB",
            "client": "WEB",
        })
        out: list[dict[str, Any]] = []
        for r in rows:
            code = str(r.get("SECURITY_CODE") or "").strip()
            if not code:
                continue
            market_raw = str(r.get("TRADE_MARKET") or "")
            board = _resolve_a_board(code, market_raw)

            issue_px = _to_float(r.get("ISSUE_PRICE"))
            close_px = _to_float(r.get("CLOSE_PRICE"))
            open_px = _to_float(r.get("OPEN_PRICE"))
            high_px = _to_float(r.get("HIGH_PRICE"))
            first_pct = _to_float(r.get("LD_CLOSE_CHANGE"))
            if first_pct is None and issue_px and close_px and issue_px > 0:
                first_pct = (close_px / issue_px - 1.0) * 100.0
            first_open_pct = (
                safe_round((open_px / issue_px - 1.0) * 100.0, 2)
                if (issue_px and open_px and issue_px > 0)
                else None
            )
            first_high_pct = safe_round(_to_float(r.get("LD_HIGH_CHANG")), 2)
            if first_high_pct is None and issue_px and high_px and issue_px > 0:
                first_high_pct = safe_round((high_px / issue_px - 1.0) * 100.0, 2)

            issue_num = _to_float(r.get("ISSUE_NUM"))
            total_raise = _to_float(r.get("TOTAL_RAISE_FUNDS"))
            raise_yi = _derive_raise_yi(issue_num, issue_px, total_raise)

            upper_shares = _to_float(r.get("ONLINE_APPLY_UPPER"))
            top_val = safe_round(_to_float(r.get("TOP_APPLY_MARKETCAP")), 2)
            apply_d = _norm_date(r.get("APPLY_DATE"))
            pay_d = _norm_date(r.get("BALLOT_PAY_DATE"))
            main_biz = str(r.get("MAIN_BUSINESS") or "").strip()[:180]

            out.append({
                "asset_type": "A_IPO",
                "code": code,
                "name": str(r.get("SECURITY_NAME") or "").strip(),
                "apply_code": str(r.get("APPLY_CODE") or code).strip(),
                "board": board,
                "industry": _infer_ipo_industry(main_biz, str(r.get("SECURITY_NAME") or "")),
                "issue_price": safe_round(issue_px, 2),
                "issue_pe": safe_round(_to_float(r.get("AFTER_ISSUE_PE")), 2),
                "industry_pe": safe_round(_to_float(r.get("INDUSTRY_PE_NEW")), 2),
                "raise_yi": raise_yi,
                "top_mktcap_wan": None if board == "北交所" else top_val,
                "top_cash_wan": top_val if board == "北交所" else None,
                "est_100share_cash_wan": None,
                "apply_upper_wan_shares": safe_round(upper_shares / 1e4, 2) if upper_shares else None,
                "online_lwr_pct": safe_round(_to_float(r.get("ONLINE_ISSUE_LWR")), 4),
                "apply_date": apply_d,
                "pay_date": (pay_d or apply_d) if board == "北交所" else pay_d,
                "listing_date": _norm_date(r.get("LISTING_DATE")),
                "first_day_pct": safe_round(first_pct, 2),
                "first_open_pct": first_open_pct,
                "first_high_pct": first_high_pct,
                "profit_per_lot": safe_round(_to_float(r.get("PROFIT")), 0),
                "main_business": main_biz,
            })
        return out, ("ok" if out else "empty")
    except Exception as e:  # noqa: BLE001
        log.warning("拉取东财沪深新股失败: %s", e)
        return [], f"failed: {e}"


def _fetch_a_bj_ipos() -> tuple[list[dict[str, Any]], str]:
    try:
        rows = _fetch_datacenter_rows({
            "sortColumns": "APPLY_DATE",
            "sortTypes": "-1",
            "pageSize": "40",
            "pageNumber": "1",
            "columns": "ALL",
            "reportName": "RPT_NEEQ_ISSUEINFO_LIST",
            "quoteColumns": "f14~01~SECURITY_CODE~SECURITY_NAME_ABBR",
            "source": "NEEQSELECT",
            "client": "WEB",
        })
        out: list[dict[str, Any]] = []
        for r in rows:
            code = str(r.get("SECURITY_CODE") or "").strip()
            if not code:
                continue
            issue_px = _to_float(r.get("ISSUE_PRICE"))
            first_pct = _to_float(r.get("LD_CLOSE_CHANGE"))
            top_cash = _to_float(r.get("APPLY_AMT_UPPER"))
            amt_100 = _to_float(r.get("APPLY_AMT_100"))
            upper_shares = _to_float(r.get("APPLY_NUM_UPPER"))
            upper_wan = safe_round(upper_shares / 1e4, 2) if upper_shares else None
            online_raw = _to_float(r.get("ONLINE_ISSUE_NUM"))
            if online_raw and online_raw > 0:
                online_wan = safe_round(online_raw / 1e4 if online_raw >= 1e5 else online_raw, 2)
            elif upper_wan and upper_wan > 0:
                # 北交所规则：单户网上申购上限为初始网上发行量的 5%
                online_wan = safe_round(upper_wan * 20.0, 2)
            else:
                online_wan = None
            issue_num = _to_float(r.get("ISSUE_NUM")) or _to_float(r.get("TOTAL_ISSUE_NUM"))
            total_raise = _to_float(r.get("TOTAL_RAISE_FUNDS")) or _to_float(r.get("RAISE_FUNDS"))
            raise_yi = _derive_raise_yi(issue_num, issue_px, total_raise)
            va_amt = _to_float(r.get("VA_AMT"))
            actual_frozen_yi = (
                safe_round(va_amt / 1e8, 1)
                if (va_amt is not None and va_amt > 1e6)
                else safe_round(va_amt, 1)
            )
            main_biz = str(r.get("MAIN_BUSINESS") or "").strip()[:180]
            name = str(r.get("SECURITY_NAME_ABBR") or "").strip()
            out.append({
                "asset_type": "A_IPO",
                "code": code,
                "name": name,
                "apply_code": str(r.get("APPLY_CODE") or code).strip(),
                "board": "北交所",
                "industry": _infer_ipo_industry(main_biz, name),
                "issue_price": safe_round(issue_px, 2),
                "issue_pe": safe_round(_to_float(r.get("ISSUE_PE_RATIO")), 2),
                "industry_pe": safe_round(_to_float(r.get("INDUSTRY_PE_RATIO")), 2),
                "raise_yi": raise_yi,
                "top_mktcap_wan": None,
                "top_cash_wan": safe_round(top_cash / 1e4, 1) if top_cash and top_cash > 10000 else safe_round(top_cash, 1),
                "est_100share_cash_wan": safe_round(amt_100 / 1e4, 1) if amt_100 and amt_100 > 10000 else safe_round(amt_100, 1),
                "apply_upper_wan_shares": upper_wan,
                "online_issue_wan_shares": online_wan,
                "actual_frozen_yi": actual_frozen_yi,
                "online_lwr_pct": safe_round(_to_float(r.get("ONLINE_ISSUE_LWR")), 4),
                "apply_date": _norm_date(r.get("APPLY_DATE")),
                "pay_date": _norm_date(r.get("ONLINE_PAY_DATE") or r.get("APPLY_DATE")),
                "listing_date": _norm_date(r.get("SELECT_LISTING_DATE")),
                "first_day_pct": safe_round(first_pct, 2),
                "first_open_pct": None,
                "first_high_pct": None,
                "profit_per_lot": safe_round(_to_float(r.get("PER_SHARES_INCOME")), 0),
                "main_business": main_biz,
            })
        return out, ("ok" if out else "empty")
    except Exception as e:  # noqa: BLE001
        log.warning("拉取东财北交所新股失败: %s", e)
        return [], f"failed: {e}"


def _merge_a_ipos(hs_rows: list[dict[str, Any]], bj_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按证券代码权威融合去重：北交所以北交所专表为主，用总表回填缺失字段，彻底杜绝重复与口径打架。"""
    merged: dict[str, dict[str, Any]] = {}
    for r in bj_rows:
        code = str(r.get("code") or "").strip()
        if code:
            merged[code] = dict(r)

    backfill_keys = (
        "issue_price",
        "issue_pe",
        "industry_pe",
        "raise_yi",
        "listing_date",
        "first_day_pct",
        "first_open_pct",
        "first_high_pct",
        "profit_per_lot",
        "main_business",
        "online_lwr_pct",
    )
    for r in hs_rows:
        code = str(r.get("code") or "").strip()
        if not code:
            continue
        if code in merged:
            cur = merged[code]
            for k in backfill_keys:
                if (cur.get(k) is None or cur.get(k) == "") and r.get(k) not in (None, ""):
                    cur[k] = r[k]
            if (not cur.get("industry") or cur.get("industry") == "制造业 / 综合") and cur.get("main_business"):
                cur["industry"] = _infer_ipo_industry(cur["main_business"], cur.get("name") or "")
        else:
            merged[code] = dict(r)

    return sorted(merged.values(), key=lambda x: (x.get("apply_date") or "", x.get("code") or ""), reverse=True)


def _fetch_kzz_list() -> tuple[list[dict[str, Any]], str]:
    try:
        rows = _fetch_datacenter_rows({
            "sortColumns": "PUBLIC_START_DATE",
            "sortTypes": "-1",
            "pageSize": "40",
            "pageNumber": "1",
            "reportName": "RPT_BOND_CB_LIST",
            "columns": "ALL",
            "quoteColumns": (
                "f2~01~CONVERT_STOCK_CODE~CONVERT_STOCK_PRICE,"
                "f235~10~SECURITY_CODE~TRANSFER_PRICE,"
                "f236~10~SECURITY_CODE~TRANSFER_VALUE,"
                "f2~10~SECURITY_CODE~CURRENT_BOND_PRICE,"
                "f237~10~SECURITY_CODE~TRANSFER_PREMIUM_RATIO"
            ),
            "source": "WEB",
            "client": "WEB",
        })
        out: list[dict[str, Any]] = []
        for r in rows:
            apply_d = _norm_date(r.get("PUBLIC_START_DATE"))
            pay_d = ""
            ad = _parse_date(apply_d)
            if ad:
                pay_d = _add_business_days(ad, 2).strftime("%Y-%m-%d")
            out.append({
                "asset_type": "KZZ",
                "code": str(r.get("SECURITY_CODE") or "").strip(),
                "name": str(r.get("SECURITY_NAME_ABBR") or "").strip(),
                "apply_code": str(r.get("CORRECODE") or r.get("SECURITY_CODE") or "").strip(),
                "stock_code": str(r.get("CONVERT_STOCK_CODE") or "").strip(),
                "stock_name": str(r.get("SECURITY_SHORT_NAME") or "").strip(),
                "stock_price": safe_round(_to_float(r.get("CONVERT_STOCK_PRICE")), 2),
                "rating": str(r.get("RATING") or "待披露").strip(),
                "issue_scale_yi": safe_round(_to_float(r.get("ACTUAL_ISSUE_SCALE")), 2),
                "transfer_price": safe_round(_to_float(r.get("TRANSFER_PRICE")), 2),
                "transfer_value": safe_round(_to_float(r.get("TRANSFER_VALUE")), 2),
                "premium_pct": safe_round(_to_float(r.get("TRANSFER_PREMIUM_RATIO")), 2),
                "ration_per_share": safe_round(_to_float(r.get("RATION")), 4),
                "equity_record_date": _norm_date(r.get("EQUITY_RECORD_DATE")),
                "online_lwr_pct": safe_round(_to_float(r.get("ONLINE_GENERAL_LWR")), 5),
                "apply_date": apply_d,
                "pay_date": pay_d,
                "listing_date": _norm_date(r.get("LISTING_DATE")),
            })
        return out, ("ok" if out else "empty")
    except Exception as e:  # noqa: BLE001
        log.warning("拉取东财可转债打新失败: %s", e)
        return [], f"failed: {e}"


def _parse_hk_em_html(html: str) -> list[dict[str, Any]]:
    rows_html = re.findall(r"<tr[^>]*>(.*?)</tr>", html, flags=re.S | re.I)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for tr in rows_html:
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S | re.I)
        if len(tds) < 8:
            continue
        clean = [re.sub(r"<[^>]+>", "", td).strip().replace("\xa0", " ") for td in tds]
        code = re.sub(r"\D+", "", clean[1])
        if not code or len(code) != 5 or code in seen:
            continue
        seen.add(code)
        name = clean[2].strip()
        price_range = clean[3].strip()
        offer_shares = clean[4].strip()
        raise_hkd = clean[5].strip()
        apply_date = _norm_date(clean[6])
        listing_date = _norm_date(clean[7])
        out.append({
            "asset_type": "HK_IPO",
            "code": code,
            "canonical": f"HK:{code}",
            "name": name,
            "price_range_hkd": price_range if price_range and price_range != "-" else "待定",
            "offer_shares": offer_shares if offer_shares and offer_shares != "-" else "--",
            "raise_hkd": raise_hkd if raise_hkd and raise_hkd != "-" else "--",
            "apply_date": apply_date,
            "listing_date": listing_date,
        })
        if len(out) >= 35:
            break
    return out


def _fetch_hk_ipos() -> tuple[list[dict[str, Any]], str]:
    """保留港股 HTML 解析工具函数以兼容既有单测（主工作台聚焦 A股/北交所/可转债）。"""
    em_err = ""
    try:
        resp = get_http_client().get(
            HK_IPO_URL,
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=10.0,
        )
        resp.raise_for_status()
        raw_bytes = getattr(resp, "content", None)
        if isinstance(raw_bytes, (bytes, bytearray)):
            try:
                html = raw_bytes.decode("utf-8")
            except UnicodeDecodeError:
                html = raw_bytes.decode("gb18030", errors="replace")
        else:
            html = str(resp.text or "")

        out = _parse_hk_em_html(html)
        if out:
            return out, "ok"
    except Exception as e:  # noqa: BLE001
        em_err = str(e)
        log.warning("拉取东财港股新股失败，尝试同花顺港股表兜底: %s", e)

    try:
        resp2 = get_http_client().get(
            HK_IPO_THS_URL,
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=10.0,
        )
        resp2.raise_for_status()
        html2 = str(resp2.text or "")
        rows_html = re.findall(r"<tr[^>]*>(.*?)</tr>", html2, flags=re.S | re.I)
        out2: list[dict[str, Any]] = []
        seen2: set[str] = set()
        for tr in rows_html:
            tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S | re.I)
            if len(tds) < 6:
                continue
            clean = [re.sub(r"<[^>]+>", "", td).strip().replace("\xa0", " ") for td in tds]
            code = re.sub(r"\D+", "", clean[0])
            if not code or len(code) != 5 or code in seen2:
                continue
            seen2.add(code)
            dates = [d for d in (_norm_date(c) for c in clean) if d]
            out2.append({
                "asset_type": "HK_IPO",
                "code": code,
                "canonical": f"HK:{code}",
                "name": clean[1].strip(),
                "price_range_hkd": clean[2].strip() if len(clean) > 2 and clean[2].strip() else "待定",
                "offer_shares": "--",
                "raise_hkd": "--",
                "apply_date": dates[0] if dates else "",
                "listing_date": dates[-1] if len(dates) >= 2 else "",
            })
            if len(out2) >= 35:
                break
        if out2:
            return out2, "ok"
        return [], (f"failed: {em_err}" if em_err else "empty")
    except Exception as e2:  # noqa: BLE001
        log.warning("同花顺港股新股兜底失败: %s", e2)
        return [], f"failed: {em_err or e2}"


def _build_thermometer_30d(a_items: list[dict[str, Any]], today: date) -> dict[str, Any]:
    cutoff = today - timedelta(days=35)
    listed = [
        it for it in a_items
        if it.get("first_day_pct") is not None and _parse_date(it.get("listing_date") or "") is not None
    ]
    recent = [it for it in listed if (_parse_date(it["listing_date"]) or date.min) >= cutoff]
    if len(recent) < 5:
        recent = listed[:12]

    if not recent:
        return {
            "sample_count": 0,
            "break_count": 0,
            "break_rate_pct": None,
            "median_first_day_pct": None,
            "avg_first_day_pct": None,
            "median_profit_yuan": None,
            "temp_level": "unknown",
            "temp_label": "近期上市样本不足",
            "recent_listed": [],
        }

    pcts = [float(it["first_day_pct"]) for it in recent]
    profits = [float(it["profit_per_lot"]) for it in recent if it.get("profit_per_lot") is not None]
    break_cnt = sum(1 for p in pcts if p < 0)
    break_rate = safe_round(break_cnt / len(pcts) * 100.0, 1)
    med_pct = safe_round(median(pcts), 1)
    avg_pct = safe_round(sum(pcts) / len(pcts), 1)
    med_profit = safe_round(median(profits), 0) if profits else None

    if break_rate == 0 and (med_pct or 0) >= 80:
        t_level, t_label = "hot", "零破发 · 情绪火热"
    elif (break_rate or 0) <= 10 and (med_pct or 0) >= 30:
        t_level, t_label = "warm", "低破发 · 赚钱效应温和"
    elif (break_rate or 0) <= 25:
        t_level, t_label = "neutral", "分化震荡 · 精选估值"
    else:
        t_level, t_label = "cold", "破发偏高 · 严控高价高PE"

    return {
        "sample_count": len(recent),
        "break_count": break_cnt,
        "break_rate_pct": break_rate,
        "median_first_day_pct": med_pct,
        "avg_first_day_pct": avg_pct,
        "median_profit_yuan": med_profit,
        "temp_level": t_level,
        "temp_label": t_label,
        "recent_listed": recent[:8],
    }


def _build_listing_rhythm_stats(a_items: list[dict[str, Any]]) -> dict[str, Any]:
    """上市首日历史节奏参考（按板块统计近样本首日涨跌分布 + 交易所临停规则白盒说明）。"""
    listed = [
        it for it in a_items
        if it.get("first_day_pct") is not None and _parse_date(it.get("listing_date") or "") is not None
    ]
    buckets: dict[str, list[dict[str, Any]]] = {
        "沪深主板": [],
        "创业板": [],
        "科创板": [],
        "北交所": [],
    }
    for it in listed[:30]:
        b = str(it.get("board") or "")
        if b in ("沪市主板", "深市主板"):
            buckets["沪深主板"].append(it)
        elif b in buckets:
            buckets[b].append(it)

    by_board: list[dict[str, Any]] = []
    for label, rows in buckets.items():
        if not rows:
            by_board.append({
                "board": label,
                "sample_count": 0,
                "break_rate_pct": None,
                "median_first_day_pct": None,
                "over_100_rate_pct": None,
                "median_profit_yuan": None,
                "fade_from_open_rate_pct": None,
            })
            continue
        pcts = [float(r["first_day_pct"]) for r in rows]
        profits = [float(r["profit_per_lot"]) for r in rows if r.get("profit_per_lot") is not None]
        open_pairs = [
            (float(r["first_open_pct"]), float(r["first_day_pct"]))
            for r in rows
            if r.get("first_open_pct") is not None
        ]
        fade_rate = (
            safe_round(sum(1 for op, cl in open_pairs if cl < op) / len(open_pairs) * 100.0, 1)
            if open_pairs
            else None
        )
        by_board.append({
            "board": label,
            "sample_count": len(rows),
            "break_rate_pct": safe_round(sum(1 for p in pcts if p < 0) / len(pcts) * 100.0, 1),
            "median_first_day_pct": safe_round(median(pcts), 1),
            "over_100_rate_pct": safe_round(sum(1 for p in pcts if p >= 100.0) / len(pcts) * 100.0, 1),
            "median_profit_yuan": safe_round(median(profits), 0) if profits else None,
            "fade_from_open_rate_pct": fade_rate,
        })

    return {
        "by_board": by_board,
        "trading_rules": [
            "全面注册制下，沪深主板/科创/创业板新股上市前 5 个交易日不设涨跌幅限制；北交所新股上市首日不设涨跌幅限制（次日起 ±30%）。",
            "盘中较当日开盘价首次上涨或下跌达到或超过 30%、60% 时，各临时停牌 10 分钟（复牌时进行集合竞价）。",
            "历史统计仅作首日节奏客观观察参考，不构成任何卖出时点指令。",
        ],
    }


def _build_sim_ledger_and_empty_review(a_items: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    """构建全市场白盒模拟打新账本 + 空窗周复盘素材（近30日大肉签/警示样本/账户体检清单）。"""
    listed = [
        it for it in a_items
        if it.get("first_day_pct") is not None and _parse_date(it.get("listing_date") or "") is not None
    ]
    sample = listed[:25]
    with_profit = [it for it in sample if it.get("profit_per_lot") is not None]
    with_lwr = [it for it in sample if it.get("online_lwr_pct") is not None and float(it["online_lwr_pct"]) > 0]

    top_winners = sorted(
        with_profit,
        key=lambda x: float(x["profit_per_lot"]),
        reverse=True,
    )[:3]
    worst_cases = sorted(
        sample,
        key=lambda x: float(x["first_day_pct"]),
    )[:2]

    max_p = top_winners[0] if top_winners else None
    profits = [float(x["profit_per_lot"]) for x in with_profit]
    lwrs = [float(x["online_lwr_pct"]) for x in with_lwr]

    # 白盒理论期望值：假设每只沪深新股获得 10 个配号（对应约 10 万底仓市值），累加 (中签率/100 * 10 * 单签盈利)
    ev_pairs = [
        (float(x["online_lwr_pct"]) / 100.0) * 10.0 * float(x["profit_per_lot"])
        for x in sample
        if x.get("board") != "北交所"
        and x.get("online_lwr_pct") is not None
        and x.get("profit_per_lot") is not None
    ]

    sim_ledger = {
        "sample_count": len(sample),
        "max_profit_yuan": safe_round(max_p["profit_per_lot"], 0) if max_p else None,
        "max_profit_name": max_p["name"] if max_p else "",
        "max_profit_board": max_p["board"] if max_p else "",
        "median_profit_yuan": safe_round(median(profits), 0) if profits else None,
        "avg_lwr_pct": safe_round(sum(lwrs) / len(lwrs), 4) if lwrs else None,
        "theoretical_ev_10w_yuan": safe_round(sum(ev_pairs), 0) if ev_pairs else None,
        "formula_note": "基于近期已上市样本的公开中签率与首日收盘盈利估算（按 10 万市值约 10 个配号测算理论期望，实际中签具有随机性）。",
    }

    empty_week_review = {
        "top_winners": [
            {
                "code": w["code"],
                "name": w["name"],
                "board": w["board"],
                "listing_date": w["listing_date"],
                "first_day_pct": w["first_day_pct"],
                "profit_per_lot": w["profit_per_lot"],
            }
            for w in top_winners
        ],
        "worst_cases": [
            {
                "code": w["code"],
                "name": w["name"],
                "board": w["board"],
                "listing_date": w["listing_date"],
                "first_day_pct": w["first_day_pct"],
                "profit_per_lot": w.get("profit_per_lot"),
            }
            for w in worst_cases
        ],
        "account_checklist": [
            "检查沪深底仓分布：避免单边满仓导致另一市场新股无市值可打（沪深市值分开计算）。",
            "核对板块权限：资产满 10 万 + 2 年交易经验可开创业板；满 50 万 + 2 年可开科创板与北交所。",
            "核查弃购记录：12 个月内累计放弃认购 3 次将被限制打新 6 个月，记得开启中签短信提醒。",
        ],
    }
    return sim_ledger, empty_week_review


def _calc_bse_tier_estimate(
    budget_wan: float,
    ref_100: float | None,
    px: float | None,
    ref_first_day_pct: float | None,
    freeze_days: int,
) -> dict[str, Any]:
    """白盒测算单个资金档位在北交所单只新股上的估算获配、参考收益与年化。"""
    est_shares: int | None = None
    short_hint = "待披露百股线"
    allot_hint = "缺少历史冻资参考，建议按发行价与顶格额度自行规划"
    est_profit_yuan: float | None = None
    est_ann_pct: float | None = None

    if ref_100 and ref_100 > 0:
        raw_lots = budget_wan / float(ref_100)
        if raw_lots >= 1.0:
            est_shares = int(math.floor(raw_lots)) * 100
            rem_ratio = raw_lots - math.floor(raw_lots)
            short_hint = f"{est_shares}股" + ("+冲碎股" if rem_ratio >= 0.55 else "正股")
            allot_hint = (
                f"参考可获配 {est_shares} 股正股"
                + ("（资金余量较高，有冲刺 +100 股碎股机会）" if rem_ratio >= 0.55 else "（稳拿正股档位）")
            )
        else:
            est_shares = 0
            shortfall = safe_round(float(ref_100) - budget_wan, 1)
            short_hint = f"差约{shortfall}万"
            allot_hint = f"低于参考百股线（约差 {shortfall} 万），可能较难稳拿 100 股正股"

        if px and est_shares and est_shares > 0 and ref_first_day_pct is not None:
            est_profit_yuan = safe_round(est_shares * float(px) * (float(ref_first_day_pct) / 100.0), 0)
            if est_profit_yuan is not None and freeze_days > 0:
                est_ann_pct = safe_round((est_profit_yuan / (budget_wan * 10000.0)) * (365.0 / freeze_days) * 100.0, 1)

    return {
        "budget_wan": safe_round(budget_wan, 1),
        "est_allot_shares": est_shares,
        "short_hint": short_hint,
        "allot_hint": allot_hint,
        "est_profit_yuan": est_profit_yuan,
        "est_annualized_pct": est_ann_pct,
    }


def _cap_cash_wan(val: float | None, top_cash_wan: float | None) -> float | None:
    if val is None:
        return None
    if top_cash_wan is not None and float(top_cash_wan) > 0:
        return safe_round(min(float(val), float(top_cash_wan)), 1)
    return safe_round(float(val), 1)


def compute_bse_cash_plan(
    a_enriched: list[dict[str, Any]],
    *,
    budget_wan: float = 100.0,
    thermo: dict[str, Any] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """北交所打新资金门槛与效率引擎（未定价强熔断 + 小盘顶格封顶/全员碎股识别 + 常规盘百股门槛反推）。"""
    today = today or datetime.now().date()
    today_s = today.strftime("%Y-%m-%d")
    budget_wan = max(1.0, float(budget_wan or 100.0))

    bse_all = [it for it in a_enriched if it.get("board") == "北交所"]

    # 1. 从近期已发北交样本提取：实际百股门槛中位数 & 常规盘总冻资中位数（亿元）
    hist_100: list[float] = []
    hist_total_frozen_regular: list[float] = []
    hist_total_frozen_all: list[float] = []
    for it in bse_all:
        amt100 = it.get("est_100share_cash_wan")
        px = it.get("issue_price")
        lwr = it.get("online_lwr_pct")
        top_c = it.get("top_cash_wan")
        if amt100 is not None and float(amt100) > 0:
            if top_c is None or float(amt100) <= float(top_c):
                hist_100.append(float(amt100))
        elif px and lwr and float(px) > 0 and float(lwr) > 0:
            val100 = float(px) / float(lwr)
            if top_c is None or val100 <= float(top_c):
                hist_100.append(val100)

        total_yi: float | None = None
        if it.get("actual_frozen_yi") and float(it["actual_frozen_yi"]) > 0:
            total_yi = float(it["actual_frozen_yi"])
        else:
            online_wan = it.get("online_issue_wan_shares") or (
                float(it["apply_upper_wan_shares"]) * 20.0
                if it.get("apply_upper_wan_shares") and float(it["apply_upper_wan_shares"]) > 0
                else None
            )
            if online_wan and px and lwr and float(online_wan) > 0 and float(px) > 0 and float(lwr) > 0:
                total_yi = (float(online_wan) * float(px)) / (float(lwr) * 100.0)

        if total_yi and total_yi > 0:
            hist_total_frozen_all.append(total_yi)
            # 剔除被超小顶格严重截断的样本（如顶格 < 800 万），避免拉偏常规盘基准
            if top_c is None or float(top_c) >= 800.0:
                hist_total_frozen_regular.append(total_yi)

    frozen_pool = hist_total_frozen_regular if len(hist_total_frozen_regular) >= 2 else hist_total_frozen_all
    benchmark_100_wan = safe_round(median(hist_100[:10]), 1) if hist_100 else None
    benchmark_total_frozen_yi = safe_round(median(frozen_pool[:10]), 0) if frozen_pool else None

    bse_pcts = [
        float(it["first_day_pct"])
        for it in bse_all
        if it.get("first_day_pct") is not None
    ]
    ref_first_day_pct = (
        safe_round(median(bse_pcts[:10]), 1)
        if bse_pcts
        else safe_round((thermo or {}).get("median_first_day_pct"), 1)
    )

    upcoming = [
        it for it in bse_all
        if (it.get("apply_date") or "") >= today_s
    ]
    upcoming.sort(key=lambda x: (x.get("apply_date") or "", x.get("code") or ""))

    plans: list[dict[str, Any]] = []
    windows: list[tuple[str, date, date]] = []

    for it in upcoming[:8]:
        ad = _parse_date(it.get("apply_date") or "")
        unfreeze_d = _add_business_days(ad, 2) if ad else None
        freeze_days = (unfreeze_d - ad).days if (ad and unfreeze_d) else 2
        if ad and unfreeze_d:
            windows.append((it["name"], ad, unfreeze_d))

        px = it.get("issue_price")
        upper_wan = it.get("apply_upper_wan_shares")
        top_cash_wan = it.get("top_cash_wan")
        if top_cash_wan is None and px and upper_wan and float(px) > 0 and float(upper_wan) > 0:
            top_cash_wan = safe_round(float(px) * float(upper_wan), 1)

        online_wan = it.get("online_issue_wan_shares") or (
            safe_round(float(upper_wan) * 20.0, 2)
            if upper_wan and float(upper_wan) > 0
            else None
        )
        has_official_100 = bool(it.get("est_100share_cash_wan") and float(it["est_100share_cash_wan"]) > 0)

        # 三分支白盒判定：pending_price（未定价强熔断） / fractional_cap（小盘顶格封顶·全员碎股） / normal（常规盘）
        min_cash_100_wan: float | None = None
        min_cash_100_low_wan: float | None = None
        min_cash_100_high_wan: float | None = None
        cash_100_plus_wan: float | None = None
        cash_200_wan: float | None = None
        threshold_mode = "normal"
        override_allot_hint: str | None = None

        if not has_official_100 and (px is None or top_cash_wan is None):
            threshold_mode = "pending_price"
            ref_100_source = "发行价待披露 · 暂不测算"
            small_hint = (
                "（网上盘子偏小，定价后大概率触发顶格封顶/拼碎股）"
                if (online_wan and float(online_wan) < 500.0)
                else ""
            )
            if online_wan and upper_wan:
                formula_note = (
                    f"网上发行约 {online_wan} 万股（单户上限 {upper_wan} 万股），发行价与顶格资金公布后自动测算百股门槛{small_hint}"
                )
                override_allot_hint = f"发行价待披露（单户上限 {upper_wan} 万股），定价后自动测算{small_hint}"
            elif online_wan:
                formula_note = f"网上发行约 {online_wan} 万股，发行价与顶格资金公布后自动测算百股门槛{small_hint}"
                override_allot_hint = f"发行价待披露，定价后自动测算{small_hint}"
            else:
                formula_note = "发行价与顶格资金尚未披露，按强熔断规则暂不输出资金门槛测算"
                override_allot_hint = "发行价尚未披露，定价后自动测算"
        else:
            if has_official_100:
                raw_min_100 = float(it["est_100share_cash_wan"])
                ref_100_source = "标的参考百股线"
                formula_note = f"取东财公开百股参考线约 {safe_round(raw_min_100, 1)} 万（实际随申购总冻资浮动）"
            elif online_wan and float(online_wan) > 0 and benchmark_total_frozen_yi and float(benchmark_total_frozen_yi) > 0:
                raw_min_100 = (float(benchmark_total_frozen_yi) * 10000.0) / (float(online_wan) * 100.0)
                ref_100_source = "按发行盘子+近期冻资反推"
                formula_note = (
                    f"按近期常规盘总冻资中位约 {int(benchmark_total_frozen_yi)} 亿 ÷ 本次网上发行 {online_wan} 万股 × 100 股反推"
                )
            elif benchmark_100_wan:
                raw_min_100 = float(benchmark_100_wan)
                ref_100_source = "近10只北交中位参考"
                formula_note = f"暂未披露网上发行股数，暂取近10只北交所百股门槛中位约 {benchmark_100_wan} 万作参考"
            else:
                raw_min_100 = None
                ref_100_source = "暂缺"
                formula_note = "发行盘子与历史百股参考线暂缺，待交易所披露网上发行股数后自动测算"

            if raw_min_100 is not None and top_cash_wan is not None and raw_min_100 > float(top_cash_wan):
                threshold_mode = "fractional_cap"
                ref_100_source = "小盘顶格封顶 · 全员拼碎股"
                formula_note = (
                    f"单户顶格仅约 {top_cash_wan} 万（网上发行 {online_wan or '--'} 万股），"
                    "理论正股百股线高于顶格上限，全市场冻资将被顶格截断，不存在稳正股/200股档位"
                )
                override_allot_hint = f"全员碎股局：单户顶格约 {top_cash_wan} 万，最多顶格申购拼 100 股碎股"
            elif raw_min_100 is not None:
                threshold_mode = "normal"
                min_cash_100_wan = safe_round(raw_min_100, 1)
                min_cash_100_low_wan = _cap_cash_wan(raw_min_100 * 0.85, top_cash_wan)
                min_cash_100_high_wan = _cap_cash_wan(raw_min_100 * 1.20, top_cash_wan)
                if top_cash_wan is None or raw_min_100 * 1.35 <= float(top_cash_wan):
                    cash_100_plus_wan = safe_round(raw_min_100 * 1.35, 1)
                if top_cash_wan is None or raw_min_100 * 2.0 <= float(top_cash_wan):
                    cash_200_wan = safe_round(raw_min_100 * 2.0, 1)

        est_100_profit_yuan = (
            safe_round(100.0 * float(px) * (float(ref_first_day_pct) / 100.0), 0)
            if (px and ref_first_day_pct is not None)
            else None
        )

        ref_100 = min_cash_100_wan
        cur_est = _calc_bse_tier_estimate(budget_wan, ref_100, px, ref_first_day_pct, freeze_days)
        if override_allot_hint:
            cur_est["allot_hint"] = override_allot_hint
        tier_matrix = [
            _calc_bse_tier_estimate(tier_b, ref_100, px, ref_first_day_pct, freeze_days)
            for tier_b in (100.0, 200.0, 500.0)
        ]

        plans.append({
            "code": it["code"],
            "name": it["name"],
            "apply_date": it.get("apply_date") or "",
            "apply_label": _weekday_label(it.get("apply_date") or ""),
            "unfreeze_date": unfreeze_d.strftime("%Y-%m-%d") if unfreeze_d else "",
            "unfreeze_label": _weekday_label(unfreeze_d.strftime("%Y-%m-%d")) if unfreeze_d else "",
            "freeze_days": freeze_days,
            "issue_price": px,
            "apply_upper_wan_shares": upper_wan,
            "online_issue_wan_shares": online_wan,
            "top_cash_wan": top_cash_wan,
            "threshold_mode": threshold_mode,
            "min_cash_100_wan": min_cash_100_wan,
            "min_cash_100_low_wan": min_cash_100_low_wan,
            "min_cash_100_high_wan": min_cash_100_high_wan,
            "cash_100_plus_wan": cash_100_plus_wan,
            "cash_200_wan": cash_200_wan,
            "est_100_profit_yuan": est_100_profit_yuan,
            "min_cash_formula_note": formula_note,
            "ref_100share_cash_wan": ref_100,
            "ref_100share_source": ref_100_source,
            "est_allot_shares": cur_est["est_allot_shares"],
            "allot_hint": cur_est["allot_hint"],
            "est_profit_yuan": cur_est["est_profit_yuan"],
            "est_annualized_pct": cur_est["est_annualized_pct"],
            "tier_matrix": tier_matrix,
            "reverse_repo_tip": (
                f"{_weekday_label(unfreeze_d.strftime('%Y-%m-%d'))} 资金解冻后，15:00 前可无缝衔接国债逆回购或现金理财，避免闲置"
                if unfreeze_d
                else "解冻当日可及时衔接国债逆回购"
            ),
        })

    # 检测同周两只北交所新股冻资窗口是否撞车
    clash_warnings: list[str] = []
    for i in range(len(windows)):
        for j in range(i + 1, len(windows)):
            n1, s1, e1 = windows[i]
            n2, s2, e2 = windows[j]
            if s1 < e2 and s2 < e1:
                clash_warnings.append(
                    f"资金撞车提示：「{n1}」（{s1.strftime('%m-%d')}~{e1.strftime('%m-%d')}）与「{n2}」（{s2.strftime('%m-%d')}~{e2.strftime('%m-%d')}）冻资期重叠，同一笔现金不可复用，建议优先集中冲一只正股档位。"
                )

    return {
        "budget_wan": safe_round(budget_wan, 1),
        "benchmark_100share_cash_wan": benchmark_100_wan,
        "benchmark_total_frozen_yi": benchmark_total_frozen_yi,
        "ref_first_day_pct": ref_first_day_pct,
        "upcoming_count": len(plans),
        "plans": plans,
        "clash_warnings": clash_warnings,
        "disclaimer": "「中100股最少需冻资金」按标的网上发行股数与近期常规盘总冻资中位白盒反推；未定价标的强熔断暂不测算，超小盘顶格封顶标的按全员拼碎股提示，实际获配以登记结算公司结果为准，不构成收益承诺。",
    }


def _classify_cn_stage(apply_date: str, pay_date: str, listing_date: str, today_str: str) -> tuple[str, str]:
    """严格确定性生命周期状态机：绝不把上市日期待定的未上市新股错判为已上市，绝不把今日上市错判为待上市。"""
    if apply_date == today_str:
        return "apply_today", "今日申购"
    if pay_date == today_str and pay_date != apply_date:
        return "pay_today", "今日缴款"
    if listing_date == today_str:
        return "listing_today", "今日上市"
    if apply_date and apply_date > today_str:
        return "apply_upcoming", "待申购"
    if pay_date and pay_date > today_str:
        return "pay_upcoming", "待缴款"
    if listing_date and listing_date > today_str:
        return "listing_soon", "待上市"
    if not listing_date:
        return "listing_tbd", "待上市(待定)"
    return "listed_recent", "已上市"


def _enrich_a_ipo(item: dict[str, Any], thermo: dict[str, Any], today: date) -> dict[str, Any]:
    pe = item.get("issue_pe")
    ind_pe = item.get("industry_pe")
    px = item.get("issue_price")
    raise_yi = item.get("raise_yi")
    code = str(item.get("code") or "").strip()
    board = _resolve_a_board(code, str(item.get("board") or ""))
    main_biz = str(item.get("main_business") or "").strip()
    industry = str(item.get("industry") or "").strip() or _infer_ipo_industry(main_biz, str(item.get("name") or ""))

    lot_shares = 100 if board == "北交所" else 500
    lot_cost_yuan = safe_round(float(px) * lot_shares, 0) if px is not None else None

    scale_tag = ""
    if raise_yi is not None:
        if raise_yi < 5.0:
            scale_tag = f"小盘稀缺({raise_yi}亿)"
        elif raise_yi < 20.0:
            scale_tag = f"中盘发行({raise_yi}亿)"
        else:
            scale_tag = f"大盘募资({raise_yi}亿)"

    pe_ratio = safe_round(pe / ind_pe, 2) if (pe and ind_pe and ind_pe > 0) else None
    data_complete = (px is not None) and (pe_ratio is not None)
    risk_score = 0
    risk_reasons: list[str] = []
    profile_tags: list[str] = []

    if board == "北交所":
        profile_tags.append("北交所现金冻资")
    elif board in ("科创板", "创业板"):
        profile_tags.append("双创高波动")

    if scale_tag:
        profile_tags.append(scale_tag)

    if pe_ratio is not None:
        if pe_ratio <= 0.8:
            val_status, val_label = "green", f"较行业折价 ({pe_ratio:.2f}x)"
            profile_tags.append("显著折价")
        elif pe_ratio <= 1.2:
            val_status, val_label = "yellow", f"估值接近行业 ({pe_ratio:.2f}x)"
            risk_score += 1
        else:
            val_status, val_label = "red", f"高于行业均值 ({pe_ratio:.2f}x)"
            risk_score += 2
            risk_reasons.append(f"发行PE({pe}x)高于行业({ind_pe}x)")
            profile_tags.append("溢价发行")
    elif px is not None and pe is None:
        val_status, val_label = "neutral", "未盈利/未披露PE"
    else:
        val_status, val_label = "neutral", "发行PE/行业PE待披露"

    if px is not None and px >= 60:
        risk_score += 2
        risk_reasons.append(f"绝对发行价偏高(¥{px})，单签缴款约 ¥{int(lot_cost_yuan or 0):,}")
        profile_tags.append("高单签成本")
    elif px is not None and px >= 35:
        risk_score += 1
        risk_reasons.append(f"中高价发行(¥{px}，单签约 ¥{int(lot_cost_yuan or 0):,})")
        if px >= 50:
            profile_tags.append("高单签成本")

    if raise_yi is not None and raise_yi >= 25.0 and (pe_ratio is not None and pe_ratio > 1.0):
        risk_score += 1
        risk_reasons.append(f"募资规模较大({raise_yi}亿)且估值无折价，首日抛压相对偏重")

    if (thermo.get("break_rate_pct") or 0) >= 20:
        risk_score += 1
        risk_reasons.append(f"近期新股破发率偏高({thermo['break_rate_pct']}%)")

    # 强熔断：发行价、发行PE或行业PE任一关键定价要素缺失时，严禁落入“破发风险较低”
    if not data_complete:
        missing_fields: list[str] = []
        if px is None:
            missing_fields.append("发行价")
        if pe is None:
            missing_fields.append("发行PE")
        if ind_pe is None or (ind_pe is not None and ind_pe <= 0):
            missing_fields.append("行业PE")
        risk_level = "unknown"
        risk_label = f"{'/'.join(missing_fields[:2])}暂缺·暂不分级"
        tier_code = "data_missing"
        tier_label = "估值要素暂缺"
        profile_tags.insert(0, "估值暂缺")
        risk_reasons.insert(0, f"缺少{'、'.join(missing_fields)}，按强熔断规则暂不输出破发分级")
    elif risk_score >= 3:
        risk_level, risk_label = "high", "高价/高PE·破发预警"
        tier_code, tier_label = "cautious_high_val", "偏贵/高价预警"
    elif risk_score >= 1:
        risk_level, risk_label = "medium", "估值中性·常规跟踪"
        tier_code, tier_label = "neutral_track", "合理估值·常规跟踪"
    else:
        risk_level, risk_label = "low", "折价发行·低破发特征"
        tier_code, tier_label = "discount_low_risk", "低估折价·低破发"

    if board == "北交所":
        cash_val = item.get("top_cash_wan") or item.get("top_mktcap_wan")
        cash_hint = f"顶格需备现金约 {cash_val} 万元" if cash_val else "需全额预缴现金"
        est100 = f"（参考获配百股资金 {item['est_100share_cash_wan']} 万）" if item.get("est_100share_cash_wan") else ""
        account_rule = f"北交所权限（50万+2年）· 现金全额申购，{cash_hint}{est100}"
    elif board == "科创板":
        mk = f"顶格需沪市市值 {item['top_mktcap_wan']} 万元" if item.get("top_mktcap_wan") else "按沪市市值配售"
        account_rule = f"科创板权限（50万+2年）· {mk}"
    elif board == "创业板":
        mk = f"顶格需深市市值 {item['top_mktcap_wan']} 万元" if item.get("top_mktcap_wan") else "按深市市值配售"
        account_rule = f"创业板权限（10万+2年）· {mk}"
    elif board == "沪市主板":
        mk = f"顶格需沪市市值 {item['top_mktcap_wan']} 万元" if item.get("top_mktcap_wan") else "按沪市市值配售"
        account_rule = f"普通沪市账户可打 · {mk}"
    else:
        mk = f"顶格需深市市值 {item['top_mktcap_wan']} 万元" if item.get("top_mktcap_wan") else "按深市市值配售"
        account_rule = f"普通深市账户可打 · {mk}"

    today_str = today.strftime("%Y-%m-%d")
    ad = item.get("apply_date") or ""
    pd_s = item.get("pay_date") or ""
    ld = item.get("listing_date") or ""
    stage, stage_label = _classify_cn_stage(ad, pd_s, ld, today_str)

    return {
        **item,
        "board": board,
        "industry": industry,
        "main_business": main_biz,
        "lot_shares": lot_shares,
        "lot_cost_yuan": lot_cost_yuan,
        "scale_tag": scale_tag,
        "pe_to_industry": pe_ratio,
        "data_complete": data_complete,
        "val_status": val_status,
        "val_label": val_label,
        "risk_level": risk_level,
        "risk_label": risk_label,
        "tier_code": tier_code,
        "tier_label": tier_label,
        "profile_tags": profile_tags[:4],
        "risk_reasons": risk_reasons,
        "account_rule": account_rule,
        "stage": stage,
        "stage_label": stage_label,
    }


def _enrich_kzz(item: dict[str, Any], today: date) -> dict[str, Any]:
    tv = item.get("transfer_value")
    rating = str(item.get("rating") or "待披露").strip()
    scale = item.get("issue_scale_yi")
    data_complete = tv is not None

    weak_credit = rating in ("A+", "A", "A-", "AA-", "BBB+", "BBB")
    strong_credit = rating in ("AAA", "AA+")
    profile_tags: list[str] = []
    risk_reasons: list[str] = []

    if strong_credit:
        profile_tags.append(f"{rating}高评级")
    elif weak_credit:
        profile_tags.append(f"{rating}弱评级警示")
        risk_reasons.append(f"信用评级偏弱({rating})，债底保护较薄")
    elif rating == "AA":
        profile_tags.append("AA主流评级")

    if scale is not None:
        if scale < 5:
            profile_tags.append("小盘高弹性(<5亿)")
        elif scale >= 30:
            profile_tags.append("大盘稳健(≥30亿)")

    if not data_complete:
        risk_level = "unknown"
        risk_label = "转股价值暂缺·暂不分级"
        tier_code = "data_missing"
        tier_label = "核心定价暂缺"
        profile_tags.insert(0, "转股价值暂缺")
        risk_reasons.insert(0, "转股价值暂缺，按强熔断规则暂不输出破发分级")
    else:
        if tv >= 100:
            profile_tags.append("转股价值≥100")
        elif tv < 90:
            profile_tags.append("转股价值<90")
            risk_reasons.append(f"转股价值偏低({tv})，上市首日需防溢价承压")

        if tv < 88 or (weak_credit and tv < 95):
            risk_level, risk_label = "high", "低转股/弱评级·防破发"
            tier_code, tier_label = "kzz_cautious", "弱资质/低转股预警"
        elif tv < 96 or weak_credit:
            risk_level, risk_label = "medium", "转股中性·关注评级与溢价"
            tier_code, tier_label = "kzz_neutral", "中性观察"
        else:
            risk_level, risk_label = "low", "高转股+稳评级·破发风险较低"
            tier_code, tier_label = "kzz_solid", "稳健信用申购"

    # 可转债老股东「抢权配售」白盒测算
    today_str = today.strftime("%Y-%m-%d")
    ration = item.get("ration_per_share")
    stock_px = item.get("stock_price")
    stock_code = str(item.get("stock_code") or "").strip()
    rec_date = str(item.get("equity_record_date") or "").strip()
    is_sh_stock = stock_code.startswith(("60", "688", "689"))

    rights_offering: dict[str, Any] = {"available": False}
    if ration and stock_px and float(ration) > 0 and float(stock_px) > 0:
        shares_1lot = int(math.ceil(1000.0 / float(ration) / 100.0)) * 100
        cost_1lot = safe_round(shares_1lot * float(stock_px), 0)
        rights_per_100 = safe_round(float(ration) / float(stock_px) * 100.0, 2)
        safety_cushion = safe_round((rights_per_100 or 0.0) * 0.20, 2)
        is_window_open = bool(rec_date and rec_date >= today_str)
        rights_offering = {
            "available": True,
            "equity_record_date": rec_date,
            "is_window_open": is_window_open,
            "ration_per_share": ration,
            "stock_price": stock_px,
            "shares_for_1_lot": shares_1lot,
            "cost_for_1_lot_yuan": cost_1lot,
            "rights_pct_per_100": rights_per_100,
            "est_safety_cushion_pct": safety_cushion,
            "market_rule": "沪市按手(1000元)精确配售，可考虑半手取整策略" if is_sh_stock else "深市按张(100元)精确配售，100股起配更灵活",
        }
        if is_window_open and (rights_per_100 or 0) >= 15.0:
            profile_tags.append(f"含权{rights_per_100}%")

    ad = item.get("apply_date") or ""
    pd_s = item.get("pay_date") or ""
    ld = item.get("listing_date") or ""
    stage, stage_label = _classify_cn_stage(ad, pd_s, ld, today_str)

    return {
        **item,
        "data_complete": data_complete,
        "risk_level": risk_level,
        "risk_label": risk_label,
        "tier_code": tier_code,
        "tier_label": tier_label,
        "profile_tags": profile_tags[:4],
        "risk_reasons": risk_reasons,
        "rights_offering": rights_offering,
        "account_rule": f"零市值零资金信用申购（评级 {rating} · 顶格 100 万元，中签后缴款 ¥1000/签）",
        "stage": stage,
        "stage_label": stage_label,
    }


def _load_raw_bundle(force: bool = False) -> dict[str, Any]:
    day_key = datetime.now().strftime("%Y-%m-%d")
    cache_key = f"ipo_radar:raw_bundle_v5:{day_key}"
    if not force:
        hit = cache.get(cache_key)
        if isinstance(hit, dict) and hit.get("a_raw") is not None:
            return hit

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        f_hs = pool.submit(_fetch_a_hs_ipos)
        f_bj = pool.submit(_fetch_a_bj_ipos)
        f_kzz = pool.submit(_fetch_kzz_list)
        hs_rows, hs_st = f_hs.result()
        bj_rows, bj_st = f_bj.result()
        kzz_rows, kzz_st = f_kzz.result()

    a_merged = _merge_a_ipos(hs_rows, bj_rows)

    bundle = {
        "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "a_raw": a_merged,
        "kzz_raw": kzz_rows,
        "sources_status": {
            "a_hs": hs_st,
            "a_bj": bj_st,
            "kzz": kzz_st,
        },
    }
    all_ok = all(v == "ok" for v in bundle["sources_status"].values())
    cache.set(cache_key, bundle, ttl=7200 if all_ok else 120)
    return bundle


def build_tiered_wechat_draft(
    ws: dict[str, Any],
    client_tier: str = "hnw",
    ai_items_intro: dict[str, dict[str, str]] | None = None,
) -> str:
    """零 Token 本地白盒生成客户分群合规微信话术（高净值版直连北交所实时资金测算与冻资撞车提示）。"""
    tier = client_tier if client_tier in CLIENT_TIER_META else "hnw"
    thermo = ws.get("thermometer") or {}
    counts = ws.get("summary_counts") or {}
    timeline = ws.get("week_timeline") or []
    empty_rev = ws.get("empty_week_review") or {}
    bse_plan = ws.get("bse_cash_plan") or {}
    intro_map = ai_items_intro or {}

    week_label = ws.get("week_label") or "本周"
    a_apply = int(counts.get("week_a_apply") or 0)
    kzz_apply = int(counts.get("week_kzz_apply") or 0)
    total_ev = int(counts.get("week_total_events") or 0)

    tier_openers = {
        "all": f"【{week_label}打新日历】A股新股 {a_apply} 只 · 可转债 {kzz_apply} 只",
        "starter": f"【{week_label}小资金打新提醒】零门槛转债 {kzz_apply} 只 + 主板/新股排期一览",
        "growth": f"【{week_label}双边市值打新提醒】A股 {a_apply} 只 · 转债 {kzz_apply} 只（附权限核对）",
        "hnw": f"【{week_label}高净值打新日历与北交百股门槛】A股 {a_apply} 只 · 转债 {kzz_apply} 只",
    }
    lines: list[str] = [tier_openers[tier]]

    if thermo.get("sample_count"):
        lines.append(
            f"近期水温：近30日上市 {thermo['sample_count']} 只，首日破发率 {thermo.get('break_rate_pct')}%，"
            f"涨幅中位数 +{thermo.get('median_first_day_pct')}%（{thermo.get('temp_label')}）。"
        )
    lines.append("")

    if total_ev == 0:
        lines.append(f"{week_label}暂未查询到 A 股新股或可转债申购排期，正好借空窗期复盘近期战绩并做一次账户体检：")
        for idx, w in enumerate((empty_rev.get("top_winners") or [])[:3], 1):
            p_txt = f"单签约 ¥{int(w['profit_per_lot']):,}" if w.get("profit_per_lot") else ""
            lines.append(f"{idx}. {w['name']}（{w['board']}）：首日 +{w['first_day_pct']}% {p_txt}")
        lines.append("")
    else:
        for day in timeline:
            evs = day.get("events") or []
            if not evs:
                continue
            lines.append(f"📅 {day['label']}")
            for ev in evs:
                code = ev.get("code") or ""
                ai_desc = (intro_map.get(code) or {}).get("plain_intro") or ""
                lot_txt = f"｜单签约¥{int(ev['lot_cost_yuan']):,}" if ev.get("lot_cost_yuan") else ""
                desc_part = f"｜{ai_desc}" if ai_desc else (f"｜{ev['industry']}" if ev.get("industry") else "")
                lines.append(
                    f"• [{ev['event_label']}·{ev['board']}] {ev['name']}({ev.get('apply_code') or code}) "
                    f"{ev.get('price_text', '')}{lot_txt}{desc_part} · {ev.get('risk_label', '')}"
                )
        lines.append("")

    if tier == "hnw" and (bse_plan.get("plans") or []):
        lines.append("💰 北交所「中100股最少需冻资金」门槛速览：")
        for cw in (bse_plan.get("clash_warnings") or []):
            lines.append(f"⚠️ {cw}")
        for p in (bse_plan.get("plans") or [])[:4]:
            p100_txt = f"｜100股参考首日盈利约¥{int(p['est_100_profit_yuan']):,}" if p.get("est_100_profit_yuan") else ""
            mode = p.get("threshold_mode") or "normal"
            if mode == "pending_price":
                hint_txt = f"｜{p['allot_hint']}" if p.get("allot_hint") else ""
                lines.append(
                    f"• {p['name']}：发行价待披露，定价后自动测算百股门槛｜"
                    f"{p.get('apply_label') or p.get('apply_date')}申购→{p.get('unfreeze_label') or p.get('unfreeze_date')}解冻(占{p.get('freeze_days', 2)}天){hint_txt}"
                )
            elif mode == "fractional_cap":
                lines.append(
                    f"• {p['name']}：小盘顶格封顶（单户顶格约 {p.get('top_cash_wan') or '--'} 万，全员拼 100 股碎股，无 200 股档位）｜"
                    f"{p.get('apply_label') or p.get('apply_date')}申购→{p.get('unfreeze_label') or p.get('unfreeze_date')}解冻(占{p.get('freeze_days', 2)}天){p100_txt}"
                )
            elif p.get("min_cash_100_wan"):
                plus_txt = f"｜稳100冲200约 {p['cash_100_plus_wan']} 万" if p.get("cash_100_plus_wan") else ""
                lines.append(
                    f"• {p['name']}：中100股最少约需冻资 {p['min_cash_100_wan']} 万"
                    f"（区间 {p.get('min_cash_100_low_wan')}~{p.get('min_cash_100_high_wan')} 万）{plus_txt}｜"
                    f"{p.get('apply_label') or p.get('apply_date')}申购→{p.get('unfreeze_label') or p.get('unfreeze_date')}解冻(占{p.get('freeze_days', 2)}天){p100_txt}"
                )
            else:
                lines.append(
                    f"• {p['name']}：{p.get('apply_label') or p.get('apply_date')}申购 → "
                    f"{p.get('unfreeze_label') or p.get('unfreeze_date')}解冻（占{p.get('freeze_days', 2)}天）｜"
                    f"{p.get('allot_hint', '')}"
                )
        lines.append("")

    tier_hooks = {
        "all": "操作备忘：中签后须在 T+2 日 16:00 前留足缴款资金，12 个月累计弃购 3 次将暂停打新半年。",
        "starter": "小资金贴士：可转债零市值零资金即可信用申购（中签才缴 ¥1000/签）；沪深账户各备 1 万元以上底仓市值即可参与主板打新，平时可用稳健红利或宽基 ETF 打底。",
        "growth": "权限与底仓提醒：创业板需 10 万+2 年交易经验，建议核对沪深两市持仓是否过于偏科，避免单边满仓错失另一市场申购额度；中签缴款务必留足资金防弃购。",
        "hnw": "高净值资金效率提醒：北交所按资金比例配售，备款可优先对照「保底中100股」或「稳100冲200股」门槛；资金 T+2 早间解冻后，15:00 前可无缝衔接国债逆回购或短债理财，避免大额资金闲置。",
    }
    lines.append(tier_hooks[tier])
    lines.append("")
    lines.append(DEFAULT_IPO_COMPLIANCE_FOOTER)
    return "\n".join(lines)


def get_ipo_radar_workspace(
    week_offset: int | None = None,
    force: bool = False,
    today_override: date | None = None,
    bundle_override: dict[str, Any] | None = None,
    bse_budget_wan: float = 100.0,
) -> dict[str, Any]:
    """获取 A 股每周打新雷达完整数据（默认周六/日自动预览下周，周一至周五看本周）。"""
    today = today_override or datetime.now().date()
    if week_offset is None:
        week_offset = 1 if today.weekday() >= 5 else 0

    w_start, w_end = _get_week_bounds(today, week_offset)
    w_start_s, w_end_s = w_start.strftime("%Y-%m-%d"), w_end.strftime("%Y-%m-%d")
    today_s = today.strftime("%Y-%m-%d")

    bundle = bundle_override if bundle_override is not None else _load_raw_bundle(force=force)
    a_raw = bundle.get("a_raw") or []
    kzz_raw = bundle.get("kzz_raw") or []

    thermo = _build_thermometer_30d(a_raw, today)
    a_enriched = [_enrich_a_ipo(r, thermo, today) for r in a_raw]
    kzz_enriched = [_enrich_kzz(r, today) for r in kzz_raw]

    timeline_map: dict[str, list[dict[str, Any]]] = {}
    for i in range(5):
        d_s = (w_start + timedelta(days=i)).strftime("%Y-%m-%d")
        timeline_map[d_s] = []

    def _add_ev(d_s: str, ev: dict[str, Any]) -> None:
        if d_s in timeline_map:
            timeline_map[d_s].append(ev)

    week_a_apply = 0
    week_a_pay = 0
    week_kzz_apply = 0
    week_kzz_pay = 0
    week_kzz_listing = 0

    for it in a_enriched:
        if w_start_s <= (it.get("apply_date") or "") <= w_end_s:
            week_a_apply += 1
            _add_ev(it["apply_date"], {
                "event_type": "apply",
                "event_label": "新股申购",
                "asset_type": "A_IPO",
                "board": it["board"],
                "industry": it["industry"],
                "main_business": it["main_business"],
                "code": it["code"],
                "apply_code": it["apply_code"],
                "name": it["name"],
                "price_text": f"¥{it['issue_price']}" if it.get("issue_price") else "待定价",
                "lot_cost_yuan": it.get("lot_cost_yuan"),
                "raise_yi": it.get("raise_yi"),
                "scale_tag": it.get("scale_tag", ""),
                "risk_level": it["risk_level"],
                "risk_label": it["risk_label"],
                "tier_label": it.get("tier_label", ""),
                "profile_tags": it.get("profile_tags") or [],
                "data_complete": bool(it.get("data_complete")),
                "val_label": it["val_label"],
                "account_rule": it["account_rule"],
            })
        if w_start_s <= (it.get("pay_date") or "") <= w_end_s and it.get("pay_date") != it.get("apply_date"):
            week_a_pay += 1
            _add_ev(it["pay_date"], {
                "event_type": "pay",
                "event_label": "中签缴款",
                "asset_type": "A_IPO",
                "board": it["board"],
                "industry": it["industry"],
                "main_business": it["main_business"],
                "code": it["code"],
                "apply_code": it["apply_code"],
                "name": it["name"],
                "price_text": f"¥{it['issue_price']}" if it.get("issue_price") else "--",
                "lot_cost_yuan": it.get("lot_cost_yuan"),
                "raise_yi": it.get("raise_yi"),
                "scale_tag": it.get("scale_tag", ""),
                "risk_level": "medium",
                "risk_label": "16:00前留足资金防弃购",
                "tier_label": "中签缴款",
                "profile_tags": [],
                "data_complete": True,
                "val_label": f"单签约 ¥{int(it['lot_cost_yuan']):,}" if it.get("lot_cost_yuan") else "",
                "account_rule": "中签后账户须在16:00前留足认购款，12个月内累计弃购3次将暂停打新半年",
            })
        if w_start_s <= (it.get("listing_date") or "") <= w_end_s:
            _add_ev(it["listing_date"], {
                "event_type": "listing",
                "event_label": "新股上市",
                "asset_type": "A_IPO",
                "board": it["board"],
                "industry": it["industry"],
                "main_business": it["main_business"],
                "code": it["code"],
                "apply_code": it["apply_code"],
                "name": it["name"],
                "price_text": f"¥{it['issue_price']}" if it.get("issue_price") else "--",
                "lot_cost_yuan": it.get("lot_cost_yuan"),
                "raise_yi": it.get("raise_yi"),
                "scale_tag": it.get("scale_tag", ""),
                "risk_level": it["risk_level"],
                "risk_label": "首日上市·看历史节奏",
                "tier_label": it.get("tier_label", ""),
                "profile_tags": it.get("profile_tags") or [],
                "data_complete": bool(it.get("data_complete")),
                "val_label": it["val_label"],
                "account_rule": f"上市板块：{it['board']}（前5个交易日不设涨跌幅限制，盘中±30%/±60%各临停10分钟）",
            })

    for it in kzz_enriched:
        if w_start_s <= (it.get("apply_date") or "") <= w_end_s:
            week_kzz_apply += 1
            _add_ev(it["apply_date"], {
                "event_type": "apply",
                "event_label": "可转债申购",
                "asset_type": "KZZ",
                "board": f"可转债({it['rating']})",
                "industry": f"正股：{it['stock_name']}" if it.get("stock_name") else "可转债",
                "main_business": "",
                "code": it["code"],
                "apply_code": it["apply_code"],
                "name": it["name"],
                "price_text": f"规模{it['issue_scale_yi']}亿" if it.get("issue_scale_yi") else "信用申购",
                "lot_cost_yuan": 1000,
                "risk_level": it["risk_level"],
                "risk_label": it["risk_label"],
                "tier_label": it.get("tier_label", ""),
                "profile_tags": it.get("profile_tags") or [],
                "data_complete": bool(it.get("data_complete")),
                "val_label": f"转股价值 {it['transfer_value']}" if it.get("transfer_value") else "转股价值暂缺",
                "account_rule": it["account_rule"],
            })
        # 补齐：可转债 T+2 中签缴款日（原代码漏项）
        if w_start_s <= (it.get("pay_date") or "") <= w_end_s and it.get("pay_date") != it.get("apply_date"):
            week_kzz_pay += 1
            _add_ev(it["pay_date"], {
                "event_type": "pay",
                "event_label": "转债中签缴款",
                "asset_type": "KZZ",
                "board": f"可转债({it['rating']})",
                "industry": f"正股：{it['stock_name']}" if it.get("stock_name") else "可转债",
                "main_business": "",
                "code": it["code"],
                "apply_code": it["apply_code"],
                "name": it["name"],
                "price_text": "¥1,000/签",
                "lot_cost_yuan": 1000,
                "risk_level": "medium",
                "risk_label": "16:00前留足¥1000防弃购",
                "tier_label": "转债缴款",
                "profile_tags": [],
                "data_complete": True,
                "val_label": "中1签缴款1000元",
                "account_rule": "转债中签同样计入12个月3次弃购限制，请于16:00前在证券账户留足资金",
            })
        # 补齐：可转债上市日
        if w_start_s <= (it.get("listing_date") or "") <= w_end_s:
            week_kzz_listing += 1
            _add_ev(it["listing_date"], {
                "event_type": "listing",
                "event_label": "可转债上市",
                "asset_type": "KZZ",
                "board": f"可转债({it['rating']})",
                "industry": f"正股：{it['stock_name']}" if it.get("stock_name") else "可转债",
                "main_business": "",
                "code": it["code"],
                "apply_code": it["apply_code"],
                "name": it["name"],
                "price_text": f"转股价值{it['transfer_value']}" if it.get("transfer_value") else "首日上市",
                "lot_cost_yuan": 1000,
                "risk_level": it["risk_level"],
                "risk_label": "首日上市·注意临停规则",
                "tier_label": "转债上市",
                "profile_tags": it.get("profile_tags") or [],
                "data_complete": bool(it.get("data_complete")),
                "val_label": f"评级 {it['rating']} · 规模 {it.get('issue_scale_yi') or '--'} 亿",
                "account_rule": "可转债上市首日涨跌幅限制 -43.3%~+57.3%，盘中涨跌±20%临停30分钟、±30%临停至14:57",
            })

    week_timeline = [
        {
            "date": d_s,
            "label": _weekday_label(d_s),
            "is_today": d_s == today_s,
            "events": evs,
        }
        for d_s, evs in timeline_map.items()
    ]

    today_alerts: list[dict[str, Any]] = []
    for it in a_enriched:
        if it.get("apply_date") == today_s:
            lot_s = f" · 单签约¥{int(it['lot_cost_yuan']):,}" if it.get("lot_cost_yuan") else ""
            today_alerts.append({
                "kind": "apply",
                "tag": f"今日A股申购·{it['board']}",
                "name": it["name"],
                "code": it["apply_code"] or it["code"],
                "detail": f"[{it['industry']}] 发行价¥{it['issue_price'] or '--'}{lot_s} · {it['val_label']} · {it['risk_label']}",
            })
        elif it.get("pay_date") == today_s and it.get("pay_date") != it.get("apply_date"):
            today_alerts.append({
                "kind": "pay",
                "tag": "今日新股中签缴款",
                "name": it["name"],
                "code": it["code"],
                "detail": "16:00前确保账户留足认购资金，避免弃购影响后续打新资格",
            })
        elif it.get("listing_date") == today_s:
            today_alerts.append({
                "kind": "listing",
                "tag": f"今日新股上市·{it['board']}",
                "name": it["name"],
                "code": it["code"],
                "detail": f"[{it['industry']}] 发行价¥{it['issue_price'] or '--'} · 首日不设涨跌幅，可查看历史节奏参考",
            })
    for it in kzz_enriched:
        if it.get("apply_date") == today_s:
            today_alerts.append({
                "kind": "apply",
                "tag": "今日可转债申购",
                "name": it["name"],
                "code": it["apply_code"] or it["code"],
                "detail": f"评级{it['rating']} · 零市值信用申购（顶格100万）",
            })
        elif it.get("pay_date") == today_s and it.get("pay_date") != it.get("apply_date"):
            today_alerts.append({
                "kind": "pay",
                "tag": "今日转债中签缴款",
                "name": it["name"],
                "code": it["code"],
                "detail": "16:00前确保账户留足 ¥1,000/签，转债弃购同样计入3次黑名单",
            })
        elif it.get("listing_date") == today_s:
            today_alerts.append({
                "kind": "listing",
                "tag": "今日可转债上市",
                "name": it["name"],
                "code": it["code"],
                "detail": f"评级{it['rating']} · 首日涨跌±20%停30分钟、±30%停至14:57",
            })

    week_tag = "本周" if week_offset == 0 else ("下周" if week_offset == 1 else f"偏移{week_offset}周")
    week_total_events = sum(len(d["events"]) for d in week_timeline)

    listing_rhythm = _build_listing_rhythm_stats(a_enriched)
    sim_ledger, empty_week_review = _build_sim_ledger_and_empty_review(a_enriched)
    bse_cash_plan = compute_bse_cash_plan(
        a_enriched,
        budget_wan=bse_budget_wan,
        thermo=thermo,
        today=today,
    )

    rights_window_items = [
        it for it in kzz_enriched
        if (it.get("rights_offering") or {}).get("available")
        and (it.get("rights_offering") or {}).get("is_window_open")
    ]

    ws_payload: dict[str, Any] = {
        "ok": True,
        "updated_at": bundle.get("fetched_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "today": today_s,
        "week_offset": week_offset,
        "week_label": f"{week_tag}（{w_start.strftime('%m.%d')} - {w_end.strftime('%m.%d')}）",
        "week_start": w_start_s,
        "week_end": w_end_s,
        "summary_counts": {
            "week_a_apply": week_a_apply,
            "week_a_pay": week_a_pay,
            "week_kzz_apply": week_kzz_apply,
            "week_kzz_pay": week_kzz_pay,
            "week_kzz_listing": week_kzz_listing,
            "week_total_events": week_total_events,
            "today_alert_count": len(today_alerts),
            "rights_window_count": len(rights_window_items),
        },
        "thermometer": thermo,
        "today_alerts": today_alerts,
        "week_timeline": week_timeline,
        "a_ipos": a_enriched[:25],
        "kzz_items": kzz_enriched[:20],
        "bse_cash_plan": bse_cash_plan,
        "listing_rhythm": listing_rhythm,
        "sim_ledger": sim_ledger,
        "empty_week_review": empty_week_review,
        "client_tier_meta": CLIENT_TIER_META,
        "sources_status": bundle.get("sources_status") or {},
        "config": get_ipo_radar_config(),
        "ai_available": llm.available("ipo_radar_digest"),
        "compliance_footer": DEFAULT_IPO_COMPLIANCE_FOOTER,
    }
    ws_payload["tiered_wechat_drafts"] = {
        t_key: build_tiered_wechat_draft(ws_payload, client_tier=t_key)
        for t_key in CLIENT_TIER_META
    }
    return clean_json(ws_payload)


def get_today_ipo_banner() -> dict[str, Any]:
    """供盘前速递（08:25）静默调用的当日打新/缴款/北交冻资解冻提醒条（无事返回 has_events=False）。"""
    try:
        ws = get_ipo_radar_workspace(week_offset=0, force=False)
        today_s = str(ws.get("today") or datetime.now().strftime("%Y-%m-%d"))
        raw_alerts = list(ws.get("today_alerts") or [])

        time_window_map = {
            "apply": "09:30~15:00",
            "pay": "16:00前",
            "listing": "09:30开盘",
        }
        items: list[dict[str, Any]] = []
        seen_keys: set[str] = set()

        # 先补充北交所百股门槛（今日申购）与今日解冻衔接逆回购提醒
        bse_plan = ws.get("bse_cash_plan") or {}
        bse_by_code = {str(p.get("code") or ""): p for p in (bse_plan.get("plans") or [])}

        for a in raw_alerts:
            kind = str(a.get("kind") or "apply")
            code = str(a.get("code") or "")
            tag = str(a.get("tag") or "")
            detail = str(a.get("detail") or "")
            tw = "09:15~15:00" if ("北交" in tag and kind == "apply") else time_window_map.get(kind, "盘中")
            if "北交" in tag and kind == "apply" and code in bse_by_code:
                min100 = bse_by_code[code].get("min_cash_100_wan")
                if min100:
                    detail = f"中100股最少约需冻资 {min100} 万 · {detail}"
            key = f"{kind}:{code}"
            if key not in seen_keys:
                seen_keys.add(key)
                items.append({
                    **a,
                    "time_window": tw,
                    "detail": detail,
                })

        for p in (bse_plan.get("plans") or []):
            if str(p.get("unfreeze_date") or "") == today_s:
                code = str(p.get("code") or "")
                key = f"bse_unfreeze:{code}"
                if key not in seen_keys:
                    seen_keys.add(key)
                    items.append({
                        "kind": "bse_unfreeze",
                        "tag": "今日北交资金解冻",
                        "name": str(p.get("name") or ""),
                        "code": code,
                        "time_window": "15:00前",
                        "detail": str(p.get("reverse_repo_tip") or "早间资金解冻后，15:00前可无缝衔接国债逆回购或现金理财"),
                    })

        if not items:
            return {"has_events": False, "count": 0, "summary_line": "", "items": []}
        parts = [f"【{a['tag']}】{a['name']}({a['code']})" for a in items[:5]]
        return {
            "has_events": True,
            "count": len(items),
            "summary_line": "今日打新/缴款/资金提醒：" + "；".join(parts),
            "items": items[:6],
        }
    except Exception as e:  # noqa: BLE001
        log.debug("盘前打新联动提醒跳过: %s", e)
        return {"has_events": False, "count": 0, "summary_line": "", "items": []}


def generate_ipo_weekly_ai_digest(
    week_offset: int | None = None,
    custom_focus: str = "",
    client_tier: str = "all",
) -> dict[str, Any]:
    """按需为目标周的打新标的生成 1 句话主营白话 + 按客户资产分群定制的合规对客微信提醒底稿。"""
    if not llm.available("ipo_radar_digest"):
        raise llm.LLMError("尚未配置 AI 模型 Key，请先在系统设置中完成配置")

    tier = client_tier if client_tier in CLIENT_TIER_META else "all"
    tier_info = CLIENT_TIER_META[tier]
    ws = get_ipo_radar_workspace(week_offset=week_offset, force=False)
    thermo = ws.get("thermometer") or {}
    timeline = ws.get("week_timeline") or []

    active_events = []
    for day in timeline:
        for ev in day.get("events") or []:
            active_events.append({
                "date": day["label"],
                "event_label": ev["event_label"],
                "asset_type": ev["asset_type"],
                "board": ev["board"],
                "industry": ev.get("industry") or "",
                "main_business": ev.get("main_business") or "",
                "code": ev["code"],
                "name": ev["name"],
                "price_text": ev["price_text"],
                "lot_cost_yuan": ev.get("lot_cost_yuan"),
                "scale_tag": ev.get("scale_tag") or "",
                "val_label": ev["val_label"],
                "risk_label": ev["risk_label"],
                "account_rule": ev["account_rule"],
            })

    sys_prompt = (
        "你是一位资深持牌券商投顾，正在为客户准备【每周打新日历与客观排雷提醒】。\n"
        f"本次目标客群：{tier_info['label']}（{tier_info['audience']}），核心转化钩子：{tier_info['hook']}。\n"
        "严格遵守以下合规与专业红线：\n"
        "1. 绝对禁止出现'建议申购'、'建议打新'、'闭眼打'、'无脑申购'、'稳赚'、'必涨'、'大肉签保赚'等违规表述；"
        "必须使用客观中性的表达，如'发行估值较行业折价'、'近期新股破发率处于低位'、'高价发行需留意波动风险'、'符合权限的客户可留意申购窗口'。\n"
        "2. 严格基于输入 JSON 中的真实标的、日期、PE、单签缴款额与近 30 日打新温度计作答，绝不编造未出现的新股或中签率。\n"
        "3. 若本周/下周暂无新股或转债安排，wechat_draft 请结合 empty_week_review 中的近期已上市样本做 30 秒空窗复盘，并顺手提醒客户检查底仓与权限。\n"
        "返回严格 JSON：{\n"
        '  "items_intro": {\n'
        '    "<code>": {\n'
        '      "plain_intro": "1句话大白话解释主营业务或赛道定位（不超过32字）",\n'
        '      "watch_point": "1句话核心看点或客观风险点（不超过28字）"\n'
        "    }\n"
        "  },\n"
        '  "wechat_draft": "适合私聊或微信群发的周度打新提醒文案（贴合目标客群语气、分段清晰、带时间节点与单签金额、末尾带合规风险提示）"\n'
        "}"
    )
    user_prompt = json.dumps(
        {
            "week_label": ws["week_label"],
            "client_tier": tier_info,
            "thermometer_30d": {
                "sample_count": thermo.get("sample_count"),
                "break_rate_pct": thermo.get("break_rate_pct"),
                "median_first_day_pct": thermo.get("median_first_day_pct"),
                "median_profit_yuan": thermo.get("median_profit_yuan"),
                "temp_label": thermo.get("temp_label"),
            },
            "events": active_events,
            "empty_week_review": ws.get("empty_week_review") if not active_events else None,
            "custom_focus": custom_focus.strip(),
        },
        ensure_ascii=False,
    )

    parsed_raw, model_tag = llm.chat_json(
        [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ],
        scene="morning_client_brief",
        temperature=0.25,
        max_tokens=2200,
    )
    parsed = parsed_raw if isinstance(parsed_raw, dict) else {}
    items_intro = parsed.get("items_intro") or {}
    draft = str(parsed.get("wechat_draft") or "").strip() or build_tiered_wechat_draft(
        ws, client_tier=tier, ai_items_intro=items_intro
    )
    comp = check_advisor_compliance(draft) if draft else {"passed": True, "hits": []}
    return {
        "ok": True,
        "week_label": ws["week_label"],
        "client_tier": tier,
        "items_intro": items_intro,
        "wechat_draft": draft,
        "compliance": comp,
        "model": model_tag or "",
    }


def build_weekly_ipo_push_markdown(ws: dict[str, Any]) -> tuple[str, str]:
    counts = ws.get("summary_counts") or {}
    thermo = ws.get("thermometer") or {}
    title = f"每周打新雷达｜{ws['week_label']}（A股{counts.get('week_a_apply', 0)} · 转债{counts.get('week_kzz_apply', 0)}）"

    lines = [
        f"**{ws['week_label']} A股打新监控汇总**",
        f"- 近30日A股打新水温：**{thermo.get('temp_label', '待补充')}**（样本 {thermo.get('sample_count', 0)} 只，破发率 {thermo.get('break_rate_pct') if thermo.get('break_rate_pct') is not None else '--'}%，首日涨幅中位数 {thermo.get('median_first_day_pct') if thermo.get('median_first_day_pct') is not None else '--'}%）",
        "",
    ]

    total_ev = int(counts.get("week_total_events") or 0)
    if total_ev == 0:
        lines.append("下周暂未查询到 A 股新股或可转债申购排期，后续如有新增排期将在每日 08:25 盘前速递中自动提醒。")
        empty_rev = ws.get("empty_week_review") or {}
        if empty_rev.get("top_winners"):
            lines.append("")
            lines.append("**空窗周复盘 · 近 30 日高收益样本**")
            for w in empty_rev["top_winners"][:3]:
                p_txt = f"，单签约 ¥{int(w['profit_per_lot']):,}" if w.get("profit_per_lot") else ""
                lines.append(f"- **{w['name']}**（{w['board']}）：首日 +{w['first_day_pct']}%{p_txt}")
    else:
        for day in ws.get("week_timeline") or []:
            evs = day.get("events") or []
            if not evs:
                continue
            lines.append(f"**{day['label']}**")
            for ev in evs:
                extra = f"｜{ev['val_label']}" if ev.get("val_label") else ""
                ind_tag = f"【{ev['industry']}】" if ev.get("industry") else ""
                lot_tag = f"｜单签约¥{int(ev['lot_cost_yuan']):,}" if ev.get("lot_cost_yuan") else ""
                lines.append(
                    f"- [{ev['event_label']}·{ev['board']}] **{ev['name']}**（{ev['apply_code'] or ev['code']}）{ind_tag}· {ev['price_text']}{lot_tag}{extra} · {ev['risk_label']}"
                )
                if ev.get("main_business"):
                    lines.append(f"  - 主营：{ev['main_business'][:80]}")
                lines.append(f"  - 规则：{ev['account_rule']}")
            lines.append("")

    lines.append(f"*{DEFAULT_IPO_COMPLIANCE_FOOTER}*")
    return title, "\n".join(lines)


def send_weekly_ipo_push(manual: bool = False, week_offset: int | None = None) -> dict[str, Any]:
    cfg = get_ipo_radar_config()
    today = datetime.now().date()
    if week_offset is None:
        week_offset = 1 if today.weekday() >= 5 else 0

    ws = get_ipo_radar_workspace(week_offset=week_offset, force=True)
    week_key = f"{ws['week_start']}_{ws['week_end']}"
    if not manual and cfg.get("last_sent_week") == week_key:
        return {"ok": True, "skipped": True, "reason": "本周已推送过"}

    title, body = build_weekly_ipo_push_markdown(ws)
    dispatch_res = notifier.dispatch_notification(
        title=title,
        body=body,
        level="P2",
        channels=cfg.get("push_channels") or "auto",
        bypass_dnd=manual,
    )
    if dispatch_res.get("sent"):
        _mark_ipo_push_sent(week_key)
    return {
        "ok": bool(dispatch_res.get("sent")),
        "week_label": ws["week_label"],
        "title": title,
        "dispatch": dispatch_res,
    }
