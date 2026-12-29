"""Daily gold and silver prices in India, read from gold and silver ETF NAVs, into the `bullion/` dataset.

python -m indiaopendata.bullion.pull --data mirror/bullion

A gold ETF holds physical gold in India, so its NAV moves with the domestic gold price (import duty and
the rupee included); a silver ETF does the same for silver. PricePulseIndia uses these to nowcast the
gold and silver jewellery items of CPI for the month being forecast, the way mandi prices nowcast food.

- Daily NAVs: AMFI's NAVAll.txt (every scheme's latest NAV, no key), read each run.
- History: for an ETF seen for the first time, or after a gap of more than GAP_DAYS, its whole NAV history from
  mfapi.in (a free, keyless copy of AMFI's NAV history), so the monthly series reaches back to each ETF's start.

Files:
- `etf_daily.csv`: date, metal, scheme code, scheme name, NAV (Rs per unit), oldest first.
- `monthly.csv`: per month and metal, the number of ETFs and days, and `change_pct`, the median over ETFs
  priced in both months of the log-% change in the month's mean NAV on the previous month's. The running
  month is month to date (`days` says how many trading days it has).
- `status.json`: when the run finished, whether it worked, the latest date held and the ETF count.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import statistics
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

from indiaopendata.status import write_status

NAV_ALL_URL = "https://portal.amfiindia.com/spages/NAVAll.txt"
HISTORY_URL = "https://api.mfapi.in/mf/{code}"
USER_AGENT = "india-open-data/0.1 (open mirror of public data; +https://github.com/njtek/india-open-data)"
FIELDS = ["date", "metal", "scheme_code", "scheme_name", "nav"]
# Exchange-traded funds that hold the metal itself. Funds of funds, savings funds and anything that holds
# mining shares are left out: their NAVs carry fees, cash or equity moves on top of the metal price.
METALS = {"gold": re.compile(r"\bgold\b", re.I), "silver": re.compile(r"\bsilver\b", re.I)}
ETF = re.compile(r"\b(etf|bees)\b", re.I)
EXCLUDE = re.compile(r"fund of fund|\bfof\b|savings|mining|miners|equity|index fund|multi.?asset", re.I)
GAP_DAYS = 5  # calendar days without a NAV before an ETF's history is read again
MAX_HISTORY_PER_RUN = 40  # ETFs backfilled in one run; the rest follow on later runs

Getter = Callable[[str], bytes]


def http_get(url: str, timeout_s: float = 90.0, tries: int = 4) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    last = ""
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(request, timeout=timeout_s) as response:  # noqa: S310 - fixed hosts
                return response.read()
        except urllib.error.HTTPError as exc:
            last = f"HTTP {exc.code}"
            if exc.code == 404:
                break
        except (urllib.error.URLError, TimeoutError) as exc:
            last = type(exc).__name__
        time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"{url.split('/')[2]} failed ({last})")


def metal_of(name: str) -> str | None:
    """'gold' or 'silver' for a physical gold or silver ETF, else None."""
    if not ETF.search(name) or EXCLUDE.search(name):
        return None
    hits = [m for m, rx in METALS.items() if rx.search(name)]
    return hits[0] if len(hits) == 1 else None


def _iso(day: str) -> str | None:
    for fmt in ("%d-%b-%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(day.strip(), fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _nav(text: str) -> str | None:
    try:
        value = float(text.strip())
    except ValueError:
        return None
    return text.strip() if value > 0 else None


def parse_nav_all(text: str) -> list[dict[str, str]]:
    """Gold and silver ETF rows of AMFI's NAVAll.txt (semicolon separated, a header line, fund-house
    and category heading lines in between)."""
    header: list[str] | None = None
    out: list[dict[str, str]] = []
    for line in text.splitlines():
        cells = [c.strip() for c in line.split(";")]
        if header is None:
            if cells and cells[0].lower() == "scheme code":
                header = [c.lower() for c in cells]
            continue
        if len(cells) != len(header):
            continue
        row = dict(zip(header, cells, strict=True))
        name, code = row.get("scheme name", ""), row.get("scheme code", "")
        metal, day, nav = metal_of(name), _iso(row.get("date", "")), _nav(row.get("net asset value", ""))
        if metal and code.isdigit() and day and nav:
            out.append({"date": day, "metal": metal, "scheme_code": code, "scheme_name": name, "nav": nav})
    return out


def parse_history(raw: bytes, metal: str, code: str, name: str) -> list[dict[str, str]]:
    """mfapi.in's {"data": [{"date": "dd-mm-yyyy", "nav": "..."}]} as daily rows."""
    payload = json.loads(raw.decode("utf-8"))
    out = []
    for point in payload.get("data", []):
        day, nav = _iso(str(point.get("date", ""))), _nav(str(point.get("nav", "")))
        if day and nav:
            out.append({"date": day, "metal": metal, "scheme_code": code, "scheme_name": name, "nav": nav})
    return out


