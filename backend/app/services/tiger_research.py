"""Point-in-time research. Only complete same-provider daily return series qualify."""
from contextlib import closing
from datetime import date
from math import prod
from statistics import median
import sqlite3

from ..config import MARKET_DB_PATH

TABLE = """CREATE TABLE IF NOT EXISTS tiger_close_tx(
day TEXT, code TEXT, pct REAL, amount REAL, close REAL, high REAL, name TEXT,
PRIMARY KEY(day,code)) WITHOUT ROWID"""


def capture_close(frame, day, path=MARKET_DB_PATH):
    # Date and session must be verified on each quote, not inferred from request time.
    if frame is None or "quote_time" not in frame:
        return
    from .ths_industry_service import get_stock_industry_map
    industries = get_stock_industry_map()
    prefix = day.replace("-", "")
    rows = [(day, str(r.code), float(r.pct), float(r.amount), float(r.price), float(r.high), str(r.name))
            for r in frame.dropna(subset=["pct","price","amount","high"]).itertuples()
            if str(r.quote_time).startswith(prefix) and str(r.quote_time)[8:12] >= "1500"
            and r.volume > 0 and r.amount > 0 and r.price > 0]
    if len(rows) >= 3500:
        with closing(sqlite3.connect(path, timeout=2)) as db, db:
            db.execute(TABLE)
            db.execute("""CREATE TABLE IF NOT EXISTS tiger_close_industry(
                day TEXT,code TEXT,industry TEXT,PRIMARY KEY(day,code)) WITHOUT ROWID""")
            db.executemany("INSERT OR REPLACE INTO tiger_close_industry VALUES(?,?,?)",
                [(day, row[1], industries[row[1]]) for row in rows if row[1] in industries])
            db.executemany("INSERT OR REPLACE INTO tiger_close_tx VALUES(?,?,?,?,?,?,?)", rows)


def outcomes(days, universe, min_count=3500):
    result = {}
    for n in (3, 5, 10, 20):
        if len(days) < n:
            continue
        series = days[-n:]
        common = set.intersection(*(set(r) for r in series))
        if len(common) < max(min_count, universe * .9):
            continue
        gains = [prod(1 + day[c]/100 for day in series)-1 for c in common]
        result[str(n)] = dict(count=len(common), win=round(100*sum(g>1e-9 for g in gains)/len(common),1),
                              median=round(median(gains)*100,2))
    if len(days) >= 2:
        prev, cur = days[-2:]
        losers = [c for c in prev if prev[c]<0 and c in cur]
        if losers and len(prev.keys() & cur.keys()) >= max(min_count, universe*.9):
            result["repair"] = dict(count=len(losers), recovered=sum(
                (1+prev[c]/100)*(1+cur[c]/100)>=1-1e-9 for c in losers))
    return result


def position(rows):
    if len(rows)<2:
        return {}
    close, vol = rows[-1][1:3]
    prior = rows[:-1]
    week = {}
    for d,p,v,*_ in rows:
        week[date.fromisoformat(d).isocalendar()[:2]] = p
    r = dict(samples=len(rows), previous_low=min(x[1] for x in prior[-20:]),
             previous_high=max(x[1] for x in prior[-20:]), weekly_closes=list(week.values())[-6:],
             volume_rank={str(n):round(100*sum(x[2]<=vol for x in rows[-n:])/n,1)
                          for n in (20,60,120,250) if len(rows)>=n})
    r["recent_min"] = min(x[2] for x in rows[-20:])
    r["heavy_closes"] = [x[1] for x in sorted(prior[-60:], key=lambda x:-x[2])[:3]]
    for a,b in reversed(list(zip(prior,prior[1:]))[-20:]):
        if b[1]>a[1]*1.01 and b[2]>a[2]*1.1:
            r["expansion"] = dict(day=b[0], close_mid=round((a[1]+b[1])/2,2))
            break
    if len(rows)>=3 and prior[-1][1]<prior[-2][1]:
        r["recovery_pct"]=round(100*(close-prior[-1][1])/(prior[-2][1]-prior[-1][1]),1)
    return r


