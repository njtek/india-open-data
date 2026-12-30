"""Farm and fuel supply signals for PricePulseIndia's CPI forecast into the `agri/` dataset.

python -m indiaopendata.agri.pull --data mirror/agri

Three parts, each kept even when another fails:
- Soil moisture: ERA5 reanalysis from Open-Meteo's archive (no key), monthly means of the 0-7 cm and
  7-28 cm layers at one point in each main rabi state, from 2000. Later runs re-read the last 3 months
  (ERA5 lags about five days and is revised).
- Crude oil: Brent (US$/bbl, IMF monthly average) and the rupee (Rs per US$, Federal Reserve H.10)
  from FRED's keyless CSV, and their product, Brent in rupees. India's crude basket tracks Brent within a
  few dollars. Re-read whole each run (small, and revised).
- Reservoirs: the Central Water Commission's weekly storage bulletin (PDF), all-India and the five
  regions. Bulletin addresses end in a running number, so each run tries the days after the last one kept
  and the next few numbers.

Files: `soil_moisture.csv`, `crude.csv`, `reservoirs.csv`, `status.json`.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from indiaopendata.status import write_status

USER_AGENT = "india-open-data/0.1 (open mirror of public data; +https://github.com/njtek/india-open-data)"
SOIL_URL = (
    "https://archive-api.open-meteo.com/v1/archive?latitude={lat}&longitude={lon}&start_date={start}"
    "&end_date={end}&daily=soil_moisture_0_to_7cm_mean,soil_moisture_7_to_28cm_mean&timezone=Asia%2FKolkata"
)
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=POILBREUSDM,EXINUS&cosd=2000-01-01"
CWC_URL = "https://rsms.cwc.gov.in/admin/storage/bulletins/bulletin-{d:%d-%m-%Y}-{n}.pdf"

SOIL_FIRST_YEAR = 2000
SOIL_OVERLAP_MONTHS = 3
# One point per main rabi state (wheat, gram, mustard, rabi onion and potato areas).
RABI_POINTS: dict[str, tuple[float, float]] = {
    "punjab": (30.90, 75.85),
    "haryana": (29.15, 76.10),
    "uttar_pradesh_west": (27.20, 78.00),
    "uttar_pradesh_east": (26.80, 82.10),
    "madhya_pradesh": (23.25, 77.40),
    "rajasthan": (26.90, 75.80),
    "gujarat": (22.30, 70.80),
    "maharashtra": (20.00, 74.00),
    "bihar": (25.60, 85.10),
    "west_bengal": (23.20, 88.00),
}
SOIL_FIELDS = ["month", "state", "sm_0_7cm", "sm_7_28cm"]

# Last bulletin known when this was written; later runs start from the newest one kept.
CWC_SEED = (date(2026, 4, 16), 91)
CWC_NUMBERS_AHEAD = 10  # running numbers tried per day
CWC_MAX_DAYS = 400  # stop walking forward after this many days with nothing found
CWC_BUDGET_S = 900.0  # stop the bulletin walk after this long; the next run carries on from the last one
CWC_REGIONS = ["northern", "eastern", "western", "central", "southern"]
RES_FIELDS = ["date", "number", "region", "reservoirs", "capacity_bcm", "storage_bcm", "last_year_bcm", "normal_bcm"]

Fetch = Callable[[str], bytes]
PdfText = Callable[[bytes], str]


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


def pdf_text(blob: bytes) -> str:
    import pdfplumber  # only the reservoir part needs it

    with pdfplumber.open(io.BytesIO(blob)) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages[:4])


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
    rows = {(r["month"], r["state"]): r for r in _read_csv(path)}
    end = today - timedelta(days=6)  # ERA5 lag
    first = date(SOIL_FIRST_YEAR, 1, 1) if not rows else _month_start(end, SOIL_OVERLAP_MONTHS)
    done, failed = 0, []
    for state, (lat, lon) in RABI_POINTS.items():
        try:
            # Daily means, the whole range in one request: hourly arrays by year hit Open-Meteo's
            # rate limit on a first full read (ten states from 2000).
            url = SOIL_URL.format(lat=lat, lon=lon, start=first.isoformat(), end=end.isoformat())
            for month, (a, b) in monthly_soil(json.loads(fetch(url))).items():
                rows[(month, state)] = {
                    "month": month,
                    "state": state,
                    "sm_0_7cm": f"{a:.4f}",
                    "sm_7_28cm": f"{b:.4f}",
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
        rows = parse_fred(fetch(FRED_URL).decode("utf-8"))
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


_NUM = r"(-?\d+(?:\.\d+)?)"
_ROW = re.compile(rf"(\d+)\s+{_NUM}\s+{_NUM}\s+{_NUM}\s+{_NUM}")


@dataclass
class Bulletin:
    day: date
    number: int
    rows: list[dict[str, str]]


def parse_bulletin(text: str, day: date, number: int) -> Bulletin | None:
    """All-India (`COUNTRY AS WHOLE`) and region (`Sub Total`, in bulletin order) rows of Table-01."""

    def row(region: str, m: re.Match) -> dict[str, str]:
        return {
            "date": day.isoformat(),
            "number": str(number),
            "region": region,
            "reservoirs": m.group(1),
            "capacity_bcm": m.group(2),
            "storage_bcm": m.group(3),
            "last_year_bcm": m.group(4),
            "normal_bcm": m.group(5),
        }

    rows = []
    subs = [line for line in text.splitlines() if line.strip().lower().startswith("sub total")]
    for region, line in zip(CWC_REGIONS, subs[: len(CWC_REGIONS)], strict=False):
        m = _ROW.search(line)
        if m:
            rows.append(row(region, m))
    whole = next((line for line in text.splitlines() if "COUNTRY AS WHOLE" in line.upper()), None)
    m = _ROW.search(whole) if whole else None
    if not m:
        return None
    rows.append(row("all_india", m))
    return Bulletin(day, number, rows)


def pull_reservoirs(data: Path, fetch: Fetch, read_pdf: PdfText, today: date) -> dict:
    path = data / "reservoirs.csv"
    rows = _read_csv(path)
    if rows:
        last_day, last_n = date.fromisoformat(rows[-1]["date"]), int(rows[-1]["number"])
    else:
        last_day, last_n = CWC_SEED[0] - timedelta(days=1), CWC_SEED[1]
    found, day, misses = 0, last_day + timedelta(days=1), 0
    try:
        started = time.monotonic()
        while day <= today and misses < CWC_MAX_DAYS:
            if time.monotonic() - started > CWC_BUDGET_S:
                break  # slow site: keep what was found, carry on next run
            if day.weekday() not in (2, 3, 4):  # bulletins come out Wednesday to Friday
                day += timedelta(days=1)
                continue
            got = None
            for n in range(last_n, last_n + CWC_NUMBERS_AHEAD + 1):
                try:
                    blob = fetch(CWC_URL.format(d=day, n=n))
                except NotFound:
                    continue
                got = parse_bulletin(read_pdf(blob), day, n)
                if got:
                    break
            if got:
                rows.extend(got.rows)
                last_n, found, misses = got.number, found + 1, 0
                day += timedelta(days=5)  # one a week
            else:
                misses += 1
                day += timedelta(days=1)
        ok, note = True, ""
    except Exception as exc:  # site down or refusing: keep what is held
        ok, note = False, str(exc) or type(exc).__name__
    if found:
        _write_csv(path, RES_FIELDS, rows)
    return {"ok": ok, "bulletins_added": found, "latest_date": rows[-1]["date"] if rows else None, "note": note}


def run(data: Path, fetch: Fetch, read_pdf: PdfText, today: date) -> dict:
    parts = {}
    for name, pull in (  # fastest first, so a slow source cannot hold up the others
        ("crude", lambda: pull_crude(data, fetch)),
        ("soil_moisture", lambda: pull_soil(data, fetch, today)),
        ("reservoirs", lambda: pull_reservoirs(data, fetch, read_pdf, today)),
    ):
        parts[name] = pull()
        print(f"{name}: {parts[name]}", flush=True)
    return write_status(
        data,
        all(p["ok"] for p in parts.values()),
        sources={
            "soil_moisture": "Open-Meteo archive (ERA5 reanalysis), CC BY 4.0",
            "crude": "FRED: POILBREUSDM (IMF Brent) and EXINUS (Federal Reserve H.10)",
            "reservoirs": "Central Water Commission weekly reservoir storage bulletin",
        },
        **parts,
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("mirror/agri"))
    args = parser.parse_args(argv)
    status = run(args.data, http_get, pdf_text, datetime.now(UTC).date())
    print(json.dumps(status, indent=1))
    if not status["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