def read_daily(path: Path) -> dict[tuple[str, str], dict[str, str]]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8", newline="") as fh:
        return {(r["scheme_code"], r["date"]): r for r in csv.DictReader(fh)}


def write_daily(path: Path, rows: dict[tuple[str, str], dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows[k] for k in sorted(rows, key=lambda k: (rows[k]["date"], rows[k]["metal"], k[0])))


def monthly(rows: dict[tuple[str, str], dict[str, str]]) -> list[dict[str, str]]:
    """Median over ETFs of the log-% change in each month's mean NAV, by metal."""
    means: dict[tuple[str, str, str], list[float]] = {}  # (metal, code, month) -> NAVs
    days: dict[tuple[str, str], set[str]] = {}
    for r in rows.values():
        means.setdefault((r["metal"], r["scheme_code"], r["date"][:7]), []).append(float(r["nav"]))
        days.setdefault((r["metal"], r["date"][:7]), set()).add(r["date"])
    avg = {k: sum(v) / len(v) for k, v in means.items()}
    out = []
    for metal, month in sorted(days):
        y, m = int(month[:4]), int(month[5:7])
        prev = f"{y - (m == 1):04d}-{(m - 2) % 12 + 1:02d}"
        changes = [
            100.0 * math.log(v / avg[(mt, code, prev)])
            for (mt, code, mo), v in avg.items()
            if mt == metal and mo == month and (mt, code, prev) in avg
        ]
        out.append(
            {
                "month": month,
                "metal": metal,
                "etfs": str(sum(1 for (mt, _, mo) in avg if mt == metal and mo == month)),
                "days": str(len(days[(metal, month)])),
                "change_pct": f"{statistics.median(changes):.3f}" if changes else "",
            }
        )
    return out


def write_monthly(path: Path, table: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["month", "metal", "etfs", "days", "change_pct"], lineterminator="\n")
        writer.writeheader()
        writer.writerows(table)


def run(data: Path, get: Getter) -> dict:
    path = data / "etf_daily.csv"
    rows = read_daily(path)
    ok, notes, added = True, [], 0
    try:
        latest = parse_nav_all(get(NAV_ALL_URL).decode("utf-8", errors="replace"))
        if not latest:
            raise RuntimeError("no gold or silver ETF rows in NAVAll.txt")
    except Exception as exc:  # network, refusal or format: record it and keep what is held
        latest, ok = [], False
        notes.append(f"NAVAll: {exc}")
    last_held: dict[str, str] = {}
    for code, day in rows:
        last_held[code] = max(day, last_held.get(code, ""))
    # History for an ETF seen for the first time, or one with a gap (a missed run), read again whole.
    backfill = [
        r
        for r in {r["scheme_code"]: r for r in latest}.values()
        if (date.fromisoformat(r["date"]) - date.fromisoformat(last_held.get(r["scheme_code"], "1900-01-01"))).days
        > GAP_DAYS
    ]
    for r in backfill[:MAX_HISTORY_PER_RUN]:
        try:
            hist = parse_history(
                get(HISTORY_URL.format(code=r["scheme_code"])), r["metal"], r["scheme_code"], r["scheme_name"]
            )
        except Exception as exc:  # one ETF's history failing should not stop the rest
            notes.append(f"history {r['scheme_code']}: {exc}")
            continue
        for h in hist:
            added += (h["scheme_code"], h["date"]) not in rows
            rows[(h["scheme_code"], h["date"])] = h
    if len(backfill) > MAX_HISTORY_PER_RUN:
        notes.append(f"{len(backfill) - MAX_HISTORY_PER_RUN} ETFs left to backfill on later runs")
    for r in latest:
        added += (r["scheme_code"], r["date"]) not in rows
        rows[(r["scheme_code"], r["date"])] = r
    if rows:
        write_daily(path, rows)
        write_monthly(data / "monthly.csv", monthly(rows))
    return write_status(
        data,
        ok,
        source="AMFI NAVAll.txt (daily) and mfapi.in (history) for gold and silver ETFs",
        latest_date=max((d for _, d in rows), default=None),
        etfs=len({code for code, _ in rows}),
        rows=len(rows),
        rows_added=added,
        note="; ".join(notes),
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("mirror/bullion"))
    args = parser.parse_args(argv)
    status = run(args.data, http_get)
    print(json.dumps(status, indent=1))
    if not status["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
