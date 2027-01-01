"""Daily exchange rates per US dollar from Frankfurter (ECB reference rates) into the `fx/` dataset.

python -m indiaopendata.fx.pull --data mirror/fx

Each run reads only the days since the last one kept (plus a few, to catch a late correction).
No key is needed.

Files:
- `usd_daily.csv`: one row per business day, one column per currency (units per 1 USD), oldest first.
- `raw/usd/<time>-<sha>.json.gz`: every distinct answer Frankfurter gave (see `indiaopendata/raw.py`).
- `status.json`: when the run finished, whether it worked, and the latest date held.
"""

from __future__ import annotations

import argparse
import csv
import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from indiaopendata.raw import keep_json
from indiaopendata.status import write_status

API_URL = "https://api.frankfurter.dev/v1/{start}..?base=USD"
USER_AGENT = "india-open-data/0.1 (open mirror of public data; +https://github.com/njtek/india-open-data)"
FIRST_DAYS = 30  # history read on the first run
OVERLAP_DAYS = 5  # days read again on later runs

Getter = Callable[[date], dict]


def http_get(start: date, timeout_s: float = 60.0, tries: int = 4) -> dict:
    request = urllib.request.Request(API_URL.format(start=start.isoformat()), headers={"User-Agent": USER_AGENT})
    last = ""
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(request, timeout=timeout_s) as response:  # noqa: S310 - fixed host
                return json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last = type(exc).__name__
        time.sleep(15 * (attempt + 1))
    raise RuntimeError(f"Frankfurter failed after {tries} tries ({last})")


def read_rates(path: Path) -> dict[str, dict[str, str]]:
    """Kept rows by date, without the empty cells."""
    if not path.exists():
        return {}
    with path.open(encoding="utf-8", newline="") as fh:
        return {row.pop("date"): {k: v for k, v in row.items() if v} for row in csv.DictReader(fh)}


def write_rates(path: Path, rows: dict[str, dict[str, str]]) -> None:
    currencies = sorted({c for row in rows.values() for c in row})
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["date", *currencies], lineterminator="\n")
        writer.writeheader()
        writer.writerows({"date": day, **rows[day]} for day in sorted(rows))


def run(data: Path, get: Getter, today: date) -> dict:
    path = data / "usd_daily.csv"
    rows = read_rates(path)
    back = timedelta(days=OVERLAP_DAYS) if rows else timedelta(days=FIRST_DAYS)
    start = (date.fromisoformat(max(rows)) if rows else today) - back
    ok, note, added = True, "", 0
    try:
        answer = get(start)
        keep_json(data / "raw", "usd", answer)  # as served, so a later correction keeps the earlier rate
        rates = answer["rates"]
        new = {day: {c: str(v) for c, v in values.items()} for day, values in rates.items()}
        if not new:
            raise RuntimeError("no rates returned")
        added = len(new.keys() - rows.keys())
        rows.update(new)
        write_rates(path, rows)
    except Exception as exc:  # network, refusal or format: record it and keep what is held
        ok, note = False, str(exc) or type(exc).__name__
    return write_status(
        data,
        ok,
        source="Frankfurter (European Central Bank reference rates)",
        latest_date=max(rows) if rows else None,
        days=len(rows),
        days_added=added,
        note=note,
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("mirror/fx"))
    args = parser.parse_args(argv)
    status = run(args.data, http_get, datetime.now(UTC).date())
    print(json.dumps(status, indent=1))
    if not status["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
