"""Offline as-of snapshot projections. No model calls or archive writes."""
from pathlib import Path
import json
import sqlite3
import sys
from contextlib import closing
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.config import SQLITE_PATH
from app.services.tiger_card import present, close_read
from app.services.tiger_research import research

def replay():
    with closing(sqlite3.connect(SQLITE_PATH.as_uri()+"?mode=ro",uri=True)) as conn:
        for day,raw in conn.execute("select date,data from reports where kind='market_review' and ref='daily' order by date"):
            source=json.loads(raw)
            legacy=not source.get("client_card")
            if legacy:
                view,variables,signals=close_read(source,research(source))
                source["client_card"]=dict(stage_verdict=view,key_variables=variables,watch_signals=signals)
            before=source["client_card"].get("headline") or (source.get("card_hero") or {}).get("template_headline")
            assert source.get("date")==day
            result=present(source)
            assert all(x["day"]<=day and not (x["day"]==day and x["label"]=="收盘") for x in result["previous_views"])
            points=result["client_card"]["key_points"]
            assert points and all(p["title"] in result["client_card"]["wechat_text"] for p in points)
            yield dict(day=day, legacy=legacy, old=before, new=result["client_card"].get("headline"),
                       samples=result["research"]["position"].get("samples",0), topics=[p["tag"] for p in points],
                       views=[x["label"] for x in result["previous_views"]])

if __name__=="__main__":
    for entry in replay():
        print(json.dumps(entry,ensure_ascii=False))
