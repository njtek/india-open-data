"""One-off probe of RBI pages for the state loan (SDL) calendar and results. About ten requests, 8 s apart."""

from __future__ import annotations

import json
import sys
import time
import urllib.request
from pathlib import Path

from indiaopendata.liquidity.http import USER_AGENT

API = "https://services.rbi.org.in/content/api/v1"
FIXED = {
    "sdl_calendar": API + "/press-releases/indicative-calendar-market-borrowings-state-governments-union-territories-"
    "quarter-january-march-2027-645794?lang=en",
    "sdl_notice": API + "/press-releases/auction-state-government-securities-645396?lang=en",
    "sdl_result": API + "/press-releases/result-yieldprice-based-auction-state-government-securities-645654?lang=en",
    "gsec_notice": API + "/press-releases/auction-government-india-dated-securities-645651?lang=en",
    "debt_stats": API + "/statistics/public-debt-statistics?lang=en",
    "sdl_annex": "https://media.rbi.org.in/press-releases/2027-01/annex-i-bis-calender_final_0.pdf",
}


def get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - fixed hosts
        return response.read()


def save(out: Path, name: str, url: str) -> bytes | None:
    try:
        body = get(url)
    except Exception as error:  # noqa: BLE001 - a probe notes every failure
        (out / f"{name}.error").write_text(f"{url}\n{error!r}\n")
        return None
    (out / name).write_bytes(body)
    time.sleep(8)
    return body


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name, url in FIXED.items():
        save(out, name, url)
    # An older state loan result, found from RBI's own list for January 2017.
    for page in (1, 2, 3):
        url = (
            f"{API}/listing/items?page={page}&per_page=50&sort=newest&content_type=press_releases"
            f"&year=2017&month=1&lang=en"
        )
        body = save(out, f"list_2017_01_p{page}.json", url)
        if body is None:
            break
        for item in json.loads(body).get("items", []):
            title = item.get("title", "").lower()
            slug = item.get("slug", "")
            if "result" in title and "state" in title and slug.startswith("press-releases/"):
                save(out, "sdl_result_2017", f"{API}/{slug}?lang=en")
                return


if __name__ == "__main__":
    main(Path(sys.argv[1]))
