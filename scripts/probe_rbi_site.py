"""One-off probe of RBI's new website (website.rbi.org.in) for the liquidity crawler: fetch a short list of
pages politely and save each answer, its status and final address, to a folder for the run's artifact."""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from indiaopendata.liquidity.http import USER_AGENT

NEW = "https://www.rbi.org.in"
WSS = NEW + "/web/rbi/-/publications/weekly-statistical-supplement/"
URLS = [
    NEW + "/sitemap.xml",
    NEW + "/press-releases",
    NEW + "/press-releases?page=2",
    NEW + "/press-releases/reserve-bank-india-bulletin-weekly-statistical-supplement-extract-645771",
    NEW + "/press-releases/calendar-auction-government-india-treasury-bills-645787",
    NEW + "/rbi-bulletin/monthly-issues",
    NEW + "/statistics",
    NEW + "/publications",
    NEW + "/weekly-statistical-supplement",
    NEW + "/sdds",
]


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    summary = []
    for i, url in enumerate(URLS):
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - fixed list above
                status, final, body = response.status, response.geturl(), response.read()
                kind = response.headers.get("Content-Type", "")
        except urllib.error.HTTPError as error:
            status, final, body, kind = error.code, url, error.read(), error.headers.get("Content-Type", "")
        except Exception as error:  # noqa: BLE001 - a probe notes every failure
            status, final, body, kind = 0, url, repr(error).encode(), ""
        (out / f"{i:02d}.body").write_bytes(body)
        text = body.decode("utf-8", errors="replace")
        title = re.search(r"<title[^>]*>(.*?)</title>", text, re.S | re.I)
        links = sorted(set(re.findall(r'href="([^"#]+)"', text)))
        keep = [
            x
            for x in links
            if re.search(r"press-release|statistical|sdds|bulletin|money-market|securities|documents/", x)
        ]
        summary.append(
            {
                "i": i,
                "url": url,
                "status": status,
                "final": final,
                "type": kind,
                "bytes": len(body),
                "title": title.group(1).strip()[:120] if title else "",
                "links": keep[:400],
                "start": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text))[:0],
            }
        )
        print(json.dumps(summary[-1]))
        time.sleep(3)
    (out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
