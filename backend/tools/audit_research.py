"""Read-only asset inventory. No credentials, payloads or personal identifiers."""
import ast
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "backend/app"


def inventory():
    calls = {}
    for path in APP.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and path.name == "akshare_source.py":
                calls.setdefault(node.name, {"providers": sorted({n.attr for n in ast.walk(node)
                    if isinstance(n, ast.Attribute) and getattr(n.value, "id", "") == "ak"}), "users": []})
    for path in APP.rglob("*.py"):
        for n in ast.walk(ast.parse(path.read_text())):
            if isinstance(n, ast.Attribute) and getattr(n.value, "id", "") == "source" and n.attr in calls:
                calls[n.attr]["users"].append(f"{path.stem}:{n.lineno}")
    return calls


def tables(db):
    con = sqlite3.connect(f"file:{ROOT}/data/{db}?mode=ro", uri=True)
    result = {}
    for name, in con.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        if not name.isidentifier():
            continue
        cols = [r[1] for r in con.execute(f'PRAGMA table_info("{name}")')]
        result[name] = {"fields": cols, "rows": con.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0],
                        "range": {k: con.execute(f'SELECT min({k}),max({k}) FROM "{name}"').fetchone()
                                  for k in ("period", "date", "pub_time", "ts", "updated_at", "report_period") if k in cols}}
    if db == "market.db":
        result["fundamental_ledger"]["versions"] = dict(con.execute("SELECT dataset,count(*) FROM fundamental_ledger GROUP BY dataset"))
    if db == "app.db":
        result["ai_usage"]["observations"] = con.execute("SELECT scene,count(*),sum(ok) FROM ai_usage GROUP BY scene").fetchall()
        result["ai_usage"]["periodic_estimates"] = con.execute("""
            SELECT date(ts),scene,model,ok,count(*),sum(attempts),sum(prompt_tokens),
                   sum(completion_tokens),sum(cost_cny),avg(elapsed_ms)
            FROM ai_usage WHERE scene IN ('periodic_weekly_report','periodic_monthly_report',
                                          'periodic_annual_report')
            GROUP BY date(ts),scene,model,ok ORDER BY date(ts) DESC
        """).fetchall()
    con.close()
    return result


if __name__ == "__main__":
    print(json.dumps({"interfaces": inventory(), "external_http_counts_and_bytes": None,
                      **{db: tables(db) for db in ("market.db", "app.db", "cache/cache.db")}},
                     ensure_ascii=False, indent=2))
