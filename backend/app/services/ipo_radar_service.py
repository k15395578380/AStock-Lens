"""跨市场每周打新监控引擎（A 股新股 + 可转债 + 港股打新）：

核心设计（白盒、零幻觉、零新增付费源）：
1. 统一东财数据源 + 严格主键去重与融合：
   - 沪深新股：datacenter-web.eastmoney.com (`RPTA_APP_IPOAPPLY`)
   - 北交所新股：datacenter-web.eastmoney.com (`RPT_NEEQ_ISSUEINFO_LIST`)，按证券代码与沪深表合并去重，杜绝北交所重复/错归类
   - 可转债打新：datacenter-web.eastmoney.com (`RPT_BOND_CB_LIST`)
   - 港股打新：hk.eastmoney.com/ipolist.html 结构化表格解析（失败/为空自动降级同花顺港股新股表）
2. 白盒破发排雷、行业赛道归类与门槛翻译：
   - 以证券代码前缀为铁律判定板块（688/689科创、300/301创业、920/8/4北交、60沪主、00深主）
   - 所属行业板块 + 官方主营业务简介全量透传展示
   - 精确生命周期状态机（今日申购 / 今日缴款 / 今日上市 / 待申购 / 待缴款 / 待上市 / 待上市(待定) / 已上市）
   - 估值折溢价灯（发行 PE ÷ 行业平均 PE）+ 近 30 日实证破发温度计
   - 账户与资金门槛大白话翻译（沪深市值配售 / 科创创业权限 / 北交所现金全额预缴 / 港股认购提示）
3. 自动化闭环：
   - 周日晚 20:00 定时汇总下周打新清单，复用 notifier 通道推送邮件/飞书
   - 交易日 08:25 盘前速递联动：当日有申购/中签缴款/上市时自动输出 1 行提醒，无事静默隐藏
   - AI 按需生成 1 句话主营白话翻译 + 合规对客微信周报底稿
"""
from __future__ import annotations

import concurrent.futures
import json
import logging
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
    "风险提示：以上新股、可转债及港股招股信息均整理自公开市场数据，估值对比与破发风险等级仅作客观参考，"
    "不构成任何申购建议或收益承诺；新股上市首日存在破发可能，请结合自身风险承受能力审慎决策。"
)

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
        "include_hk": bool(saved.get("include_hk", True)),
        "include_kzz": bool(saved.get("include_kzz", True)),
        "last_sent_week": str(saved.get("last_sent_week") or ""),
        "last_sent_at": str(saved.get("last_sent_at") or ""),
    }


def save_ipo_radar_config(payload: dict[str, Any]) -> dict[str, Any]:
    cur = get_ipo_radar_config()
    for k in ("auto_sunday_push", "include_hk", "include_kzz"):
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


def _get_week_bounds(today: date, week_offset: int = 0) -> tuple[date, date]:
    monday = today - timedelta(days=today.weekday()) + timedelta(days=7 * week_offset)
    sunday = monday + timedelta(days=6)
    return monday, sunday


def _weekday_label(d_str: str) -> str:
    d = _parse_date(d_str)
    if not d:
        return ""
    return f"{d.strftime('%m-%d')} {WEEKDAY_CN[d.weekday()]}"


