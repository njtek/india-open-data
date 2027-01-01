"""Agmarknet's monthly state-wise wholesale price report for food items, into the `agmarknet/` dataset.

python -m indiaopendata.agmarknet.pull --data mirror/agmarknet

For one commodity and month, Agmarknet 2.0's report (api.agmarknet.gov.in, official, no key) gives each
state's average mandi price that month and in earlier months. The running month is served month to date.
PricePulseIndia uses these changes for the CPI food items its own pull does not cover (edible oils, sugar,
atta, ghee, fish, eggs and others), to nowcast them and fit how much of a mandi move reaches retail.

The first run reads every month from FIRST_MONTH; later runs read the last RECHECK_MONTHS months again
(the running month grows, and a late state report can change the month before).

Files:
- `changes.csv`: month, commodity, Agmarknet commodity id, `change_pct` (median over states priced in both
  months of the log-% change on the month before), `yoy_pct` (the same on a year earlier), `states`.
- `raw/<report>/<query>/<time>-<sha>.json.gz`: every answer Agmarknet gave (the state-wise prices behind
  `changes.csv`, and the filter list), one file per distinct answer (see `indiaopendata/raw.py`).
- `status.json`: when the run finished, whether it worked, the latest month held and row counts.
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
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path

from indiaopendata.raw import keeping
from indiaopendata.status import write_status

BASE_URL = "https://api.agmarknet.gov.in/v1"
USER_AGENT = "india-open-data/0.1 (open mirror of public data; +https://github.com/njtek/india-open-data)"
MONTHS = "january february march april may june july august september october november december".split()
FIRST_MONTH = "2023-01"
RECHECK_MONTHS = 2
MIN_STATES = 3
FIELDS = ["month", "commodity", "commodity_id", "change_pct", "yoy_pct", "states"]
# Agmarknet commodity names (lower case) for CPI food items with no other daily price feed.
COMMODITIES = {
    "Mustard Oil": r"^mustard oil$",
    "Coconut Oil": r"^coconut oil$",
    "Sugar": r"^sugar$",
    "Wheat Atta": r"^wheat atta$",
    "Maida Atta": r"^maida atta$",
    "Ghee": r"^ghee$",
    "Fish": r"^fish$",
    "Egg": r"^egg$",
    "Gur": r"^gur\b",
    "Bengal Gram Dal": r"^bengal gram dal",
    "Coriander Seed": r"^cor+iander seed",
    "Black Pepper": r"^black pepper$",
    "Cashewnuts": r"^cashew",
    "Copra": r"^copra$",
    "Tamarind": r"^tamarind fruit$",
}

Getter = Callable[[str, dict], dict]


def http_get(timeout_s: float = 60.0, tries: int = 3, pause_s: float = 0.3) -> Getter:
    def get(path: str, params: dict) -> dict:
        url = f"{BASE_URL}/{path}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        last = ""
        for attempt in range(tries):
            try:
                with urllib.request.urlopen(request, timeout=timeout_s) as response:  # noqa: S310 - fixed host
                    body = json.loads(response.read().decode("utf-8"))
                time.sleep(pause_s)  # be gentle with a public server
                return body
            except urllib.error.HTTPError as exc:
                last = f"HTTP {exc.code}"
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                last = type(exc).__name__
            time.sleep(3.0 * (attempt + 1))
        raise RuntimeError(f"Agmarknet {path} failed ({last})")

    return get


def shift(month: str, k: int) -> str:
    t = int(month[:4]) * 12 + int(month[5:7]) - 1 + k
    return f"{t // 12:04d}-{t % 12 + 1:02d}"


def price_key(month: str) -> str:
    return f"prices_{MONTHS[int(month[5:7]) - 1]}_{month[:4]}"


def matched_change(rows: list[dict], month: str, months_back: int = 1) -> tuple[float | None, int]:
    """(median log-% change on `months_back` earlier over states priced in both months, states)."""
    now, before = price_key(month), price_key(shift(month, -months_back))
    moves = []
    for r in rows:
        try:
            a, b = float(r.get(now) or 0), float(r.get(before) or 0)
        except (TypeError, ValueError):
            continue
        if a > 0 and b > 0:
            moves.append(100.0 * math.log(a / b))
    return (statistics.median(moves), len(moves)) if len(moves) >= MIN_STATES else (None, len(moves))


def commodity_ids(listed: dict) -> dict[str, int]:
    """Our commodity name -> Agmarknet id, from the report's filter list."""
    out: dict[str, int] = {}
    for c in listed.get("data", {}).get("cmdt_data", []):
        name = re.sub(r"\s+", " ", str(c.get("cmdt_name", ""))).strip().lower()
        for ours, rx in COMMODITIES.items():
            if ours not in out and re.search(rx, name):
                out[ours] = int(c["cmdt_id"])
    return out


