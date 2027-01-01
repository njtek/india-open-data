"""Daily Agmarknet mandi prices from data.gov.in into the `mandi/` dataset.

python -m indiaopendata.mandi.pull --data mirror/mandi

Reads the "Current Daily Price of Various Commodities from Various Markets (Mandi)" resource
(today's snapshot, 1,000 records a page) and keeps every row. data.gov.in only serves the
current snapshot, so the history here grows one day at a time. Needs a free data.gov.in key in
`DATA_GOV_API_KEY`; the key is sent only to api.data.gov.in and never written or printed.

Files:
- `raw/YYYY/YYYY-MM-DD.csv.gz`: every market row with that arrival date, as data.gov.in served it.
- `revised/YYYY/YYYY-MM-DD.csv.gz`: an earlier copy of a market row whose prices data.gov.in later changed, with
  `replaced_at`, so no price read is lost.
- `commodity_daily.csv`: per arrival date and commodity, the number of markets and the median and
  mean modal price (Rs per quintal), rebuilt from `raw/` on every run.
- `status.json`: when the run finished, whether it read every page, and row counts.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import os
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from indiaopendata.status import write_status

RESOURCE = "9ef84268-d588-465a-a308-a864a43d0070"
API_URL = f"https://api.data.gov.in/resource/{RESOURCE}"
PAGE = 1000
USER_AGENT = "india-open-data/0.1 (open mirror of public data; +https://github.com/njtek/india-open-data)"
COLUMNS = ["state", "district", "market", "commodity", "variety", "grade", "arrival_date"]
PRICES = ["min_price", "max_price", "modal_price"]
FIELDS = COLUMNS + PRICES

Getter = Callable[[dict[str, str]], dict]


def http_get(key: str, timeout_s: float = 120.0, tries: int = 4) -> Getter:
    def get(params: dict[str, str]) -> dict:
        query = urllib.parse.urlencode({"api-key": key, "format": "json", **params})
        request = urllib.request.Request(f"{API_URL}?{query}", headers={"User-Agent": USER_AGENT})
        last: Exception | None = None
        for attempt in range(tries):
            try:
                with urllib.request.urlopen(request, timeout=timeout_s) as response:  # noqa: S310 - fixed host
                    return json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 403):
                    raise PermissionError(f"data.gov.in refused the key (HTTP {exc.code})") from None
                last = RuntimeError(f"HTTP {exc.code}")
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                last = RuntimeError(type(exc).__name__)
            time.sleep(15 * (attempt + 1))
        raise RuntimeError(f"data.gov.in failed after {tries} tries ({last})")

    return get


def iso_date(raw: str) -> str | None:
    """dd/mm/yyyy (data.gov.in) or yyyy-mm-dd to yyyy-mm-dd."""
    s = str(raw or "").strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    parts = s.replace("-", "/").split("/")
    if len(parts) == 3 and len(parts[2]) == 4 and parts[0].isdigit() and parts[1].isdigit():
        return f"{parts[2]}-{int(parts[1]):02d}-{int(parts[0]):02d}"
    return None


def clean(rec: dict) -> dict[str, str] | None:
    low = {str(k).lower(): v for k, v in rec.items()}
    row = {f: str(low.get(f) if low.get(f) is not None else "").strip() for f in FIELDS}
    day = iso_date(row["arrival_date"])
    if day is None or not row["commodity"]:
        return None
    row["arrival_date"] = day
    return row


def fetch_all(get: Getter, pause_s: float = 2.0) -> tuple[list[dict[str, str]], int | None]:
    """Every record of the current snapshot, paging until a short page or the reported total."""
    rows: list[dict[str, str]] = []
    offset, total = 0, None
    while True:
        body = get({"limit": str(PAGE), "offset": str(offset)})
        records = body.get("records") or []
        if total is None and str(body.get("total", "")).isdigit():
            total = int(body["total"])
        rows.extend(r for r in (clean(x) for x in records) if r is not None)
        offset += len(records)
        if len(records) < PAGE or (total is not None and offset >= total):
            return rows, total
        time.sleep(pause_s)


def _key(row: dict[str, str]) -> tuple[str, ...]:
    return tuple(row[c] for c in COLUMNS)


def read_day(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with gzip.open(path, "rt", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def write_day(path: Path, rows: list[dict[str, str]], fields: list[str] = FIELDS) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(sorted(rows, key=lambda r: (*_key(r), r.get("replaced_at", ""))))
    # mtime=0 keeps the file byte-identical when the rows have not changed.
    with gzip.GzipFile(path, "wb", mtime=0) as fh:
        fh.write(buf.getvalue().encode("utf-8"))


def merge(data: Path, rows: list[dict[str, str]], now: str = "") -> dict[str, int]:
    """Add rows to their day files; a later copy of the same market row replaces the earlier one, and the
    earlier copy, when its prices differ, goes to `revised/` with the time it was replaced."""
    now = now or datetime.now(UTC).isoformat(timespec="seconds")
    by_day: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        by_day.setdefault(row["arrival_date"], []).append(row)
    added: dict[str, int] = {}
    for day, new in sorted(by_day.items()):
        path = data / "raw" / day[:4] / f"{day}.csv.gz"
        old = {_key(r): r for r in read_day(path)}
        before = len(old)
        replaced = [{**old[_key(r)], "replaced_at": now} for r in new if _key(r) in old and old[_key(r)] != r]
        if replaced:
            revised = data / "revised" / day[:4] / f"{day}.csv.gz"
            write_day(revised, read_day(revised) + replaced, [*FIELDS, "replaced_at"])
        old.update({_key(r): r for r in new})
        write_day(path, list(old.values()))
        added[day] = len(old) - before
    return added


def commodity_daily(data: Path) -> int:
    """Rebuild commodity_daily.csv from every day file."""
    out: list[dict[str, str]] = []
    for path in sorted((data / "raw").glob("*/*.csv.gz")):
        prices: dict[str, list[float]] = {}
        for row in read_day(path):
            try:
                price = float(row["modal_price"])
            except ValueError:
                continue
            if price > 0:
                prices.setdefault(row["commodity"], []).append(price)
        day = path.name[:10]
        for commodity, vals in sorted(prices.items()):
            out.append(
                {
                    "arrival_date": day,
                    "commodity": commodity,
                    "markets": str(len(vals)),
                    "median_modal": f"{statistics.median(vals):.2f}",
                    "mean_modal": f"{statistics.fmean(vals):.2f}",
                }
            )
    with (data / "commodity_daily.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(
            fh, fieldnames=["arrival_date", "commodity", "markets", "median_modal", "mean_modal"], lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(out)
    return len(out)


def run(data: Path, get: Getter) -> dict:
    ok, note, rows, total = True, "", [], None
    try:
        rows, total = fetch_all(get)
    except Exception as exc:  # network, refusal or format: record it and keep yesterday's data
        ok, note = False, str(exc)
    if total is not None and len(rows) < total * 0.95:
        ok, note = False, f"read {len(rows)} of {total} records"
    added = merge(data, rows) if rows else {}
    n = commodity_daily(data) if (data / "raw").exists() else 0
    return write_status(
        data,
        ok and bool(rows),
        source=f"data.gov.in resource {RESOURCE} (Agmarknet)",
        records_read=len(rows),
        records_total=total,
        rows_added_by_date=added,
        commodity_days=n,
        note=note,
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("mirror/mandi"))
    args = parser.parse_args(argv)
    key = os.environ.get("DATA_GOV_API_KEY", "").strip()
    if not key:
        status = write_status(args.data, False, note="DATA_GOV_API_KEY is not set")
    else:
        status = run(args.data, http_get(key))
    print(json.dumps(status, indent=1))


if __name__ == "__main__":
    main()