def _fetch_datacenter_rows(params: dict[str, Any], timeout: float = 10.0) -> list[dict[str, Any]]:
    resp = get_http_client().get(
        DATACENTER_URL,
        params=params,
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://data.eastmoney.com/"},
        timeout=timeout,
    )
    resp.raise_for_status()
    payload = resp.json() or {}
    result = payload.get("result") or {}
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
            "columns": (
                "SECURITY_CODE,SECURITY_NAME,APPLY_CODE,TRADE_MARKET,MARKET_TYPE,"
                "ISSUE_NUM,ONLINE_ISSUE_NUM,TOP_APPLY_MARKETCAP,ONLINE_APPLY_UPPER,"
                "ISSUE_PRICE,LATELY_PRICE,CLOSE_PRICE,APPLY_DATE,BALLOT_NUM_DATE,"
                "BALLOT_PAY_DATE,LISTING_DATE,AFTER_ISSUE_PE,INDUSTRY_PE_NEW,"
                "ONLINE_ISSUE_LWR,PROFIT,LD_CLOSE_CHANGE,MAIN_BUSINESS"
            ),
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
            first_pct = _to_float(r.get("LD_CLOSE_CHANGE"))
            if first_pct is None and issue_px and close_px and issue_px > 0:
                first_pct = (close_px / issue_px - 1.0) * 100.0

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
                "top_mktcap_wan": None if board == "北交所" else top_val,
                "top_cash_wan": top_val if board == "北交所" else None,
                "est_100share_cash_wan": None,
                "apply_upper_wan_shares": safe_round(upper_shares / 1e4, 2) if upper_shares else None,
                "online_lwr_pct": safe_round(_to_float(r.get("ONLINE_ISSUE_LWR")), 4),
                "apply_date": apply_d,
                "pay_date": (pay_d or apply_d) if board == "北交所" else pay_d,
                "listing_date": _norm_date(r.get("LISTING_DATE")),
                "first_day_pct": safe_round(first_pct, 2),
                "profit_per_lot": safe_round(_to_float(r.get("PROFIT")), 0),
                "main_business": main_biz,
            })
        return out, "ok"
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
                "top_mktcap_wan": None,
                "top_cash_wan": safe_round(top_cash / 1e4, 1) if top_cash and top_cash > 10000 else safe_round(top_cash, 1),
                "est_100share_cash_wan": safe_round(amt_100 / 1e4, 1) if amt_100 and amt_100 > 10000 else safe_round(amt_100, 1),
                "apply_upper_wan_shares": safe_round(upper_shares / 1e4, 2) if upper_shares else None,
                "online_lwr_pct": safe_round(_to_float(r.get("ONLINE_ISSUE_LWR")), 4),
                "apply_date": _norm_date(r.get("APPLY_DATE")),
                "pay_date": _norm_date(r.get("ONLINE_PAY_DATE") or r.get("APPLY_DATE")),
                "listing_date": _norm_date(r.get("SELECT_LISTING_DATE")),
                "first_day_pct": safe_round(first_pct, 2),
                "profit_per_lot": safe_round(_to_float(r.get("PER_SHARES_INCOME")), 0),
                "main_business": main_biz,
            })
        return out, "ok"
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
        "listing_date",
        "first_day_pct",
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
                wd = ad.weekday()
                delta = 4 if wd in (3, 4) else 2
                pay_d = (ad + timedelta(days=delta)).strftime("%Y-%m-%d")
            out.append({
                "asset_type": "KZZ",
                "code": str(r.get("SECURITY_CODE") or "").strip(),
                "name": str(r.get("SECURITY_NAME_ABBR") or "").strip(),
                "apply_code": str(r.get("CORRECODE") or r.get("SECURITY_CODE") or "").strip(),
                "stock_code": str(r.get("CONVERT_STOCK_CODE") or "").strip(),
                "stock_name": str(r.get("SECURITY_SHORT_NAME") or "").strip(),
                "rating": str(r.get("RATING") or "待披露").strip(),
                "issue_scale_yi": safe_round(_to_float(r.get("ACTUAL_ISSUE_SCALE")), 2),
                "transfer_price": safe_round(_to_float(r.get("TRANSFER_PRICE")), 2),
                "transfer_value": safe_round(_to_float(r.get("TRANSFER_VALUE")), 2),
                "premium_pct": safe_round(_to_float(r.get("TRANSFER_PREMIUM_RATIO")), 2),
                "online_lwr_pct": safe_round(_to_float(r.get("ONLINE_GENERAL_LWR")), 5),
                "apply_date": apply_d,
                "pay_date": pay_d,
                "listing_date": _norm_date(r.get("LISTING_DATE")),
            })
        return out, "ok"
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
    """解析东财港股新股上市页面（hk.eastmoney.com/ipolist.html）表格，兼容 httpx.Response。"""
    em_err = ""
    try:
        resp = get_http_client().get(
            HK_IPO_URL,
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=10.0,
        )
        resp.raise_for_status()
        # httpx.Response 无 apparent_encoding 属性，直接解码 UTF-8/GBK 容错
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

    # 同花顺港股新股表优雅兜底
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
    code = str(item.get("code") or "").strip()
    board = _resolve_a_board(code, str(item.get("board") or ""))
    main_biz = str(item.get("main_business") or "").strip()
    industry = str(item.get("industry") or "").strip() or _infer_ipo_industry(main_biz, str(item.get("name") or ""))

    pe_ratio = safe_round(pe / ind_pe, 2) if (pe and ind_pe and ind_pe > 0) else None
    risk_score = 0
    risk_reasons: list[str] = []

    if pe_ratio is not None:
        if pe_ratio <= 0.8:
            val_status, val_label = "green", f"较行业折价 ({pe_ratio:.2f}x)"
        elif pe_ratio <= 1.2:
            val_status, val_label = "yellow", f"估值接近行业 ({pe_ratio:.2f}x)"
            risk_score += 1
        else:
            val_status, val_label = "red", f"高于行业均值 ({pe_ratio:.2f}x)"
            risk_score += 2
            risk_reasons.append(f"发行PE({pe}x)高于行业({ind_pe}x)")
    elif px is not None and pe is None:
        val_status, val_label = "neutral", "未盈利/未披露PE"
    else:
        val_status, val_label = "neutral", "发行PE/行业PE待披露"

    if px is not None and px >= 60:
        risk_score += 2
        risk_reasons.append(f"绝对发行价偏高(¥{px})，单签成本高且波动大")
    elif px is not None and px >= 35:
        risk_score += 1
        risk_reasons.append(f"中高价发行(¥{px})")

    if (thermo.get("break_rate_pct") or 0) >= 20:
        risk_score += 1
        risk_reasons.append(f"近期新股破发率偏高({thermo['break_rate_pct']}%)")

    if risk_score >= 3:
        risk_level, risk_label = "high", "破发风险偏高"
    elif risk_score >= 1:
        risk_level, risk_label = "medium", "破发风险中性"
    else:
        risk_level, risk_label = "low", "破发风险较低"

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
        "pe_to_industry": pe_ratio,
        "val_status": val_status,
        "val_label": val_label,
        "risk_level": risk_level,
        "risk_label": risk_label,
        "risk_reasons": risk_reasons,
        "account_rule": account_rule,
        "stage": stage,
        "stage_label": stage_label,
    }


