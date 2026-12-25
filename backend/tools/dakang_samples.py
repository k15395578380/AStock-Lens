import sqlite3,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.config import SQLITE_PATH
from app.services.tiger_card import present,close_read
from app.services.tiger_research import research
db=sqlite3.connect(SQLITE_PATH.as_uri()+'?mode=ro',uri=True)
rows=[]
for raw, in db.execute("select data from reports where kind='market_review' and ref='daily' order by date"):
 d=json.loads(raw)
 legacy=not d.get("client_card")
 if legacy:
  v,r,w=close_read(d,research(d))
  d["client_card"]=dict(stage_verdict=v,key_variables=r,watch_signals=w)
 d=present(d)
 rows.append(dict(legacy=legacy,data={k:d.get(k) for k in ('date','indices','breadth','industry_top','industry_bottom','sentiment','total_turnover_yi','turnover_diff_yi','turnover_diff_pct','news_catalysts','previous_views','prior_verification','client_card','research','sector_vane','zt_sector_top','smash_sector_top','verified_signals')}))
json.dump(rows,sys.stdout)
