"""One-off probe: RBI's list of State Government Securities outstanding on the new site (one request)."""

from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

from indiaopendata.liquidity.http import USER_AGENT

URL = "https://services.rbi.org.in/content/api/v1/data-releases/state-government-securities-outstanding?lang=en"


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    try:
        request = urllib.request.Request(URL, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=90) as response:  # noqa: S310 - fixed host
            (out / "sdl_outstanding").write_bytes(response.read())
    except Exception as error:  # noqa: BLE001 - a probe notes every failure
        (out / "sdl_outstanding.error").write_text(f"{URL}\n{error!r}\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
