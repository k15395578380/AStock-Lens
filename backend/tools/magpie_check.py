"""Opt-in benchmark. Send only dated historical breadth and turnover aggregates."""
import sys,sqlite3,json,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.services import magpie_provider as mp
from app.db import init_db
from app.services.llm import extract_json_safely
if __name__=='__main__':
    init_db()
    db=sqlite3.connect((Path(__file__).resolve().parents[2]/'data/app.db').as_uri()+'?mode=ro',uri=True)
    source=json.loads(db.execute("select data from reports where kind='market_review' and date='2026-12-15' and ref='daily'").fetchone()[0])
    facts={k:source['breadth'][k] for k in ['up','down','limit_up','limit_down','prev_zt_red_rate_pct']}
    facts['成交变化亿元']=round(source['turnover_diff_yi'])
    print(facts)
    for model in sys.argv[1:]:
        start=time.monotonic()
        try:
            prompt='仅依据下列历史统计，输出JSON对象，字段down为下跌家数，title前半事实后半判断，view用80字解释昨日涨停股今日收红率与赚钱难度，watch给一条验证条件。不编造。'+json.dumps(facts,ensure_ascii=False)
            raw=mp.generate(model,[dict(role='user',content=prompt)],75,'magpie_check')
            obj=extract_json_safely(raw)
            print(model,round(time.monotonic()-start,1),obj.get("down")==facts["down"],str(obj)[:240])
        except Exception as e:
            print(model,type(e).__name__,str(e)[:90])