def _enrich_kzz(item: dict[str, Any], today: date) -> dict[str, Any]:
    tv = item.get("transfer_value")
    rating = item.get("rating") or "待披露"
    if tv is not None and tv >= 100:
        risk_level, risk_label = "low", "转股价值足 · 破发风险低"
    elif tv is not None and tv < 88:
        risk_level, risk_label = "medium", "转股价值偏低 · 关注溢价"
    else:
        risk_level, risk_label = "low", "常规信用申购 · 破发风险低"

    today_str = today.strftime("%Y-%m-%d")
    ad = item.get("apply_date") or ""
    pd_s = item.get("pay_date") or ""
    ld = item.get("listing_date") or ""
    stage, stage_label = _classify_cn_stage(ad, pd_s, ld, today_str)

    return {
        **item,
        "risk_level": risk_level,
        "risk_label": risk_label,
        "account_rule": f"零市值零资金信用申购（评级 {rating} · 顶格 100 万元，中签后缴款 ¥1000/签）",
        "stage": stage,
        "stage_label": stage_label,
    }


def _enrich_hk_ipo(item: dict[str, Any], today: date) -> dict[str, Any]:
    today_str = today.strftime("%Y-%m-%d")
    ad = item.get("apply_date") or ""
    ld = item.get("listing_date") or ""
    if ad == today_str:
        stage, stage_label = "apply_today", "今日开启招股"
    elif ld == today_str:
        stage, stage_label = "listing_today", "今日上市"
    elif ad and ad > today_str:
        stage, stage_label = "apply_upcoming", "即将招股"
    elif ad and ld and ad <= today_str < ld:
        stage, stage_label = "in_offer_or_wait", "招股/待上市"
    elif not ld:
        stage, stage_label = "listing_tbd", "待上市(待定)"
    else:
        stage, stage_label = "listed_recent", "近期已上市"

    return {
        **item,
        "account_rule": "港股证券账户现金/融资认购 · 港股首日无涨跌幅限制，重点看募资体量与基石阵容",
        "stage": stage,
        "stage_label": stage_label,
    }


