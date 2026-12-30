"""One-off probe: which fields Agmarknet's monthly report (the endpoint our pull already reads) returns."""
import json, urllib.request, urllib.parse
UA = {"User-Agent": "india-open-data/0.1 (open mirror of public data; +https://github.com/njtek/india-open-data)"}
B = "https://api.agmarknet.gov.in/v1/"
def get(path, params=None):
    u = B + path + ("?" + urllib.parse.urlencode(params) if params else "")
    with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))
f = get("daily-price-arrival/filters").get("data", {})
print("filter keys", list(f))
for k, v in f.items():
    if isinstance(v, list): print(k, len(v), json.dumps(v[:2])[:300])
onion = next(c["cmdt_id"] for c in f["cmdt_data"] if str(c["cmdt_name"]).strip().lower() == "onion")
r = get("price-trend/wholesale-prices-monthly", {"report_mode": "Statewise", "commodity": onion, "year": 2025,
        "month": 11, "state": 0, "district": 0, "export": "false"})
print("report keys", list(r))
rows = r.get("rows") or []
print("row keys", list(rows[0]) if rows else None)
print(json.dumps(rows[:1])[:800])
print({k: (v if not isinstance(v, list) else len(v)) for k, v in r.items() if k != "rows"})
