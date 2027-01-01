"""One-off probe of RBI's new website for the liquidity crawler: list Oct to Dec 2026 press releases through
the new code, and keep each read kind's newest few releases, to check the parsers against the old site's."""

from __future__ import annotations

import json
import sys
import time
from datetime import date
from pathlib import Path

from indiaopendata.liquidity.crawl import READ_KINDS
from indiaopendata.liquidity.http import HttpBackend
from indiaopendata.liquidity.parse.listing import parse_listing_items
from indiaopendata.liquidity.sources import listing_url, release_api_url

EACH = 3


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    backend, picked, listed = HttpBackend(), {}, []
    for month in (date(2026, 12, 1), date(2026, 11, 1), date(2026, 10, 1)):
        for page in range(1, 8):
            items, pages = parse_listing_items(backend.get(listing_url(month, page), 60))
            time.sleep(3)
            listed += [{"nid": i.prid, "title": i.title, "on": str(i.listed_on), "kind": str(i.kind)} for i in items]
            for item in items:
                if item.kind in READ_KINDS and len(picked.setdefault(item.kind.value, [])) < EACH:
                    picked[item.kind.value].append(item)
            if page >= pages:
                break
    (out / "listed.json").write_text(json.dumps(listed, indent=0), encoding="utf-8")
    for kind, items in picked.items():
        for item in items:
            text = backend.get(release_api_url(item.slug), 60)
            (out / f"{kind}-{item.prid}.json").write_text(text, encoding="utf-8")
            print(kind, item.prid, item.listed_on, item.title)
            time.sleep(3)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
