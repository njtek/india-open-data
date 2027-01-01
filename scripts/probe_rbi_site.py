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
    "https://rbi.org.in/pressreleases_rss.xml",
    NEW + "/data-releases/money-market-operations",
    NEW + "/data-releases/data-on-reserve-money",
    NEW + "/data-releases/laf",
]
CHUNKS = NEW + "/"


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
        keep = [x for x in links if not x.startswith(("/hi/", "/static", "/o/", "/themes", "/core", "/modules"))]
        main = text[text.find("<main") :] if "<main" in text else text
        plain = re.sub(r"[ \t\r\f\v]+", " ", re.sub(r"<(script|style)[^>]*>.*?</\1>|<[^>]+>", " ", main, flags=re.S))
        plain = re.sub(r"\n\s*\n+", "\n", plain)
        summary.append(
            {
                "i": i,
                "url": url,
                "status": status,
                "final": final,
                "bytes": len(body),
                "type": kind,
                "title": title.group(1).strip()[:120] if title else "",
                "tables": text.count("<table"),
                "links": keep[:500],
                "text": plain[:6000],
            }
        )
        print(json.dumps(summary[-1]))
        time.sleep(3)
    home = urllib.request.urlopen(urllib.request.Request(NEW + "/", headers={"User-Agent": USER_AGENT}), timeout=60)
    page = home.read().decode("utf-8", errors="replace")
    scripts = sorted(set(re.findall(r'(?:src|href)="([^"]+\.js)"', page)))
    print(json.dumps({"scripts": scripts}))
    for name in scripts:
        url = name if name.startswith("http") else NEW + "/" + name.lstrip("/")
        time.sleep(3)
        try:
            js = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=60)
            code = js.read().decode("utf-8", errors="replace")
        except Exception as error:  # noqa: BLE001
            print(json.dumps({"js": url, "error": repr(error)}))
            continue
        hosts = sorted(set(re.findall(r"https?://[a-z0-9.-]+rbi\.org\.in[^\"'`\s]*", code)))[:80]
        apis = sorted(set(re.findall(r"[\"'`](/(?:api|jsonapi|rest|graphql|o/)[^\"'`\s]{0,120})", code)))[:120]
        print(json.dumps({"js": url, "bytes": len(code), "hosts": hosts, "apis": apis}))
    (out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
