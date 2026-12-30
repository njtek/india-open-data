"""One-off: WPI Food Articles (and All, Primary) monthly from MoSPI's old bases, IMD monsoon, ONI."""
import json, os, sys, time, urllib.parse, urllib.request, urllib.error
UA = "india-open-data/0.1 (open mirror of public data; +https://github.com/njtek/india-open-data)"
def get(url, tries=6):
    for a in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=90) as r:
                b = r.read(); time.sleep(0.8); return b
        except urllib.error.HTTPError as e:
            time.sleep(61 if e.code == 429 else 5 * (a + 1))
        except Exception:
            time.sleep(5 * (a + 1))
    raise RuntimeError(url)
MONTHS = {m: i for i, m in enumerate(["january","february","march","april","may","june","july","august","september","october","november","december"], 1)}
plan = [("1993-94", y) for y in range(1994, 2006)] + [("2004-05", y) for y in range(2005, 2016)] + [("2011-12", y) for y in range(2012, 2016)]
out = open("/tmp/wpi_groups.csv", "w"); out.write("base,month,major,group,index\n")
for base, y in plan:
    page, n = 1, 0
    while True:
        q = urllib.parse.urlencode({"base_year": base, "year": y, "Format": "JSON", "limit": 200, "page": page})
        d = json.loads(get(f"https://api.mospi.gov.in/api/wpi/getWpiRecords?{q}"))
        rows = d.get("data") or []
        for r in rows:
            if r.get("item") or r.get("sub_group") or r.get("subgroup") or r.get("sub_sub_group") or r.get("sub_subgroup"):
                continue
            major = (r.get("major_group") or r.get("majorgroup") or "").strip(); grp = (r.get("group") or "").strip()
            m = MONTHS.get(str(r.get("month", "")).strip().lower())
            if not m: continue
            out.write(f'{base},{r["year"]}-{m:02d},"{major}","{grp}",{r.get("index_value")}\n'); n += 1
        tp = (d.get("meta_data") or {}).get("totalPages") or 1
        if not rows or page >= tp: break
        page += 1
    print(base, y, "pages", page, "rows", n, flush=True)
out.close()
key = os.environ.get("KEY", "")
d = json.loads(get(f"https://api.data.gov.in/resource/af34a228-2b53-4044-89c9-5f73412d7823?api-key={key}&format=json&limit=200"))
with open("/tmp/monsoon.csv", "w") as f:
    f.write("year,jun_sep_mm\n")
    for r in d["records"]: f.write(f'{r["year"]},{r["jun_sep"]}\n')
open("/tmp/oni.txt", "wb").write(get("https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt"))