def _load_raw_bundle(force: bool = False) -> dict[str, Any]:
    day_key = datetime.now().strftime("%Y-%m-%d")
    cache_key = f"ipo_radar:raw_bundle_v2:{day_key}"
    if not force:
        hit = cache.get(cache_key)
        if isinstance(hit, dict) and hit.get("a_raw") is not None:
            return hit

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        f_hs = pool.submit(_fetch_a_hs_ipos)
        f_bj = pool.submit(_fetch_a_bj_ipos)
        f_kzz = pool.submit(_fetch_kzz_list)
        f_hk = pool.submit(_fetch_hk_ipos)
        hs_rows, hs_st = f_hs.result()
        bj_rows, bj_st = f_bj.result()
        kzz_rows, kzz_st = f_kzz.result()
        hk_rows, hk_st = f_hk.result()

    a_merged = _merge_a_ipos(hs_rows, bj_rows)

    bundle = {
        "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "a_raw": a_merged,
        "kzz_raw": kzz_rows,
        "hk_raw": hk_rows,
        "sources_status": {
            "a_hs": hs_st,
            "a_bj": bj_st,
            "kzz": kzz_st,
            "hk": hk_st,
        },
    }
    has_any = bool(bundle["a_raw"] or bundle["kzz_raw"] or bundle["hk_raw"])
    cache.set(cache_key, bundle, ttl=7200 if has_any else 120)
    return bundle


