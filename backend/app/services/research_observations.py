"""Bounded, observed-at facts. No pulls, guesses about publication, or V1 migration."""
from datetime import date
import json
import logging
import math
import os


from ..market_store import market_store

log = logging.getLogger(__name__)
STATEMENTS = {
    "fcf": ("fcf_yi", "ocf_yi", "capex_yi"),
    "net_cash": ("net_cash_yi", "cash_yi", "interest_debt_yi"),
    "contract_liab": ("value_yi", "yoy_pct"),
    "rd_intensity": ("rd_yi", "rd_ratio_pct"),
}
FIELDS = {
    "finance": ("report_period", "cur_fy", "cur_eps", "analyst_count", "profit_yoy", "rev_yoy", "ocfps"),
    "valuation": ("cur_pe_ttm", "pe_pct_5y", "pb_pct_5y"),
    "dividend": ("year", "dps", "provider"),
}


def observe(code, kind, data):
    if os.getenv("ASTOCK_RESEARCH_OBSERVATIONS", "1") == "0":
        return
    values = {k: data[k] for k in FIELDS[kind] if data.get(k) is not None}
    if not any(isinstance(v, (float, int)) and math.isfinite(v) for v in values.values()):
        return
    try:
        market_store.record_research_change("A:" + code, kind, values)
    except Exception:
        log.warning("研究观察留存失败 %s %s", code, kind, exc_info=True)


def company_facts(cutoff, codes):
    """Only return fields actually observed by cutoff. Legacy F10 is partial."""
    if not codes:
        return []
    result = []
    for key, items in market_store.research_rows(codes, cutoff).items():
        facts = []
        for dataset, payload, stamp in items:
            try:
                raw = json.loads(payload)
                if dataset == "observations":
                    for kind in FIELDS:
                        valid = [x for x in raw.get(kind, []) if x["at"][:10] <= cutoff]
                        if not valid:
                            continue
                        entry = dict(valid[-1])
                        if kind == "finance" and entry.get("cur_eps") is not None and entry.get("cur_fy"):
                            prior = next((x for x in reversed(valid[:-1]) if x.get("cur_fy") == entry["cur_fy"]
                                          and x.get("cur_eps") is not None and x["cur_eps"] != entry["cur_eps"]), None)
                            if prior:
                                entry.update(previous_eps=prior["cur_eps"], previous_at=prior["at"],
                                             revision=round(entry["cur_eps"] - prior["cur_eps"], 4))
                        facts.append(dict(entry, kind=kind, source=entry.get("provider") or ("东财" if kind == "valuation" else "同花顺")))
                else:
                    statements = raw.get("three_stmt_raw") or {}
                    for kind, fields in STATEMENTS.items():
                        node = statements.get(kind) or {}
                        if not isinstance(node, dict) or any(f["kind"] == kind for f in facts):
                            continue
                        period = node.get("period")
                        try:
                            if date.fromisoformat(period).isoformat() != period or period > min(cutoff, stamp[:10]):
                                continue
                        except (ValueError, TypeError):
                            continue
                        if kind == "net_cash" and node.get("debt_complete") is not True:
                            continue
                        if kind == "fcf" and node.get("capex_yi") == 0 and not node.get("capex_observed"):
                            continue
                        values = {k: node[k] for k in fields if type(node.get(k)) in (int, float)
                                  and math.isfinite(node[k])}
                        if fields[0] in values:
                            facts.append(dict(kind=kind, at=stamp, period=period, source="同花顺 / " + dataset,
                                              partial=dataset == "deep_f10_v1", **values))
            except (ValueError, KeyError, TypeError, AttributeError):
                log.warning("无效研究台账 %s %s", key, dataset)
        if facts:
            result.append({"code": key[2:], "facts": facts})
    return result
