"""One-off check of the liquidity crawler on RBI's new website: read January 2027 into an empty folder."""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

from indiaopendata.liquidity.crawl import crawl
from indiaopendata.liquidity.fetch import PoliteFetcher
from indiaopendata.liquidity.http import HttpBackend
from indiaopendata.liquidity.store import Store


def main(out: Path) -> None:
    fetcher = PoliteFetcher(HttpBackend(), out / "raw", min_interval_s=2.5)
    store = Store(out)
    counts = crawl(fetcher, store, date(2026, 12, 1), date(2027, 1, 1), date.today(), 30)
    print(json.dumps(dict(counts)))
    for m in store.mmo():
        print("mmo", m.as_on, m.net_liquidity_injected, m.net_durable_liquidity, len(m.operations))
    print("tbills", len(store.tbill_auctions()))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
