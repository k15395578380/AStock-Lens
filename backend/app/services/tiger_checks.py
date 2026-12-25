"""Evaluate explicit, measurable observations. Do not infer a forecast from sentiment."""
import re

LIMITS = {"上涨家数":"up", "下跌家数":"down","涨停家数":"limit_up","跌停家数":"limit_down"}
SIGNAL = re.compile(r"(成交额?|量能|沪指|上证(?:综指|指数)?|上涨家数|下跌家数|涨停家数|跌停家数)"
                    r"(?:收盘|全天|能够|重新|能否|是否|回到|放大至|达到|要|回落至|在|维持在|站上|守住|突破|超过|低于|少于|跌破|不低于|不超过|缩至){1,4}"
                    r"([\d,]+(?:\.\d+)?)\s*(万亿|亿|点|家)(以上|以下)?")


def checks(previous, data, intraday=False):
    b=data.get("breadth") or {}
    sh=next((x.get("price") for x in data.get("indices",[]) if x.get("symbol")=="sh000001" or x.get("name") in ("上证综指","上证指数","沪指")),None)
    results=[]
    for row in previous:
        for s in row.get("signals") or []:
            for m in SIGNAL.finditer(s):
                name,num,unit,end=m.groups()
                try:
                    threshold=float(num.replace(",",""))*(10000 if unit=="万亿" else 1)
                except ValueError:
                    continue
                if name in LIMITS and unit=="家":
                    actual=b.get(LIMITS[name])
                elif name in ("成交额","成交","量能") and unit in ("亿","万亿"):
                    if intraday:
                        continue
                    actual=data.get("total_turnover_yi")
                elif unit=="点" and name.startswith(("上证","沪指")):
                    actual=sh
                else:
                    continue
                if actual is None:
                    continue
                text=m.group()
                if "不超过" in text or end=="以下":
                    ok=actual<=threshold
                elif any(k in text for k in ("低于","少于","跌破")) and "不低于" not in text:
                    ok=actual<threshold
                elif any(k in text for k in ("突破","超过")):
                    ok=actual>threshold
                elif "缩至" in text or "回落至" in text:
                    ok=actual<=threshold
                else:
                    ok=actual>=threshold
                status=("暂达" if ok else "暂未达到") if intraday else ("达到" if ok else "未达到")
                line=f"{row['label']}关注的「{text}」{status}，实际{actual:g}{'亿' if unit=='万亿' else unit}"
                if line not in results:
                    results.append(line)
    return results[:3]