def research(data, path=MARKET_DB_PATH):
    day=data["date"]
    b=data.get("breadth") or {}
    sh=next((x for x in data.get("indices",[]) if "上证" in x.get("name","")),{})
    pct=sh.get("pct")
    diff=data.get("turnover_diff_yi")
    up,down=b.get("up"),b.get("down")
    tags=[]
    if diff is not None and diff:
        tags.append("缩量" if diff<0 else "放量")
    if pct is not None and abs(pct)<.4:
        tags.append("横盘")
    if up is not None and down is not None and up+down:
        if max(up,down)>.7*(up+down):
            tags.append("普涨" if up>down else "普跌")
    if any((x.get("high") or 0) > (x.get("price") or 0)*1.01 and x.get("price") for x in data.get("indices",[])):
        tags.append("冲高")
    info=dict(tags=tags, earning={}, sectors=[], core=[], events=[], position={})
    etf=data.get("etf_flow_summary") or {}
    if etf.get("available") and etf.get("latest_date") and str(etf["latest_date"])<=day and etf.get("latest_diff_yi") is not None:
        info["etf"]={"day":etf["latest_date"],"change":etf["latest_diff_yi"]}
    dt=date.fromisoformat(day)
    if dt.day>=25:
        info["events"].append("季末" if dt.month%3==0 else "月末")
    if dt.month in (4,8,10):
        info["events"].append("定期报告披露窗口")
    if not path.exists():
        return info
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
        tables={x[0] for x in db.execute("select name from sqlite_master where type='table'")}
        if "market_daily_facts" not in tables:
            return info
        rows=list(db.execute("""select date,sh_close,total_turnover_yi from market_daily_facts
          where date<? and sh_close>0 and total_turnover_yi>0 order by date desc limit 249""",(day,)))[::-1]
        dates=[r[0] for r in rows[-20:]]+[day]
        if sh.get("price") and data.get("total_turnover_yi"):
            info["position"]=position(rows+[(day,sh["price"],data["total_turnover_yi"])])
            if info["position"].get("recovery_pct",0)>0:
                tags.append("修复")
        if "industry_daily_facts" in tables:
            if rows:
                yesterday=list(db.execute("select board_name from industry_daily_facts where date=? and pct>0 order by pct desc limit 3",(rows[-1][0],)))
                today={s["name"]:s.get("pct") for s in (data.get("industry_top") or [])+(data.get("industry_bottom") or [])}
                info["last_leaders"]=[dict(name=x[0],pct=today[x[0]]) for x in yesterday if x[0] in today]
            for sector in (data.get("industry_top") or [])[:4]+(data.get("industry_bottom") or [])[:2]:
                hist=list(db.execute("""select date,pct,amount_yi from industry_daily_facts
                    where board_name=? and date<? order by date desc limit 19""",(sector["name"],day)))
                series=[(day,sector.get("pct"),sector.get("amount_yi"))]+hist
                s={"name":sector["name"], "leader":sector.get("leader")}
                for n in (3,5,10,20):
                    if [x[0] for x in series[:n]]==dates[::-1][:n] and len(series)>=n and all(x[1] is not None for x in series[:n]):
                        s[str(n)]=round(100*(prod(1+x[1]/100 for x in series[:n])-1),2)
                if sector.get("amount_yi") and data.get("total_turnover_yi"):
                    s["share"]=round(100*sector["amount_yi"]/data["total_turnover_yi"],2)
                info["sectors"].append(s)
        if "tiger_close_tx" not in tables:
            return info
        # Reject gaps in the review archive instead of shortening the holding period.
        from .market_calendar import local_dates
        sessions=sorted(d for d in local_dates() if d<=day)[-21:]
        if not sessions or sessions[-1]!=day:
            return info
        snapshots={}
        for d,c,p in db.execute("select day,code,pct from tiger_close_tx where day between ? and ?",(sessions[0],day)):
            snapshots.setdefault(d,{})[c]=p
        info["samples"]=len(snapshots.get(day,{}))
        if not info["samples"]:
            return info
        info["earning"]=outcomes([snapshots.get(d,{}) for d in sessions],(up or 0)+(down or 0))
        if "tiger_close_industry" in tables:
            groups={}
            for code,industry in db.execute("select code,industry from tiger_close_industry where day=?",(day,)):
                groups.setdefault(industry,set()).add(code)
            for sector in info["sectors"]:
                members=groups.get(sector["name"], set())
                if len(members)>=10:
                    sector["earning"]=outcomes([{c:day_rows[c] for c in members if c in day_rows}
                        for day_rows in (snapshots.get(d,{}) for d in sessions)], len(members),10)
        for name,change,amt,last,high,price in db.execute("""select a.name,a.pct,a.amount,b.amount,a.high,a.close
            from tiger_close_tx a left join tiger_close_tx b on a.code=b.code and b.day=?
            where a.day=? order by a.amount desc limit 5""",(sessions[-2] if len(sessions)>1 else "",day)):
            info["core"].append(dict(name=name,pct=change,amount_yi=round(amt/1e8,1),
                amount_ratio=round(amt/last,2) if last else None,off_high=round((price/high-1)*100,2) if high else None))
    return info


def prior_position(day, path=MARKET_DB_PATH):
    """Compact prior-session anchors for open/live views. No current close."""
    if not path.exists():
        return {}
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
        if not db.execute("select 1 from sqlite_master where name='market_daily_facts'").fetchone():
            return {}
        rows=list(db.execute("""select date,sh_close,total_turnover_yi from market_daily_facts
          where date<? and sh_close>0 and total_turnover_yi>0 order by date desc limit 250""",(day,)))[::-1]
        if len(rows)<2:
            return {}
        tags=[]
        if rows[-1][2]!=rows[-2][2]:
            tags.append("放量" if rows[-1][2]>rows[-2][2] else "缩量")
        if abs(rows[-1][1]/rows[-2][1]-1)<.004:
            tags.append("横盘")
        return dict(tags=tags,previous_session=rows[-1][0],prior_position=position(rows))
