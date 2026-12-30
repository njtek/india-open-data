"""One-off probe: Agmarknet's monthly arrivals report (sibling of the price report our pull reads)."""
import json, urllib.request, urllib.parse, urllib.error
UA = {"User-Agent": "india-open-data/0.1 (open mirror of public data; +https://github.com/njtek/india-open-data)"}
B = "https://api.agmarknet.gov.in/v1/"
def get(path, params):
    u = B + path + "?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=60) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return {"http": e.code, "body": e.read()[:300].decode("utf-8", "replace")}
for mode, state in (("Statewise", 0), ("Marketwise", 0), ("Marketwise", 20)):
    for y, m in ((2025, 11), (2019, 11)):
        r = get("price-trend/wholesale-arrivals-monthly", {"report_mode": mode, "commodity": 23, "year": y, "month": m,
                "state": state, "district": 0, "export": "false"})
        rows = r.get("rows") or []
        print(mode, state, y, m, {k: v for k, v in r.items() if k not in ("rows",)} if not rows else r.get("title"))
        print("  rows", len(rows), json.dumps(rows[:2])[:500], "avg", json.dumps(r.get("average"))[:300])
