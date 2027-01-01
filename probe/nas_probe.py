"""Find where MoSPI serves the 2022-23 base National Accounts (new + back series). Saves what it finds to OUT."""
import json, re, sys, time, urllib.parse, urllib.request, urllib.error
from pathlib import Path

OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
UA = "india-open-data/0.1 (open mirror of public data; +https://github.com/njtek/india-open-data)"
log = []

def get(url, accept="*/*", tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, r.read(), r.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            return e.code, e.read()[:2000], ""
        except Exception as e:
            err = repr(e); time.sleep(3 * (i + 1))
    return -1, err.encode(), ""

def note(url, st, n, ct=""):
    log.append({"url": url, "status": st, "bytes": n, "type": ct}); print(st, n, url, flush=True)

found_api, found_up = set(), set()
for site in ("https://esankhyiki.mospi.gov.in/", "https://www.mospi.gov.in/"):
    st, body, ct = get(site); note(site, st, len(body), ct)
    html = body.decode("utf8", "replace")
    (OUT / (urllib.parse.urlparse(site).netloc + ".html")).write_text(html)
    for src in set(re.findall(r'src="([^"]+\.js[^"]*)"', html)):
        u = urllib.parse.urljoin(site, src)
        st, js, ct = get(u); note(u, st, len(js), ct)
        t = js.decode("utf8", "replace")
        found_api |= set(re.findall(r'["\'`](/?api/[A-Za-z0-9_/\-]+)', t))
        found_api |= set(re.findall(r'https?://[a-z0-9.\-]*mospi\.gov\.in[A-Za-z0-9_/\-.]*', t))
        found_up |= set(re.findall(r'uploads/[A-Za-z0-9_/\-.%()]+', t))
(OUT / "endpoints.json").write_text(json.dumps(sorted(found_api), indent=1))
(OUT / "uploads_in_js.json").write_text(json.dumps(sorted(found_up), indent=1))

# eSankhyiki NAS API: try endpoint names found in the bundle plus a few likely ones.
nas = sorted({e if e.startswith("/") else "/" + e for e in found_api if "nas" in e.lower() or "gdp" in e.lower()})
nas += ["/api/nas/getNASIndicators", "/api/nas/getIndicatorList", "/api/nas/getNASData", "/api/nas/getFilters",
        "/api/nas/getBaseYear", "/api/nas/getSeries", "/api/nas/getFrequency"]
probe = {}
for ep in dict.fromkeys(nas):
    if ep.startswith("http"):
        continue
    u = "https://api.mospi.gov.in" + ep + "?Format=JSON&limit=50"
    st, b, ct = get(u, "application/json"); note(u, st, len(b), ct)
    probe[ep] = {"status": st, "head": b[:4000].decode("utf8", "replace")}
    time.sleep(1)
(OUT / "nas_probe.json").write_text(json.dumps(probe, indent=1))

# MoSPI main-site API: latest releases list (find the back-series data files).
for ep in sorted(e for e in found_api if "mospi.gov.in" in e and ("release" in e.lower() or "api" in e.lower()))[:40]:
    st, b, ct = get(ep, "application/json"); note(ep, st, len(b), ct)
    (OUT / ("site_" + re.sub(r"[^A-Za-z0-9]+", "_", ep)[-80:] + ".txt")).write_bytes(b[:200000])
    time.sleep(1)
(OUT / "log.json").write_text(json.dumps(log, indent=1))
