"""跨市场（A股 + 港股）标的与中文简称解析器。

支持直接粘贴客户发来的微信文本（如："老铺黄金，交通银行，浪潮信息，携程集团，腾讯控股..."）
或混合代码（SH:600519、00700.HK、601328、06181），自动解析为统一标的格式：
- A 股：market="A", code="600519", canonical="SH:600519", tx_symbol="sh600519", currency="CNY"
- 港股：market="HK", code="00700", canonical="HK:00700", tx_symbol="r_hk00700", currency="HKD"
"""
from __future__ import annotations

import logging
import re
from typing import Any

import akshare as ak

from ..datasource.akshare_source import market_prefix, tracked_call
from ..market_store import market_store
from . import cache
from .ths_industry_service import _load_ths_mapping

log = logging.getLogger(__name__)

# 高频港股 + A/H 核心白马种子表（零网络延迟，优先精确命中）
HK_SEED_ALIASES: dict[str, tuple[str, str]] = {
    "老铺黄金": ("06181", "老铺黄金"),
    "腾讯控股": ("00700", "腾讯控股"),
    "腾讯": ("00700", "腾讯控股"),
    "携程集团": ("09961", "携程集团-S"),
    "携程集团-S": ("09961", "携程集团-S"),
    "携程": ("09961", "携程集团-S"),
    "小米集团": ("01810", "小米集团-W"),
    "小米集团-W": ("01810", "小米集团-W"),
    "小米": ("01810", "小米集团-W"),
    "农夫山泉": ("09633", "农夫山泉"),
    "美团": ("03690", "美团-W"),
    "美团-W": ("03690", "美团-W"),
    "理想汽车": ("02015", "理想汽车-W"),
    "理想汽车-W": ("02015", "理想汽车-W"),
    "理想": ("02015", "理想汽车-W"),
    "安踏体育": ("02020", "安踏体育"),
    "安踏": ("02020", "安踏体育"),
    "阿里巴巴": ("09988", "阿里巴巴-W"),
    "阿里巴巴-W": ("09988", "阿里巴巴-W"),
    "阿里": ("09988", "阿里巴巴-W"),
    "比亚迪股份": ("01211", "比亚迪股份"),
    "泡泡玛特": ("09992", "泡泡玛特"),
    "中芯国际": ("00981", "中芯国际"),
    "京东集团": ("09618", "京东集团-SW"),
    "京东": ("09618", "京东集团-SW"),
    "网易": ("09999", "网易-S"),
    "快手": ("01024", "快手-W"),
    "吉利汽车": ("00175", "吉利汽车"),
    "小鹏汽车": ("09868", "小鹏汽车-W"),
    "蔚来": ("09866", "蔚来-SW"),
    "李宁": ("02331", "李宁"),
    "蒙牛乳业": ("02319", "蒙牛乳业"),
    "海底捞": ("06862", "海底捞"),
    "申洲国际": ("02313", "申洲国际"),
    "蜜雪集团": ("02097", "蜜雪集团"),
    "蜜雪冰城": ("02097", "蜜雪集团"),
    "毛戈平": ("01318", "毛戈平"),
    "友邦保险": ("01299", "友邦保险"),
    "汇丰控股": ("00005", "汇丰控股"),
    "香港交易所": ("00388", "香港交易所"),
    "港交所": ("00388", "香港交易所"),
    "中国移动": ("00941", "中国移动"),
    "中国海洋石油": ("00883", "中国海洋石油"),
    "中海油": ("00883", "中国海洋石油"),
    "中国神华": ("01088", "中国神华"),
    "药明生物": ("02269", "药明生物"),
    "百济神州": ("06160", "百济神州"),
    "舜宇光学科技": ("02382", "舜宇光学科技"),
    "联想集团": ("00992", "联想集团"),
    "名创优品": ("09896", "名创优品"),
    "华润啤酒": ("00291", "华润啤酒"),
    "青岛啤酒股份": ("00168", "青岛啤酒股份"),
    "东方甄选": ("01797", "东方甄选"),
    "哔哩哔哩": ("09626", "哔哩哔哩-W"),
    "百度集团": ("09888", "百度集团-SW"),
    "同程旅行": ("00780", "同程旅行"),
    "中银香港": ("02388", "中银香港"),
}

