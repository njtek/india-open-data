"""One-off probe of RBI's new website: the pages that hold the WSS tables, the G-sec outstanding list, the
SDDS reserves template and the Bulletin's forward book, through the content API. Keeps each answer."""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from indiaopendata.liquidity.http import USER_AGENT

API = "https://services.rbi.org.in/content/api/v1"
WSS = "publications/weekly-statistical-supplement/monthly-issues"
URLS = [
    API + "/" + WSS + "/weekly-statistical-supplement-december-18-2026-18-december-2026?lang=en",
    API + "/listing/items?page=1&per_page=10&sort=newest&content_type=weekly_statistical_supplement&parent=" + WSS
    + "&series=40067&year=2023&month=3&lang=en",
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
        text = body.decode("utf-8", errors="replace")
        found = re.search(r'<script id="ng-state" type="application/json">(.*?)</script>', text, re.S)
        (out / f"{i:02d}.json").write_text(found.group(1) if found else text[:3000], encoding="utf-8")
        summary.append({"i": i, "url": url, "status": status, "bytes": len(body)})
        time.sleep(8)
    (out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
