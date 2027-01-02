"""One-off check of the WSS crawl on RBI's new website: this month and last into an empty folder, then
March 2023 going back (a few requests, 2.5 s apart)."""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

from indiaopendata.liquidity.crawl import crawl_wss
from indiaopendata.liquidity.fetch import PoliteFetcher
from indiaopendata.liquidity.http import HttpBackend
from indiaopendata.liquidity.parse.money_map import BALANCE, RESERVE, STOCK
from indiaopendata.liquidity.store import Store


def main(out: Path) -> None:
    fetcher = PoliteFetcher(HttpBackend(), out / "raw", min_interval_s=2.5)
    store = Store(out)
    print(json.dumps(dict(crawl_wss(fetcher, store, 20, date.today()))))
    print(json.dumps(dict(crawl_wss(fetcher, store, 4, date(2023, 4, 5), oldest=date(2023, 3, 1)))))
    for kind in (BALANCE, RESERVE, STOCK):
        print(kind, [(str(t.as_on), str(t.year_ago_on), str(t.year_end_on)) for t in store.money_tables(kind)])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
