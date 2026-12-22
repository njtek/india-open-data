"""One-off: fetch NSE daily files for a private study. Usage: nse_pull.py OUT PRICES_FROM START END

Writes OUT/bhav, OUT/mto (from PRICES_FROM on) and OUT/ind. The workflow encrypts the result; nothing is published."""

import datetime as dt
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BASE = "https://nsearchives.nseindia.com/"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}


def get(url: str, path: Path, magic: bytes) -> str:
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(BASE + url, headers=UA), timeout=30) as r:
                body = r.read()
            if body.startswith(magic):
                path.write_bytes(body)
                return "ok"
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return "none"
        except OSError:
            pass
        time.sleep(3 * (attempt + 1))
    return "failed"


def day(out: Path, d: dt.date, prices_from: dt.date) -> list[str]:
    ymd, dmy = f"{d:%Y%m%d}", f"{d:%d%m%Y}"
    res = [get(f"content/indices/ind_close_all_{dmy}.csv", out / "ind" / f"{ymd}.csv", b"Index Name")]
    if d >= prices_from:
        res.append(get(f"archives/equities/mto/MTO_{dmy}.DAT", out / "mto" / f"{ymd}.dat", b"Security"))
        mon = d.strftime("%b").upper()
        old = (f"content/historical/EQUITIES/{d.year}/{mon}/cm{d:%d}{mon}{d.year}bhav.csv.zip", 0)
        new = (f"content/cm/BhavCopy_NSE_CM_0_0_0_{ymd}_F_0000.csv.zip", 1)
        got = "none"
        for url, kind in (new, old) if d >= dt.date(2024, 7, 1) else (old, new):
            got = get(url, out / "bhav" / f"{ymd}_{kind}.zip", b"PK")
            if got != "none":
                break
        res.append(got)
    return res


def main() -> None:
    out = Path(sys.argv[1])
    prices_from, start, end = (dt.date.fromisoformat(a) for a in sys.argv[2:5])
    for k in ("bhav", "mto", "ind"):
        (out / k).mkdir(parents=True, exist_ok=True)
    days = [start + dt.timedelta(i) for i in range((end - start).days + 1)]
    days = [d for d in days if d.weekday() < 5]
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(lambda d: day(out, d, prices_from), days))
    flat = [x for r in res for x in r]
    failed = [str(d) for d, r in zip(days, res, strict=True) if "failed" in r]
    print({k: flat.count(k) for k in ("ok", "none", "failed")}, "failed days:", failed)


if __name__ == "__main__":
    main()
