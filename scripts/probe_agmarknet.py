"""One-off probe: list Agmarknet 2.0 API paths in the site's JS and try arrival endpoints."""
import json, re, urllib.request
UA = {"User-Agent": "india-open-data/0.1 (probe)"}
def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return r.read().decode("utf-8", "replace")
paths = set()
try:
    html = get("https://agmarknet.gov.in/")
    js = set(re.findall(r'src="([^"]+\.js)"', html))
    print("js files", len(js))
    for s in js:
        u = s if s.startswith("http") else "https://agmarknet.gov.in" + ("" if s.startswith("/") else "/") + s
        try:
            t = get(u)
        except Exception as e:
            print("js fail", u, e); continue
        for m in re.findall(r'["`/]((?:[a-z0-9-]+/){0,3}[a-z0-9-]*arriv[a-z0-9-/]*)', t):
            paths.add(m)
        for m in re.findall(r'"(price-trend/[a-z0-9-/]+|report[a-z0-9-/]*|dashboard[a-z0-9-/]*)"', t):
            paths.add(m)
except Exception as e:
    print("home fail", e)
print("paths:", sorted(paths)[:200])
for p in sorted(paths):
    if "arriv" not in p: continue
    u = "https://api.agmarknet.gov.in/v1/" + p.strip("/")
    try:
        b = get(u)
        print("OK", p, b[:300].replace("\n"," "))
    except Exception as e:
        print("ERR", p, str(e)[:80])
