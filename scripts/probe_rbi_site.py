"""One-off: reads the IMF's IRFCL series for India, to find the forward book's maturity buckets."""
import csv, io, json, sys, urllib.request
from pathlib import Path

out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
BASE = "https://api.imf.org/external/sdmx/3.0"
def get(url, accept):
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "india-open-data"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read().decode("utf-8")
try:
    text = get(f"{BASE}/data/dataflow/IMF.STA/IRFCL/+/IND.IRFCLDT2_IRFCL1_SUTM_SHP_USD+IRFCLDT2_IRFCL1_SUTM_IN_LP_USD+IRFCLDT2_IRFCL1_SM1MUT3M_SHP_USD+IRFCLDT2_IRFCL1_SM1MUT3M_LP_USD+IRFCLDT2_IRFCL1_SM3MUTY_SHP_USD+IRFCLDT2_IRFCL1_SM3MUTY_IN_LP_USD.*.M", "application/vnd.sdmx.data+csv;version=2.0.0")
    rows = list(csv.DictReader(io.StringIO(text)))
    (out / "imf_cols.txt").write_text(",".join(rows[0].keys()) if rows else "none")
    keep = rows
    inds = sorted({r["INDICATOR"] for r in rows})
    (out / "imf_indicators.txt").write_text("\n".join(inds))
    with open(out / "imf_buckets.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(keep)
except Exception as e:
    (out / "imf_error.txt").write_text(repr(e))
try:
    cl = get(f"{BASE}/structure/codelist/IMF.STA/CL_IRFCL_INDICATOR/+", "application/vnd.sdmx.structure+json;version=2.0.0")
    codes = json.loads(cl)["data"]["codelists"][0]["codes"]
    lines = [f'{c["id"]}\t{c.get("name","")}' for c in codes if "IRFCL1T" in c["id"] or "U96" in c["id"]]
    (out / "imf_codes.txt").write_text("\n".join(lines))
except Exception as e:
    (out / "imf_codes_error.txt").write_text(repr(e))
