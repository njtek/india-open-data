"""One-off probe of RBI's new website: the pages that hold the WSS tables, the G-sec outstanding list, the
SDDS reserves template and the Bulletin's forward book, through the content API. Keeps each answer."""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from indiaopendata.liquidity.http import USER_AGENT

API = "https://services.rbi.org.in/content/api/v1"
URLS = [
    API + "/publications/weekly-statistical-supplement/monthly-issues?lang=en",
    API + "/listing/items?page=1&per_page=50&sort=newest&content_type=publications&lang=en",
    API + "/listing/filters?series=40067&lang=en",
    API + "/listing/items?page=1&per_page=20&sort=newest&series=40067&lang=en",
    API + "/listing/items?page=1&per_page=20&sort=newest&series=40066&lang=en",
    API + "/functions/financial-markets/financial-markets-watch/outstanding-government-india-securities?lang=en",
    API + "/rbi-bulletin/statistical-tables?table=reserve-bank-of-india&lang=en",
    API + "/rbi-bulletin/monthly-issues/rbi-bulletin-december-2026?lang=en",
    API + "/data-releases/sources-of-variation-in-foreign-exchange-reserves-in-india?lang=en",
    API + "/listing/items?page=1&per_page=20&sort=newest&content_type=sdds&lang=en",
    API + "/statistics/sdds?lang=en",
    API + "/data-releases/data-on-reserve-money?lang=en",
]


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    summary = []
    for i, url in enumerate(URLS):
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - fixed list above
                status, body = response.status, response.read()
        except urllib.error.HTTPError as error:
            status, body = error.code, error.read()
        except Exception as error:  # noqa: BLE001 - a probe notes every failure
            status, body = 0, repr(error).encode()
        (out / f"{i:02d}.json").write_bytes(body)
        summary.append({"i": i, "url": url, "status": status, "bytes": len(body)})
        time.sleep(3)
    (out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
