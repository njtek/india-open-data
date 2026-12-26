"""One-off probe of free sources for USD/INR signals. Prints what each source has. Temporary."""

import json
import re
import urllib.parse
import urllib.request

UA = {"User-Agent": "india-open-data/0.1 (open mirror of public data; +https://github.com/njtek/india-open-data)"}


def get(url: str, timeout: float = 40) -> tuple[int, str]:
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
            return r.status, r.read().decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001
        return getattr(exc, "code", 0) or 0, f"{type(exc).__name__}: {exc}"


def fred():
    ids = """RBINBIS NBINBIS DTWEXBGS DTWEXEMEGS DTWEXM DEXKOUS DEXTAUS DEXTHUS DEXMAUS DEXCHUS TRESEGINM052N
    VALIMPINM052N VALEXPINM052N XTIMVA01INM667S XTEXVA01INM667S CCRETT01INM661N INDCPIALLMINMEI""".split()
    for i in ids:
        code, text = get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={i}")
        lines = [ln for ln in text.splitlines() if ln and not ln.endswith(",.") and not ln.endswith(",")]
        print(f"FRED {i}: {code} rows={len(lines) - 1} first={lines[1] if len(lines) > 1 else ''} last={lines[-1]}")


def dbnomics():
    dims = urllib.parse.quote(json.dumps({"REF_AREA": ["IN"], "FREQ": ["M"]}))
    offset, names = 0, []
    while True:
        url = f"https://api.db.nomics.world/v22/series/IMF/IRFCL?dimensions={dims}&limit=1000&offset={offset}&observations=0"
        code, text = get(url, 60)
        if code != 200:
            print("DBnomics", code, text[:300])
            return
        d = json.loads(text)["series"]
        names += [(s["series_code"], s.get("series_name", "")) for s in d["docs"]]
        offset += 1000
        if offset >= d["num_found"]:
            break
    print("DBnomics IRFCL IN monthly series:", len(names))
    for c, n in names:
        if re.search(r"orward|utures|hort|ross|eserve assets|swap", n, re.I) and "USD" in c:
            print("  ", c, "|", n[:160])
    # one sample with observations
    for c, n in names:
        if re.search(r"orward", n, re.I):
            code, text = get(f"https://api.db.nomics.world/v22/series/IMF/IRFCL/{c}?observations=1", 60)
            if code == 200:
                s = json.loads(text)["series"]["docs"][0]
                p, v = s["period"], s["value"]
                print("  sample", c, p[0], p[-1], v[-3:])
            break


def imf():
    for url in (
        "https://api.imf.org/external/sdmx/3.0/structure/dataflow/IMF.STA/IRFCL/+?detail=allstubs",
        "https://api.imf.org/external/sdmx/2.1/dataflow/IMF.STA/IRFCL",
        "https://api.imf.org/external/sdmx/3.0/data/dataflow/IMF.STA/IRFCL/+/IND.*.*.M?lastNObservations=2",
    ):
        code, text = get(url, 60)
        print("IMF", code, url, text[:600].replace("\n", " "))


def rbi_sdds():
    for i in range(255, 286):
        code, text = get(f"https://www.rbi.org.in/Scripts/SDDS_ViewDetails.aspx?ID=7&SDDSID={i}", 40)
        years = sorted(set(re.findall(r"20\d\d-\d\d", text)))[:4]
        pages = re.findall(r"IMF\d{6,8}\.html", text)
        print(f"RBI SDDS {i}: {code} years={years} templates={len(pages)} {pages[:2]}")


def nsdl():
    for host in ("https://www.fpi.nsdl.co.in/web/Reports/", "https://www.fpi.nsdl.co.in/Reports/"):
        for page in ("Yearwise.aspx?RptType=5", "Yearwise.aspx?RptType=6", "Monthly.aspx", "Latest.aspx"):
            code, text = get(host + page, 40)
            rows = re.findall(r"<tr[^>]*>(.*?)</tr>", text, re.S)
            cells = [re.sub(r"<[^>]+>|\s+", " ", r).strip()[:160] for r in rows]
            print(f"NSDL {host}{page}: {code} rows={len(rows)}")
            for c in cells[:6] + cells[-3:]:
                print("    ", c)
            print("    selects:", re.findall(r'<select[^>]*name="([^"]+)"', text)[:5], "opts", re.findall(r"<option[^>]*>([^<]+)</option>", text)[:8])


def amfi():
    code, text = get("https://portal.amfiindia.com/spages/amonthly.htm", 30)
    print("AMFI", code, len(text))


if __name__ == "__main__":
    for fn in (fred, dbnomics, imf, nsdl, rbi_sdds, amfi):
        print(f"===== {fn.__name__}")
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            print("failed", type(exc).__name__, exc)