def read_changes(path: Path) -> dict[tuple[str, str], dict[str, str]]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8", newline="") as fh:
        return {(r["month"], r["commodity"]): r for r in csv.DictReader(fh)}


def write_changes(path: Path, rows: dict[tuple[str, str], dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows[k] for k in sorted(rows))


def months_to_read(held: dict[tuple[str, str], dict[str, str]], commodity: str, running: str) -> list[str]:
    """Every month from FIRST_MONTH for a commodity not yet held, else the last RECHECK_MONTHS."""
    start = shift(running, 1 - RECHECK_MONTHS) if any(c == commodity for _, c in held) else FIRST_MONTH
    out, m = [], start
    while m <= running:
        out.append(m)
        m = shift(m, 1)
    return out


def run(data: Path, get: Getter, today: date) -> dict:
    get = keeping(get, data / "raw")  # every report as served, so the state prices are kept too
    path = data / "changes.csv"
    rows = read_changes(path)
    running = f"{today.year:04d}-{today.month:02d}"
    ok, notes, added, failed = True, [], 0, 0
    try:
        ids = commodity_ids(get("daily-price-arrival/filters", {}))
        missing = sorted(set(COMMODITIES) - set(ids))
        if missing:
            notes.append("not in Agmarknet's list: " + ", ".join(missing))
        if not ids:
            raise RuntimeError("none of the commodities is in the filter list")
    except Exception as exc:  # network, refusal or format: record it and keep what is held
        ids, ok = {}, False
        notes.append(f"filters: {exc}")
    for name, cid in sorted(ids.items()):
        for month in months_to_read(rows, name, running):
            params = {
                "report_mode": "Statewise",
                "commodity": cid,
                "year": int(month[:4]),
                "month": int(month[5:7]),
                "state": 0,
                "district": 0,
                "export": "false",
            }
            try:
                report = get("price-trend/wholesale-prices-monthly", params).get("rows") or []
            except Exception:  # one report failing should not stop the rest
                failed += 1
                continue
            change, states = matched_change(report, month)
            year, _ = matched_change(report, month, 12)
            if change is None:
                continue
            added += (month, name) not in rows
            rows[(month, name)] = {
                "month": month,
                "commodity": name,
                "commodity_id": str(cid),
                "change_pct": f"{change:.3f}",
                "yoy_pct": "" if year is None else f"{100.0 * (math.exp(year / 100.0) - 1.0):.1f}",
                "states": str(states),
            }
    if failed:
        notes.append(f"{failed} reports could not be read")
        ok = ok and failed < 10
    if rows:
        write_changes(path, rows)
    return write_status(
        data,
        ok,
        source="Agmarknet 2.0 monthly state-wise wholesale price report (api.agmarknet.gov.in)",
        latest_month=max((m for m, _ in rows), default=None),
        commodities=len({c for _, c in rows}),
        rows=len(rows),
        rows_added=added,
        note="; ".join(notes),
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("mirror/agmarknet"))
    args = parser.parse_args(argv)
    status = run(args.data, http_get(), datetime.now(UTC).date())
    print(json.dumps(status, indent=1))
    if not status["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
