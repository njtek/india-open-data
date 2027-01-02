"""One-off probe of RBI pages for the state loan (SDL) calendar and results. About ten requests, 8 s apart.

Second round: older results by an address built from the title RBI's old list gave (to learn whether the new
site's addresses follow the title), the non-BIS calendar annex, and a 2025 calendar."""

from __future__ import annotations

import re
import sys
import time
import urllib.request
from pathlib import Path

from indiaopendata.liquidity.http import USER_AGENT

API = "https://services.rbi.org.in/content/api/v1"
IGNORE = set("a an as at before but by for from is in into like of off on onto per since than the this that to up via with".split())


def slug(title: str, nid: int) -> str:
    words = re.sub(r"[^a-z0-9\s-]", "", title.lower().replace("/ ", " ").replace("–", " ")).split()
    return "press-releases/" + "-".join(w for w in words if w not in IGNORE) + f"-{nid}"


TITLED = {
    "r2018": ("Result of Yield/Price based Auctions of State Development Loans of State Governments", 45112),
    "r2020": ("Result of Yield Based Auction of State Development Loans of State Governments", 49891),
    "r2022": ("Result of Yield Based Auction of State Development Loans of State Governments", 53822),
    "r2024": ("Result of Yield Based Auction of State Government Securities", 58033),
    "cal2025": (
        "Indicative Calendar of Market borrowings by State Governments/ Union Territories for the Quarter "
        "October – December 2025",
        61363,
    ),
}
FIXED = {
    "wrong_text": API + "/press-releases/something-else-63490?lang=en",
    "annex2": "https://media.rbi.org.in/press-releases/2027-01/annex-ii-non-bis-calender_final_0.pdf",
}


def save(out: Path, name: str, url: str) -> None:
    try:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - fixed hosts
            (out / name).write_bytes(response.read())
    except Exception as error:  # noqa: BLE001 - a probe notes every failure
        (out / f"{name}.error").write_text(f"{url}\n{error!r}\n")
    time.sleep(8)


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name, (title, nid) in TITLED.items():
        save(out, name, f"{API}/{slug(title, nid)}?lang=en")
    for name, url in FIXED.items():
        save(out, name, url)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
