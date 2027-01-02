"""One-off probe: RBI's list of State Government Securities outstanding on the new site (the XLS and PDF it links)."""

from __future__ import annotations

import sys
import time
import urllib.request
from pathlib import Path

from indiaopendata.liquidity.http import USER_AGENT

FILES = {
    "sdl_outstanding.xls": "https://rbidocs.rbi.org.in/rdocs/content/docs/OUTSTANDINGSGSDATA6D57F19AF40348A1A6BCBB09DDA833A9.XLS",
    "sdl_outstanding.pdf": "https://rbidocs.rbi.org.in/rdocs/content/pdfs/OUTSTANDINGSGSDATA6D57F19AF40348A1A6BCBB09DDA833A9.PDF",
}


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name, url in FILES.items():
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=90) as response:  # noqa: S310 - fixed host
                (out / name).write_bytes(response.read())
        except Exception as error:  # noqa: BLE001 - a probe notes every failure
            (out / f"{name}.error").write_text(f"{url}\n{error!r}\n")
        time.sleep(8)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
