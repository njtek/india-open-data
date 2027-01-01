"""Farm and fuel supply signals for PricePulseIndia's CPI forecast into the `agri/` dataset.

python -m indiaopendata.agri.pull --data mirror/agri

Two parts, each kept even when the other fails:
- Soil moisture: ERA5-Land reanalysis from Open-Meteo's archive (no key; one model for all years),
  monthly means of the 0-7 cm and 7-28 cm layers at points in the main growing areas of the CPI crops,
  from 2000 (a new point reads its whole history). Later runs re-read the last 3 months (ERA5 lags
  about five days and is revised).
- Crude oil: Brent (US$/bbl, IMF monthly average) and the rupee (Rs per US$, Federal Reserve H.10)
  from FRED's keyless CSV, and their product, Brent in rupees. India's crude basket tracks Brent within a
  few dollars. Re-read whole each run (small, and revised).

- History for sizing weather shocks on food prices: IMD's all-India June-September rainfall 1901-2019
  (mm, from data.gov.in; needs `DATA_GOV_API_KEY`, read once, the key is never written or printed) and
  NOAA CPC's Oceanic Nino Index from 1950 (public domain, re-read each run).

Reservoir storage is not kept here: CWC does not allow its bulletin figures to be republished, and its site
refuses GitHub's runners. PricePulseIndia reads it privately.

Files: `soil_moisture.csv`, `crude.csv`, `monsoon_jjas.csv`, `oni.csv`, `status.json`, and `raw/`: every distinct
answer read (`soil/<point>`, `crude`, `monsoon`, `oni`), one gzipped file per version (see `indiaopendata/raw.py`).
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from indiaopendata.raw import keep
from indiaopendata.status import write_status

USER_AGENT = "india-open-data/0.1 (open mirror of public data; +https://github.com/njtek/india-open-data)"
SOIL_URL = (
    "https://archive-api.open-meteo.com/v1/archive?latitude={lat}&longitude={lon}&start_date={start}"
    "&end_date={end}&daily=soil_moisture_0_to_7cm_mean,soil_moisture_7_to_28cm_mean&timezone=Asia%2FKolkata"
    "&models={model}"
)
# One model for the whole history. Open-Meteo advises a single model (ERA5 or ERA5-Land) for data over
# decades; its default can mix in ECMWF IFS (available from 2017), and recent dry-season months read far
# above their 2000-on normal in the mixed series.
SOIL_MODEL = "era5_land"
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=POILBREUSDM,EXINUS&cosd=2000-01-01"

MONSOON_URL = (
    "https://api.data.gov.in/resource/af34a228-2b53-4044-89c9-5f73412d7823?api-key={key}&format=json&limit=500"
)
ONI_URL = "https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt"

SOIL_FIRST_YEAR = 2000
SOIL_OVERLAP_MONTHS = 3
# Points in the main growing areas of the CPI crops (wheat, gram, tur, mustard, onion, potato,
# tomato), named by state and area; PricePulseIndia weights them by each crop's state output share.
RABI_POINTS: dict[str, tuple[float, float]] = {
    "punjab": (30.90, 75.85),
    "haryana": (29.15, 76.10),
    "uttar_pradesh_west": (27.20, 78.00),
    "uttar_pradesh_east": (26.80, 82.10),
    "madhya_pradesh": (23.25, 77.40),
    "madhya_pradesh_malwa": (23.00, 75.80),
    "rajasthan": (26.90, 75.80),
    "rajasthan_kota": (25.20, 75.85),
    "gujarat": (22.30, 70.80),
    "gujarat_north": (23.60, 72.40),
    "maharashtra": (20.00, 74.00),
    "maharashtra_marathwada": (19.20, 76.30),
    "maharashtra_vidarbha": (20.70, 77.50),
    "maharashtra_west": (17.70, 74.80),
    "karnataka_north": (16.50, 76.30),
    "karnataka_south": (13.20, 77.80),
    "telangana": (17.60, 79.00),
    "andhra_pradesh": (14.70, 77.60),
    "tamil_nadu": (11.00, 78.20),
    "bihar": (25.60, 85.10),
    "west_bengal": (23.20, 88.00),
    "odisha": (20.30, 84.50),
}
SOIL_FIELDS = ["month", "state", "sm_0_7cm", "sm_7_28cm", "model"]

Fetch = Callable[[str], bytes]


class NotFound(Exception):
    pass


def http_get(url: str, timeout_s: float = 90.0, tries: int = 4) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    last = ""
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(request, timeout=timeout_s) as response:  # noqa: S310 - fixed hosts
                return response.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise NotFound(url) from exc
            last = f"HTTP {exc.code}"
        except (urllib.error.URLError, TimeoutError) as exc:
            last = type(exc).__name__
        time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"{url.split('/')[2]} failed after {tries} tries ({last})")


def _read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _write_csv(path: Path, fields: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _month_start(d: date, back: int = 0) -> date:
    t = d.year * 12 + d.month - 1 - back
    return date(t // 12, t % 12 + 1, 1)


def monthly_soil(payload: dict) -> dict[str, tuple[float, float]]:
    """Month -> mean volumetric soil moisture (m3/m3) of the two layers, from Open-Meteo's daily means
    (or hourly arrays)."""
    if payload.get("daily"):
        block, suffix = payload["daily"], "_mean"
    else:
        block, suffix = payload.get("hourly") or {}, ""
    sums: dict[str, list[float]] = {}
    for t, a, b in zip(
        block.get("time", []),
        block.get(f"soil_moisture_0_to_7cm{suffix}", []),
        block.get(f"soil_moisture_7_to_28cm{suffix}", []),
        strict=False,
    ):
        if a is None or b is None:
            continue
        acc = sums.setdefault(t[:7], [0.0, 0.0, 0.0])
        acc[0] += a
        acc[1] += b
        acc[2] += 1
    return {m: (acc[0] / acc[2], acc[1] / acc[2]) for m, acc in sums.items() if acc[2]}


def pull_soil(data: Path, fetch: Fetch, today: date) -> dict:
    path = data / "soil_moisture.csv"
    # Rows from another model are dropped, so their points read their whole history again.
    rows = {(r["month"], r["state"]): r for r in _read_csv(path) if r.get("model") == SOIL_MODEL}
    end = today - timedelta(days=6)  # ERA5 lag
    held = {s for _, s in rows}
    done, failed = 0, []
    for state, (lat, lon) in RABI_POINTS.items():
        # A point new to the file reads its whole history; the others the last few months again.
        first = date(SOIL_FIRST_YEAR, 1, 1) if state not in held else _month_start(end, SOIL_OVERLAP_MONTHS)
        try:
            # Daily means, the whole range in one request: hourly arrays by year hit Open-Meteo's
            # rate limit on a first full read (ten states from 2000).
            url = SOIL_URL.format(lat=lat, lon=lon, start=first.isoformat(), end=end.isoformat(), model=SOIL_MODEL)
            body = fetch(url)
            keep(data / "raw", f"soil/{state}", body)  # the daily means behind the monthly ones
            for month, (a, b) in monthly_soil(json.loads(body)).items():
                rows[(month, state)] = {
                    "month": month,
                    "state": state,
                    "sm_0_7cm": f"{a:.4f}",
                    "sm_7_28cm": f"{b:.4f}",
                    "model": SOIL_MODEL,
                }
            done += 1
        except Exception as exc:  # one state failing keeps the others
            failed.append(f"{state}: {exc or type(exc).__name__}")
    _write_csv(path, SOIL_FIELDS, [rows[k] for k in sorted(rows)])
    latest = max((m for m, _ in rows), default=None)
    return {"ok": not failed, "states": done, "latest_month": latest, "note": "; ".join(failed)}


def parse_fred(text: str) -> list[dict[str, str]]:
    out = []
    for row in csv.DictReader(io.StringIO(text)):
        day = row.get("observation_date") or row.get("DATE") or ""
        brent, inr = (row.get("POILBREUSDM") or "").strip(), (row.get("EXINUS") or "").strip()
        if not day or not brent or brent == "." or not inr or inr == ".":
            continue
        b, r = float(brent), float(inr)
        out.append({"month": day[:7], "brent_usd": f"{b:.2f}", "usd_inr": f"{r:.4f}", "brent_inr": f"{b * r:.0f}"})
    return out


def pull_crude(data: Path, fetch: Fetch) -> dict:
    path = data / "crude.csv"
    try:
        body = fetch(FRED_URL)
        keep(data / "raw", "crude", body, "csv")  # FRED revises; each version is kept
        rows = parse_fred(body.decode("utf-8"))
        if not rows:
            raise RuntimeError("no rows in FRED CSV")
        _write_csv(path, ["month", "brent_usd", "usd_inr", "brent_inr"], rows)
        return {"ok": True, "latest_month": rows[-1]["month"], "months": len(rows), "note": ""}
    except Exception as exc:
        held = _read_csv(path)
        return {
            "ok": False,
            "latest_month": held[-1]["month"] if held else None,
            "note": str(exc) or type(exc).__name__,
        }


def parse_monsoon(body: bytes) -> list[dict[str, str]]:
    rows = []
    for r in json.loads(body).get("records") or []:
        try:
            rows.append({k: str(r[k]) for k in ("year", "jun", "jul", "aug", "sep", "jun_sep")})
        except KeyError:
            continue
    return sorted(rows, key=lambda r: int(r["year"]))


def pull_monsoon(data: Path, fetch: Fetch) -> dict:
    """IMD all-India June-September rainfall 1901-2019 (mm). A fixed history: read once."""
    path = data / "monsoon_jjas.csv"
    held = _read_csv(path)
    if held:
        return {"ok": True, "years": len(held), "latest_year": held[-1]["year"], "note": "kept"}
    key = os.environ.get("DATA_GOV_API_KEY", "").strip()
    if not key:
        return {"ok": False, "note": "DATA_GOV_API_KEY is not set"}
    try:
        body = fetch(MONSOON_URL.format(key=key))
        keep(data / "raw", "monsoon", body)  # the answer only; the URL holds the key and is never kept
        rows = parse_monsoon(body)
    except Exception as exc:  # never echo the URL: it holds the key
        return {"ok": False, "note": f"data.gov.in failed ({type(exc).__name__})"}
    if not rows:
        return {"ok": False, "note": "no rows from data.gov.in"}
    _write_csv(path, ["year", "jun", "jul", "aug", "sep", "jun_sep"], rows)
    return {"ok": True, "years": len(rows), "latest_year": rows[-1]["year"], "note": ""}


def parse_oni(text: str) -> list[dict[str, str]]:
    rows = []
    for line in text.splitlines()[1:]:
        p = line.split()
        if len(p) == 4 and p[0].isalpha() and p[1].isdigit():
            rows.append({"season": p[0], "year": p[1], "total": p[2], "anom": p[3]})
    return rows


def pull_oni(data: Path, fetch: Fetch) -> dict:
    path = data / "oni.csv"
    try:
        body = fetch(ONI_URL)
        keep(data / "raw", "oni", body, "txt")
        rows = parse_oni(body.decode("utf-8"))
        if not rows:
            raise RuntimeError("no rows in ONI file")
        _write_csv(path, ["season", "year", "total", "anom"], rows)
        return {"ok": True, "latest": f"{rows[-1]['season']} {rows[-1]['year']}", "note": ""}
    except Exception as exc:
        held = _read_csv(path)
        return {
            "ok": False,
            "latest": f"{held[-1]['season']} {held[-1]['year']}" if held else None,
            "note": str(exc) or type(exc).__name__,
        }


def run(data: Path, fetch: Fetch, today: date) -> dict:
    parts = {}
    for name, pull in (  # fastest first, so a slow source cannot hold up the others
        ("crude", lambda: pull_crude(data, fetch)),
        ("oni", lambda: pull_oni(data, fetch)),
        ("monsoon_jjas", lambda: pull_monsoon(data, fetch)),
        ("soil_moisture", lambda: pull_soil(data, fetch, today)),
    ):
        parts[name] = pull()
        print(f"{name}: {parts[name]}", flush=True)
    return write_status(
        data,
        all(p["ok"] for p in parts.values()),
        sources={
            "soil_moisture": "Open-Meteo archive (ERA5-Land reanalysis), CC BY 4.0",
            "crude": "FRED: POILBREUSDM (IMF Brent) and EXINUS (Federal Reserve H.10)",
            "oni": "NOAA CPC Oceanic Nino Index (public domain)",
            "monsoon_jjas": "IMD via data.gov.in (GODL-India), all-India June-September rainfall 1901-2019",
        },
        **parts,
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("mirror/agri"))
    args = parser.parse_args(argv)
    status = run(args.data, http_get, datetime.now(UTC).date())
    print(json.dumps(status, indent=1))
    if not status["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