# A+H 两地上市时默认优先按 A 股核心代码解析的常用简名
A_SEED_ALIASES: dict[str, tuple[str, str]] = {
    "交通银行": ("601328", "交通银行"),
    "浪潮信息": ("000977", "浪潮信息"),
    "立讯精密": ("002475", "立讯精密"),
    "招商银行": ("600036", "招商银行"),
    "贵州茅台": ("600519", "贵州茅台"),
    "茅台": ("600519", "贵州茅台"),
    "中国平安": ("601318", "中国平安"),
    "山西汾酒": ("600809", "山西汾酒"),
    "汾酒": ("600809", "山西汾酒"),
    "华泰证券": ("601688", "华泰证券"),
    "宁波银行": ("002142", "宁波银行"),
    "工商银行": ("601398", "工商银行"),
    "建设银行": ("601939", "建设银行"),
    "农业银行": ("601288", "农业银行"),
    "中国银行": ("601988", "中国银行"),
    "宁德时代": ("300750", "宁德时代"),
    "比亚迪": ("002594", "比亚迪"),
    "五粮液": ("000858", "五粮液"),
    "泸州老窖": ("000568", "泸州老窖"),
    "美的集团": ("000333", "美的集团"),
    "长江电力": ("600900", "长江电力"),
    "中信证券": ("600030", "中信证券"),
    "东方财富": ("300059", "东方财富"),
    "工业富联": ("601138", "工业富联"),
    "中际旭创": ("300308", "中际旭创"),
    "寒武纪": ("688256", "寒武纪-U"),
    "海光信息": ("688041", "海光信息"),
    "北方华创": ("002371", "北方华创"),
    "紫金矿业": ("601899", "紫金矿业"),
    "海康威视": ("002415", "海康威视"),
    "迈瑞医疗": ("300760", "迈瑞医疗"),
    "恒瑞医药": ("600276", "恒瑞医药"),
    "药明康德": ("603259", "药明康德"),
    "伊利股份": ("600887", "伊利股份"),
    "格力电器": ("000651", "格力电器"),
    "中国海油": ("600938", "中国海油"),
    "中国石油": ("601857", "中国石油"),
}

NOISE_TOKENS = {
    "我好奇这些企业基本面",
    "还有合适的价格",
    "请帮我看看",
    "基本面",
    "合适的价格",
    "估值",
    "怎么样",
    "能买吗",
    "怎么看",
    "以及",
    "还有",
    "谢谢",
}


def _load_hk_spot_name_map() -> dict[str, tuple[str, str]]:
    """按 24h 缓存拉取港股名称->代码映射（若东财接口偶发限流则返回空字典，由种子表兜底）。"""
    def _pull() -> dict[str, tuple[str, str]]:
        try:
            df = tracked_call("港股名称字典(东财)", ak.stock_hk_spot_em, push2=True, retries=0)
            if df is None or df.empty:
                return {}
            out: dict[str, tuple[str, str]] = {}
            for _, r in df.iterrows():
                code = str(r.get("代码") or "").strip().zfill(5)
                nm = str(r.get("名称") or "").strip()
                if code.isdigit() and len(code) == 5 and nm:
                    clean_nm = nm.replace("-W", "").replace("-SW", "").replace("-S", "").replace("-B", "")
                    out[nm] = (code, nm)
                    out.setdefault(clean_nm, (code, nm))
            return out
        except Exception as e:  # noqa: BLE001
            log.debug("港股名称字典跳过（使用种子表兜底）: %s", e)
            return {}

    return cache.cached("research:hk_name_map_v1", ttl=86400, fn=_pull) or {}


