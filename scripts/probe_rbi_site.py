"""One-off probe of RBI's new website: list the WSS tables of March 2023 and December 2026 and keep the
three tables the Money map uses, to fit the WSS parsers to the new pages. A few requests, 8 s apart."""

from __future__ import annotations

import json
import sys
import time
import urllib.request
from pathlib import Path

from indiaopendata.liquidity.http import USER_AGENT

API = "https://services.rbi.org.in/content/api/v1"
WSS = "publications/weekly-statistical-supplement/monthly-issues"
WANT = ("reserve money", "liabilities and assets", "money stock")


def get(url: str) -> str:
    time.sleep(8)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - fixed host
        return response.read().decode("utf-8", errors="replace")


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for year, month in ((2023, 3), (2026, 12)):
        url = (
            f"{API}/listing/items?page=1&per_page=100&sort=newest&content_type=weekly_statistical_supplement"
            f"&parent={WSS}&series=40067&year={year}&month={month}&lang=en"
        )
        text = get(url)
        (out / f"list-{year}-{month:02d}.json").write_text(text, encoding="utf-8")
        items = json.loads(text).get("items") or []
        picked = {}
        for item in items:
            title = str(item.get("title", "")).lower()
            for want in WANT:
                if want in title and want not in picked:
                    picked[want] = item["slug"]
        for want, slug in picked.items():
            (out / f"table-{year}-{month:02d}-{want.replace(' ', '-')}.json").write_text(
                get(f"{API}/{slug}?lang=en"), encoding="utf-8"
            )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
