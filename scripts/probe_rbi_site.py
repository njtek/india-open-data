"""One-off probe of RBI's new website: its layout (menus) and sitemap from the content API, to find where the
SDDS reserves template and the Bulletin's tables now live. Two requests."""

from __future__ import annotations

import sys
import time
import urllib.request
from pathlib import Path

from indiaopendata.liquidity.http import USER_AGENT

API = "https://services.rbi.org.in/content/api/v1"


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name, url in (("layout", API + "/layout?lang=en"), ("sitemap", API + "/sitemap?lang=en")):
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - fixed host
            (out / f"{name}.json").write_bytes(response.read())
        time.sleep(8)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
