"""Tidy the liquidity dataset after a crawl, check its health and write its `status.json`.

python -m indiaopendata.liquidity.finish --data mirror/liquidity --crawl-ok true [--list-archive DIR]
python -m indiaopendata.liquidity.finish --data mirror/liquidity --check

With `--list-archive`, old copies of the press release lists move there (see `indiaopendata/prune.py`);
without it they stay in the dataset.

`status.json` lists `problems`: requests RBI refused in the last run, releases that could not be read, and
datasets whose newest figure is older than RBI's usual gap. `ok` still says only whether the crawl ran, since
readers copy the data on it. `--check` exits with an error when there are problems, so the workflow run fails
and GitHub sends its failure notice: a site change shows the day it happens, not weeks later.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from indiaopendata.liquidity.sources import API, PRESS_RELEASES_URL
from indiaopendata.prune import keep_latest
from indiaopendata.status import write_status

IST = timedelta(hours=5, minutes=30)
# Dataset: the files that hold it, the date field, and the most days RBI usually takes between two figures.
FRESHNESS: dict[str, tuple[tuple[str, ...], str, int]] = {
    "Money Market Operations": (("mmo",), "as_on", 4),
    "RBI balance sheet (WSS)": (("wss_rbi_balance",), "as_on", 21),
    "Reserve money (WSS)": (("money_reserve_money",), "as_on", 45),
    "Money stock (WSS)": (("money_money_stock",), "as_on", 45),
    "G-sec outstanding list": (("gsec_outstanding",), "as_on", 30),
    "Forward book": (("imf_forward_book", "sdds_forward_book", "forward_book"), "as_on", 100),
    "T-bill calendar": (("tbill_calendar",), "released_on", 100),
}
RELEASE_KINDS = ("mmo", "tbill_calendar", "gsec_calendar", "fx_swap", "omo", "gsec_buyback", "gsec_switch")


def is_list_key(key: str) -> bool:
    return key == PRESS_RELEASES_URL or key.startswith(("press-releases:", f"{API}/listing/"))


def newest(parsed: Path, names: tuple[str, ...], field: str) -> date | None:
    found = [
        json.loads(line).get(field)
        for name in names
        if (parsed / f"{name}.jsonl").exists()
        for line in (parsed / f"{name}.jsonl").open(encoding="utf-8")
    ]
    days = [date.fromisoformat(str(d)[:10]) for d in found if d]
    return max(days) if days else None


def problems(data: Path, today: date, counts: dict[str, int]) -> list[str]:
    """What needs a look: refused requests, unread releases and stale datasets, in plain words."""
    found = [f"RBI refused {n} request(s) ({key})" for key, n in counts.items() if key.endswith("rejected") and n]
    found += [
        f"{n} {key.removesuffix('_unparsed')} release(s) could not be read"
        for key, n in counts.items()
        if n and key.endswith("_unparsed") and key.removesuffix("_unparsed") in RELEASE_KINDS
    ]
    if counts.get("outstanding_unparsed"):
        found.append("the G-sec outstanding list could not be read")
    for name, (files, field, days) in FRESHNESS.items():
        last = newest(data / "parsed", files, field)
        if last is None:
            found.append(f"{name}: no figures")
        elif (today - last).days > days:
            found.append(f"{name}: newest figure is for {last}, {(today - last).days} days ago")
    return found


def finish(data: Path, crawl_ok: bool, list_archive: Path | None = None, today: date | None = None) -> dict:
    moved = keep_latest(data / "raw", is_list_key, list_archive)
    print(f"moved {moved} old copies of list pages to the archive")
    parsed = {
        path.stem: sum(1 for _ in path.open(encoding="utf-8")) for path in sorted((data / "parsed").glob("*.jsonl"))
    }
    counts_path = data / "crawl_counts.json"
    counts = json.loads(counts_path.read_text(encoding="utf-8")) if counts_path.exists() else {}
    today = today or (datetime.now(UTC) + IST).date()
    # No records at all means nothing was read, whatever the crawl said; readers must not trust it.
    ok = crawl_ok and sum(parsed.values()) > 0
    return write_status(data, ok, records=parsed, problems=problems(data, today, counts))


def check(data: Path) -> int:
    """Print each problem as a workflow error; 1 when there are any."""
    status = json.loads((data / "status.json").read_text(encoding="utf-8"))
    for problem in status.get("problems") or []:
        print(f"::error title=Liquidity data::{problem}")
    return 1 if status.get("problems") or not status.get("ok") else 0


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("mirror/liquidity"))
    parser.add_argument("--crawl-ok", choices=["true", "false"])
    parser.add_argument("--list-archive", type=Path, default=None, help="where old list page copies go")
    parser.add_argument("--check", action="store_true", help="fail when status.json lists problems")
    args = parser.parse_args(argv)
    if args.check:
        sys.exit(check(args.data))
    if args.crawl_ok is None:
        parser.error("--crawl-ok is needed unless --check")
    print(json.dumps(finish(args.data, args.crawl_ok == "true", args.list_archive), indent=1))


if __name__ == "__main__":
    main()
