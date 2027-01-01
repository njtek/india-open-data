"""Tidy the liquidity dataset after a crawl and write its `status.json`.

python -m indiaopendata.liquidity.finish --data mirror/liquidity --crawl-ok true [--list-archive DIR]

With `--list-archive`, old copies of the press release lists move there (see `indiaopendata/prune.py`);
without it they stay in the dataset.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from indiaopendata.liquidity.sources import PRESS_RELEASES_URL
from indiaopendata.prune import keep_latest
from indiaopendata.status import write_status


def is_list_key(key: str) -> bool:
    return key == PRESS_RELEASES_URL or key.startswith("press-releases:")


def finish(data: Path, crawl_ok: bool, list_archive: Path | None = None) -> dict:
    moved = keep_latest(data / "raw", is_list_key, list_archive)
    print(f"moved {moved} old copies of list pages to the archive")
    parsed = {
        path.stem: sum(1 for _ in path.open(encoding="utf-8")) for path in sorted((data / "parsed").glob("*.jsonl"))
    }
    # No records at all means nothing was read, whatever the crawl said; readers must not trust it.
    return write_status(data, crawl_ok and sum(parsed.values()) > 0, records=parsed)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("mirror/liquidity"))
    parser.add_argument("--crawl-ok", choices=["true", "false"], required=True)
    parser.add_argument("--list-archive", type=Path, default=None, help="where old list page copies go")
    args = parser.parse_args(argv)
    print(json.dumps(finish(args.data, args.crawl_ok == "true", args.list_archive), indent=1))


if __name__ == "__main__":
    main()