def _build_a_stock_lookup() -> tuple[dict[str, str], dict[str, str]]:
    """从 DuckDB 全市场股票表构建 code->name 与 name->code 映射。"""
    def _load() -> tuple[dict[str, str], dict[str, str]]:
        c2n: dict[str, str] = {}
        n2c: dict[str, str] = {}
        try:
            rows = market_store.search_stocks("", limit=6000)
            for r in rows:
                c = str(r.get("code") or "").zfill(6)
                n = str(r.get("name") or "").strip().replace(" ", "")
                if c and n:
                    c2n[c] = n
                    n2c[n] = c
        except Exception:
            pass
        return c2n, n2c

    return cache.cached("research:a_lookup_v1", ttl=43200, fn=_load) or ({}, {})


def _build_ths_code_industry_map() -> dict[str, dict[str, str]]:
    """从同花顺映射表安全构建 {6位代码: {"l1": 一级行业, "l2": 二级行业}}。"""
    def _load() -> dict[str, dict[str, str]]:
        mapping = _load_ths_mapping() or {}
        by_l2 = mapping.get("by_l2") or {}
        out: dict[str, dict[str, str]] = {}
        for l2_name, arr in by_l2.items():
            if not isinstance(arr, list):
                continue
            for it in arr:
                if not isinstance(it, dict):
                    continue
                c = str(it.get("code") or "").zfill(6)
                if c:
                    out[c] = {
                        "l1": str(it.get("l1") or ""),
                        "l2": str(it.get("l2") or l2_name or ""),
                    }
        # 兜底：若仅存在 by_code（dict[str, str]）
        by_code = mapping.get("by_code") or {}
        for c, val in by_code.items():
            cc = str(c).zfill(6)
            if cc not in out:
                if isinstance(val, dict):
                    out[cc] = {"l1": str(val.get("l1") or ""), "l2": str(val.get("l2") or "")}
                elif isinstance(val, str):
                    out[cc] = {"l1": "", "l2": val}
        return out

    return cache.cached("research:ths_code_ind_v1", ttl=43200, fn=_load) or {}


def _make_a_item(code: str, name: str, ths_by_code: dict[str, Any]) -> dict[str, Any]:
    c = str(code).zfill(6)
    pfx = market_prefix(c).upper()
    raw_ind = ths_by_code.get(c)
    if isinstance(raw_ind, dict):
        l1 = str(raw_ind.get("l1") or "")
        l2 = str(raw_ind.get("l2") or "")
    elif isinstance(raw_ind, str):
        l1, l2 = "", raw_ind
    else:
        l1, l2 = "", ""
    return {
        "market": "A",
        "code": c,
        "canonical": f"{pfx}:{c}",
        "tx_symbol": f"{pfx.lower()}{c}",
        "name": name or c,
        "currency": "CNY",
        "currency_symbol": "¥",
        "ths_l1": l1,
        "ths_l2": l2,
    }


def _make_hk_item(code: str, name: str) -> dict[str, Any]:
    c = str(code).zfill(5)
    return {
        "market": "HK",
        "code": c,
        "canonical": f"HK:{c}",
        "tx_symbol": f"r_hk{c}",
        "kline_symbol": f"hk{c}",
        "name": name or f"HK:{c}",
        "currency": "HKD",
        "currency_symbol": "HK$",
        "ths_l1": "",
        "ths_l2": "",
    }