def get_ipo_radar_workspace(
    week_offset: int | None = None,
    force: bool = False,
    today_override: date | None = None,
    bundle_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """获取跨市场每周打新雷达完整数据（默认周六/日自动预览下周，周一至周五看本周）。"""
    today = today_override or datetime.now().date()
    if week_offset is None:
        week_offset = 1 if today.weekday() >= 5 else 0

    w_start, w_end = _get_week_bounds(today, week_offset)
    w_start_s, w_end_s = w_start.strftime("%Y-%m-%d"), w_end.strftime("%Y-%m-%d")
    today_s = today.strftime("%Y-%m-%d")

    bundle = bundle_override if bundle_override is not None else _load_raw_bundle(force=force)
    a_raw = bundle.get("a_raw") or []
    kzz_raw = bundle.get("kzz_raw") or []
    hk_raw = bundle.get("hk_raw") or []

    thermo = _build_thermometer_30d(a_raw, today)
    a_enriched = [_enrich_a_ipo(r, thermo, today) for r in a_raw]
    kzz_enriched = [_enrich_kzz(r, today) for r in kzz_raw]
    hk_enriched = [_enrich_hk_ipo(r, today) for r in hk_raw]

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
    week_hk_apply = 0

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
                "risk_level": it["risk_level"],
                "risk_label": it["risk_label"],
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
                "risk_level": "medium",
                "risk_label": "16:00前留足资金防弃购",
                "val_label": "",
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
                "risk_level": it["risk_level"],
                "risk_label": "首日上市观察",
                "val_label": it["val_label"],
                "account_rule": f"上市板块：{it['board']}（前5个交易日不设涨跌幅限制）",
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
                "risk_level": it["risk_level"],
                "risk_label": it["risk_label"],
                "val_label": f"转股价值 {it['transfer_value']}" if it.get("transfer_value") else "",
                "account_rule": it["account_rule"],
            })

    for it in hk_enriched:
        if w_start_s <= (it.get("apply_date") or "") <= w_end_s:
            week_hk_apply += 1
            _add_ev(it["apply_date"], {
                "event_type": "apply",
                "event_label": "港股招股",
                "asset_type": "HK_IPO",
                "board": "港股主板",
                "industry": "港股新股",
                "main_business": "",
                "code": it["code"],
                "apply_code": it["code"],
                "name": it["name"],
                "price_text": f"HK${it['price_range_hkd']}",
                "risk_level": "medium",
                "risk_label": f"募资 {it['raise_hkd']}",
                "val_label": f"上市日 {it['listing_date'] or '待定'}",
                "account_rule": it["account_rule"],
            })
        elif w_start_s <= (it.get("listing_date") or "") <= w_end_s:
            _add_ev(it["listing_date"], {
                "event_type": "listing",
                "event_label": "港股上市",
                "asset_type": "HK_IPO",
                "board": "港股主板",
                "industry": "港股新股",
                "main_business": "",
                "code": it["code"],
                "apply_code": it["code"],
                "name": it["name"],
                "price_text": f"HK${it['price_range_hkd']}",
                "risk_level": "low",
                "risk_label": f"募资 {it['raise_hkd']}",
                "val_label": "首日无涨跌幅限制",
                "account_rule": it["account_rule"],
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
            today_alerts.append({
                "kind": "apply",
                "tag": f"今日A股申购·{it['board']}",
                "name": it["name"],
                "code": it["apply_code"] or it["code"],
                "detail": f"[{it['industry']}] 发行价¥{it['issue_price'] or '--'} · {it['val_label']} · {it['risk_label']}",
            })
        elif it.get("pay_date") == today_s and it.get("pay_date") != it.get("apply_date"):
            today_alerts.append({
                "kind": "pay",
                "tag": "今日中签缴款",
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
                "detail": f"[{it['industry']}] 发行价¥{it['issue_price'] or '--'} · 首日上市观察",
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
    for it in hk_enriched:
        if it.get("apply_date") == today_s:
            today_alerts.append({
                "kind": "apply",
                "tag": "今日港股招股",
                "name": it["name"],
                "code": f"HK:{it['code']}",
                "detail": f"招股价 HK${it['price_range_hkd']} · 募资 {it['raise_hkd']}",
            })

    week_tag = "本周" if week_offset == 0 else ("下周" if week_offset == 1 else f"偏移{week_offset}周")
    week_total_events = sum(len(d["events"]) for d in week_timeline)

    return clean_json({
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
            "week_hk_apply": week_hk_apply,
            "week_total_events": week_total_events,
            "today_alert_count": len(today_alerts),
        },
        "thermometer": thermo,
        "today_alerts": today_alerts,
        "week_timeline": week_timeline,
        "a_ipos": a_enriched[:25],
        "kzz_items": kzz_enriched[:20],
        "hk_ipos": hk_enriched[:20],
        "sources_status": bundle.get("sources_status") or {},
        "config": get_ipo_radar_config(),
        "ai_available": llm.available(),
        "compliance_footer": DEFAULT_IPO_COMPLIANCE_FOOTER,
    })


def get_today_ipo_banner() -> dict[str, Any]:
    """供盘前速递（08:25）静默调用的当日打新/缴款提醒条（无事返回 has_events=False）。"""
    try:
        ws = get_ipo_radar_workspace(week_offset=0, force=False)
        alerts = ws.get("today_alerts") or []
        if not alerts:
            return {"has_events": False, "summary_line": "", "items": []}
        parts = [f"【{a['tag']}】{a['name']}({a['code']})" for a in alerts[:4]]
        return {
            "has_events": True,
            "count": len(alerts),
            "summary_line": "今日打新/缴款提醒：" + "；".join(parts),
            "items": alerts[:4],
        }
    except Exception as e:  # noqa: BLE001
        log.debug("盘前打新联动提醒跳过: %s", e)
        return {"has_events": False, "summary_line": "", "items": []}


def generate_ipo_weekly_ai_digest(week_offset: int | None = None, custom_focus: str = "") -> dict[str, Any]:
    """按需为目标周的打新标的生成 1 句话主营白话 + 合规对客微信提醒底稿。"""
    if not llm.available():
        raise llm.LLMError("尚未配置 AI 模型 Key，请先在系统设置中完成配置")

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
                "val_label": ev["val_label"],
                "risk_label": ev["risk_label"],
                "account_rule": ev["account_rule"],
            })

    sys_prompt = (
        "你是一位资深持牌券商投顾，正在为客户准备【每周打新日历与客观排雷提醒】。\n"
        "严格遵守以下合规与专业红线：\n"
        "1. 绝对禁止出现'建议申购'、'建议打新'、'闭眼打'、'无脑申购'、'稳赚'、'必涨'、'大肉签保赚'等违规表述；"
        "必须使用客观中性的表达，如'发行估值较行业折价'、'近期新股破发率处于低位'、'高价发行需留意波动风险'、'符合权限的客户可留意申购窗口'。\n"
        "2. 严格基于输入 JSON 中的真实标的、日期、PE 与近 30 日打新温度计作答，绝不编造未出现的新股或中签率。\n"
        "3. 若本周/下周暂无新股或转债安排，wechat_draft 简短告知客户下周暂无打新安排、并顺手播报近 30 天新股首日水温即可。\n"
        "返回严格 JSON：{\n"
        '  "items_intro": {\n'
        '    "<code>": {\n'
        '      "plain_intro": "1句话大白话解释主营业务或赛道定位（不超过32字）",\n'
        '      "watch_point": "1句话核心看点或客观风险点（不超过28字）"\n'
        "    }\n"
        "  },\n"
        '  "wechat_draft": "适合私聊或微信群发的周度打新提醒文案（分段清晰、带时间节点、北交所现金/缴款提醒、末尾带合规风险提示）"\n'
        "}"
    )
    user_prompt = json.dumps(
        {
            "week_label": ws["week_label"],
            "thermometer_30d": {
                "sample_count": thermo.get("sample_count"),
                "break_rate_pct": thermo.get("break_rate_pct"),
                "median_first_day_pct": thermo.get("median_first_day_pct"),
                "median_profit_yuan": thermo.get("median_profit_yuan"),
                "temp_label": thermo.get("temp_label"),
            },
            "events": active_events,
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
    draft = str(parsed.get("wechat_draft") or "").strip()
    comp = check_advisor_compliance(draft) if draft else {"passed": True, "hits": []}
    return {
        "ok": True,
        "week_label": ws["week_label"],
        "items_intro": parsed.get("items_intro") or {},
        "wechat_draft": draft,
        "compliance": comp,
        "model": model_tag or "",
    }


def build_weekly_ipo_push_markdown(ws: dict[str, Any]) -> tuple[str, str]:
    counts = ws.get("summary_counts") or {}
    thermo = ws.get("thermometer") or {}
    title = f"每周打新雷达｜{ws['week_label']}（A股{counts.get('week_a_apply', 0)} · 转债{counts.get('week_kzz_apply', 0)} · 港股{counts.get('week_hk_apply', 0)}）"

    lines = [
        f"**{ws['week_label']} 跨市场打新监控汇总**",
        f"- 近30日A股打新水温：**{thermo.get('temp_label', '待补充')}**（样本 {thermo.get('sample_count', 0)} 只，破发率 {thermo.get('break_rate_pct') if thermo.get('break_rate_pct') is not None else '--'}%，首日涨幅中位数 {thermo.get('median_first_day_pct') if thermo.get('median_first_day_pct') is not None else '--'}%）",
        "",
    ]

    total_ev = int(counts.get("week_total_events") or 0)
    if total_ev == 0:
        lines.append("下周暂未查询到 A 股新股、可转债或港股新股招股排期，后续如有新增排期将在每日 08:25 盘前速递中自动提醒。")
    else:
        for day in ws.get("week_timeline") or []:
            evs = day.get("events") or []
            if not evs:
                continue
            lines.append(f"**{day['label']}**")
            for ev in evs:
                extra = f"｜{ev['val_label']}" if ev.get("val_label") else ""
                ind_tag = f"【{ev['industry']}】" if ev.get("industry") else ""
                lines.append(
                    f"- [{ev['event_label']}·{ev['board']}] **{ev['name']}**（{ev['apply_code'] or ev['code']}）{ind_tag}· {ev['price_text']}{extra} · {ev['risk_label']}"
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