def resolve_client_stocks_text(raw_text: str, max_items: int = 30) -> dict[str, Any]:
    """解析客户发来的混合文本/代码列表，返回已解析标的与未识别词条。"""
    txt = str(raw_text or "").strip()
    if not txt:
        return {"items": [], "unresolved": []}

    raw_tokens = [
        t.strip()
        for t in re.split(r"[,，、;；\n\r\t|/]+|\s{2,}", txt)
        if t and t.strip()
    ]
    # 若整句只有空格分隔且没有标点，再按单空格切
    if len(raw_tokens) == 1 and " " in raw_tokens[0]:
        raw_tokens = [t.strip() for t in raw_tokens[0].split(" ") if t.strip()]

    ths_by_code = _build_ths_code_industry_map()
    a_c2n, a_n2c = _build_a_stock_lookup()
    hk_map_lazy: dict[str, tuple[str, str]] | None = None

    resolved: list[dict[str, Any]] = []
    unresolved: list[str] = []
    seen_canonical: set[str] = set()

    for tok in raw_tokens:
        if len(resolved) >= max_items:
            break
        clean = tok.strip().strip("。！!？?\"'“”‘’()（）")
        if not clean or clean in NOISE_TOKENS or len(clean) > 30:
            continue
        if any(k in clean for k in ("好奇", "合适", "价格", "基本面")) and len(clean) >= 6:
            continue

        item: dict[str, Any] | None = None

        # 1. 显式港股格式: HK:00700 / 00700.HK / 06181
        m_hk = re.fullmatch(r"(?:HK[:：]?|hk[:：]?)?(\d{5})(?:\.HK|\.hk)?", clean)
        if m_hk:
            hk_code = m_hk.group(1)
            hk_nm = next((v[1] for v in HK_SEED_ALIASES.values() if v[0] == hk_code), "")
            if not hk_nm:
                if hk_map_lazy is None:
                    hk_map_lazy = _load_hk_spot_name_map()
                hk_nm = next((v[1] for v in hk_map_lazy.values() if v[0] == hk_code), f"HK:{hk_code}")
            item = _make_hk_item(hk_code, hk_nm)

        # 2. 显式 A 股格式: SH:600519 / 600519 / 000977.SZ
        if item is None:
            m_a = re.fullmatch(r"(?:SH|SZ|BJ|sh|sz|bj)?[:：]?(\d{6})(?:\.(?:SH|SZ|BJ|sh|sz|bj))?", clean)
            if m_a:
                acode = m_a.group(1)
                aname = a_c2n.get(acode) or next((v[1] for v in A_SEED_ALIASES.values() if v[0] == acode), "")
                if not aname:
                    hits = market_store.search_stocks(acode, limit=3)
                    if hits:
                        aname = str(hits[0].get("name") or acode)
                item = _make_a_item(acode, aname or acode, ths_by_code)

        # 3. A 股种子别名 + DuckDB 精确/模糊匹配
        if item is None and clean in A_SEED_ALIASES:
            acode, aname = A_SEED_ALIASES[clean]
            item = _make_a_item(acode, aname, ths_by_code)

        if item is None and clean in a_n2c:
            acode = a_n2c[clean]
            item = _make_a_item(acode, clean, ths_by_code)

        # 4. 港股种子别名
        if item is None and clean in HK_SEED_ALIASES:
            hk_code, hk_nm = HK_SEED_ALIASES[clean]
            item = _make_hk_item(hk_code, hk_nm)

        # 5. DuckDB A 股模糊搜索
        if item is None:
            hits = market_store.search_stocks(clean, limit=5)
            exact = next((h for h in hits if str(h.get("name") or "").replace(" ", "") == clean), None)
            pick = exact or (hits[0] if hits and clean in str(hits[0].get("name") or "") else None)
            if pick:
                item = _make_a_item(str(pick["code"]), str(pick["name"]), ths_by_code)

        # 6. 港股在线名称映射兜底
        if item is None:
            if hk_map_lazy is None:
                hk_map_lazy = _load_hk_spot_name_map()
            if clean in hk_map_lazy:
                hk_code, hk_nm = hk_map_lazy[clean]
                item = _make_hk_item(hk_code, hk_nm)
            else:
                fuzzy_hk = next((v for k, v in hk_map_lazy.items() if clean in k), None)
                if fuzzy_hk:
                    item = _make_hk_item(fuzzy_hk[0], fuzzy_hk[1])

        if item is not None:
            if item["canonical"] not in seen_canonical:
                seen_canonical.add(item["canonical"])
                resolved.append(item)
        else:
            unresolved.append(clean)

    return {"items": resolved, "unresolved": unresolved}
