"""Read RBI's State Government Securities (SDL) releases for LiquidityLens's auction calendar pages.

    python -m indiaopendata.liquidity.sdl --data mirror/liquidity --from 2016-04 --max-requests 40

Three kinds, found by title in RBI's own monthly press release lists (the new site's content API):

- the quarterly calendar ("Indicative Calendar of Market borrowings by State Governments..."), with its PDF
  annexes from 2026-27 on (`sdl_calendar.jsonl`);
- the weekly auction notice ("Auction of State Government Securities"), read only when listed in the last
  three weeks, since it matters only until its auction (`sdl_notice.jsonl`);
- the weekly auction result ("Result of ... Auction of State Government Securities / State Development
  Loans"), read back to --from, since the loans it lists give the maturities (`sdl_result.jsonl`);
- with --lists, RBI's list of State Government Securities outstanding, from CSV copies kept in this
  repository (`sdl_outstanding.jsonl`), read before anything is fetched.

Each run goes through the months newest first. This month's and last month's lists are read again after six
hours (the liquidity crawl's copy of the same list is reused); older lists are kept and never fetched twice,
so each run reaches further back. A run stops after --max-requests requests to RBI, or at the first one RBI's
firewall turns away, and goes on from there next time. Every answer is kept under `raw/` (the PDFs under
`raw-pdf/`, gzipped); a release that could not be parsed is parsed again from its kept copy on a later run.
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import urllib.request
from collections import Counter
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from indiaopendata.liquidity.crawl import LIST_MAX_AGE_S, MAX_LISTING_PAGES, RbiRefused, api_text, months
from indiaopendata.liquidity.fetch import FetchError, PoliteFetcher
from indiaopendata.liquidity.http import USER_AGENT, HttpBackend
from indiaopendata.liquidity.parse.borrowings import NotMarketBorrowings, parse_market_borrowings
from indiaopendata.liquidity.parse.listing import ListedRelease, parse_listing_items
from indiaopendata.liquidity.parse.release import parse_release, release_text
from indiaopendata.liquidity.parse.sdl import (
    NotSdlOutstanding,
    calendar_quarter_total,
    parse_calendar_html,
    parse_calendar_pdf,
    parse_sdl_notice,
    parse_sdl_outstanding,
    parse_sdl_result,
)
from indiaopendata.liquidity.sources import ReleaseKind, listing_url, release_api_url, release_kind
from indiaopendata.liquidity.store import Store, _encode
from indiaopendata.raw import keep

CALENDAR, NOTICE, RESULT = "sdl_calendar", "sdl_notice", "sdl_result"
_NOTICE = re.compile(r"^auction of state government securities\b", re.IGNORECASE)
_RESULT = re.compile(
    r"^results? of\b.*\bauctions?\b.*\b(state development loans|state government securities)\b", re.IGNORECASE
)
_NOT = re.compile(r"full auction|\bomo\b|open market|switch|conversion|buy\s*-?\s*back", re.IGNORECASE)
NOTICE_DAYS = 21  # a notice listed longer ago than this is past its auction
PDF_HOSTS = frozenset({"media.rbi.org.in", "rbidocs.rbi.org.in"})
SEEN = "sdl_seen"


def sdl_kind(title: str) -> str | None:
    """Which of the three kinds a press release title names, or None."""
    text = " ".join(title.split())
    if release_kind(text) is ReleaseKind.SDL_CALENDAR:
        return CALENDAR
    if _NOT.search(text):
        return None
    if _NOTICE.search(text):
        return NOTICE
    if _RESULT.search(text):
        return RESULT
    return None


class CountingBackend:
    """The HTTP backend, counting the requests that reach RBI (kept copies are not counted)."""

    def __init__(self, backend: Any) -> None:
        self.backend, self.calls = backend, 0

    def get(self, url: str, timeout_s: float, form: dict[str, str] | None = None) -> str:
        self.calls += 1
        return self.backend.get(url, timeout_s, form)


def http_bytes(url: str, timeout_s: float = 60.0) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout_s) as response:  # noqa: S310 - host checked by caller
        return response.read()


def calendar_files(text: str) -> list[str]:
    """The PDF annexes a calendar release (its content API's JSON) lists, on RBI's own hosts."""
    try:
        data = json.loads(text)
    except ValueError:
        return []
    found: list[str] = []
    for section in data.get("sections") or []:
        for item in (section.get("data") or {}).get("files") or []:
            url = str(item.get("url") or "")
            parts = urlsplit(url)
            if parts.scheme == "https" and (parts.hostname or "") in PDF_HOSTS and url.lower().endswith(".pdf"):
                found.append(url)
    # Annexes are also linked in the body text: keep the order, once each.
    body = json.dumps(data)
    for url in re.findall(r"https://media\.rbi\.org\.in/press-releases/[\w/-]+\.pdf", body):
        if url not in found:
            found.append(url)
    return found


class SdlCrawl:
    def __init__(
        self,
        fetcher: PoliteFetcher,
        store: Store,
        data: Path,
        counter: CountingBackend,
        get_bytes: Callable[[str], bytes] = http_bytes,
    ) -> None:
        self.fetcher, self.store, self.data, self.counter, self.get_bytes = fetcher, store, data, counter, get_bytes

    # Seen releases, in their own file so the liquidity crawl's list stays as it is.
    def seen(self) -> dict[int, dict[str, Any]]:
        return {row["prid"]: row for row in self.store._read(SEEN)}

    def mark(self, listed: ListedRelease, kind: str, ok: bool) -> None:
        row = {"prid": listed.prid, "kind": kind, "title": listed.title, "ok": ok, "slug": listed.slug}
        self.store._upsert(SEEN, "prid", [row])

    def pdf(self, url: str) -> bytes:
        """A PDF annex: the kept copy, or fetched once and kept."""
        folder = self.data / "raw-pdf" / urlsplit(url).path.strip("/")
        held = sorted(folder.glob("*.gz")) if folder.exists() else []
        if held:
            return gzip.decompress(held[-1].read_bytes())
        self.counter.calls += 1
        self.fetcher._wait_turn()  # the same pace as every other request to RBI
        body = self.get_bytes(url)
        if not body.startswith(b"%PDF"):
            raise RbiRefused(url)
        keep(self.data / "raw-pdf", urlsplit(url).path.strip("/"), body, "pdf")
        return body

    def read(self, listed: ListedRelease, kind: str) -> bool:
        text = api_text(self.fetcher, release_api_url(listed.slug), None)
        html = release_text(text)
        released_on = parse_release(html).released_on or listed.listed_on
        if kind == RESULT:
            items: list[Any] = parse_sdl_result(html, listed.listed_on)
        elif kind == NOTICE:
            items = parse_sdl_notice(html)
        else:
            items = parse_calendar_html(html)
            if not items:
                for url in calendar_files(text):
                    items += parse_calendar_pdf(self.pdf(url))
            row = {
                "prid": listed.prid,
                "released_on": _encode(released_on),
                "title": listed.title,
                "total": calendar_quarter_total(html),
                "items": _encode(items),
            }
            if items:
                self.store._upsert(CALENDAR, "prid", [row])
            return bool(items)
        if items:
            self.store.save_release_items(kind, listed.prid, released_on, items)
        return bool(items)

    def list_month(self, month: date, today: date) -> list[ListedRelease]:
        recent = (today.year * 12 + today.month) - (month.year * 12 + month.month) <= 1
        found: list[ListedRelease] = []
        for page in range(1, MAX_LISTING_PAGES + 1):
            items, pages = parse_listing_items(
                api_text(self.fetcher, listing_url(month, page), LIST_MAX_AGE_S if recent else None)
            )
            found += items
            if not items or page >= pages:
                break
        return found

    def run(self, start: date, today: date, max_requests: int) -> Counter:
        counts: Counter = Counter()
        seen = self.seen()
        for month in months(start, today):
            if counts["rejected"] or self.counter.calls >= max_requests:
                counts["months_left"] += 1
                continue
            try:
                listed = self.list_month(month, today)
            except (RbiRefused, FetchError):
                counts["rejected"] += 1
                continue
            counts["months"] += 1
            for release in listed:
                kind = sdl_kind(release.title)
                if kind is None or not release.slug:
                    continue
                if kind == NOTICE and (release.listed_on is None or release.listed_on < today - timedelta(NOTICE_DAYS)):
                    continue
                held = seen.get(release.prid)
                if held is not None and held["ok"]:
                    continue
                kept = self.fetcher.latest(release_api_url(release.slug)) is not None
                if counts["rejected"] or (not kept and self.counter.calls >= max_requests):
                    counts["releases_left"] += 1
                    continue
                try:
                    ok = self.read(release, kind)
                except (RbiRefused, FetchError):
                    counts["rejected"] += 1
                    continue
                self.mark(release, kind, ok)
                seen[release.prid] = {"ok": ok}
                counts[f"{kind}_{'ok' if ok else 'unparsed'}{'_again' if kept else ''}"] += 1
        counts["requests"] = self.counter.calls
        return counts


def save_lists(folder: Path, store: Store) -> Counter:
    """RBI's lists of State Government Securities outstanding, as CSV files kept in this repository
    (`dataupload/sdl_outstanding/`): RBI's site shows the file's download to GitHub's machines as a bot check,
    so a copy saved by hand is read instead. Each list is kept once, by its date (`sdl_outstanding.jsonl`)."""
    counts: Counter = Counter()
    for path in sorted(folder.glob("*.csv")) if folder.exists() else []:
        try:
            found = parse_sdl_outstanding(path.read_text(encoding="utf-8-sig"))
        except (NotSdlOutstanding, UnicodeDecodeError):
            counts["list_unparsed"] += 1
            continue
        row = {**_encode(found), "file": path.name}
        store._upsert("sdl_outstanding", "as_on", [row])
        counts["lists"] += 1
    return counts


def save_borrowings(folder: Path, store: Store) -> Counter:
    """RBI's market borrowings table (WSS Table 14), as CSV files kept in this repository
    (`dataupload/market_borrowings/`, saved by hand): the Centre's and States' gross and net borrowing so far
    in each fiscal year, week by week. Every week of every file is kept (`market_borrowings.jsonl`, by date);
    a newer file's figure for a week replaces an older one's."""
    counts: Counter = Counter()
    for path in sorted(folder.glob("*.csv")) if folder.exists() else []:
        try:
            weeks = parse_market_borrowings(path.read_text(encoding="utf-8-sig"))
        except (NotMarketBorrowings, UnicodeDecodeError):
            counts["borrowings_unparsed"] += 1
            continue
        store._upsert("market_borrowings", "as_on", [{**_encode(w), "file": path.name} for w in weeks])
        counts["borrowing_weeks"] += len(weeks)
    return counts


def _month(text: str) -> date:
    year, month = text.split("-")
    return date(int(year), int(month), 1)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--from", dest="start", default="2016-04", help="oldest month to go back to, YYYY-MM")
    parser.add_argument("--max-requests", type=int, default=40, help="most requests to RBI in this run")
    parser.add_argument("--interval", type=float, default=2.5, help="least seconds between two requests to RBI")
    parser.add_argument("--lists", type=Path, default=None, help="folder of SDL outstanding lists saved as CSV")
    parser.add_argument("--borrowings", type=Path, default=None, help="folder of WSS Table 14 files saved as CSV")
    args = parser.parse_args(argv)
    counter = CountingBackend(HttpBackend())
    fetcher = PoliteFetcher(counter, args.data / "raw", min_interval_s=max(args.interval, 2.5))
    crawl = SdlCrawl(fetcher, Store(args.data), args.data, counter)
    counts = save_lists(args.lists, crawl.store) if args.lists else Counter()
    if args.borrowings:
        counts.update(save_borrowings(args.borrowings, crawl.store))
    counts.update(crawl.run(_month(args.start), date.today(), args.max_requests))
    for key in sorted(counts):
        print(f"{key}: {counts[key]}")
    (args.data / "sdl_counts.json").write_text(json.dumps(dict(sorted(counts.items())), indent=1) + "\n", "utf-8")
    if counts["rejected"]:
        raise SystemExit("RBI turned a request away; the next run goes on from here.")


if __name__ == "__main__":
    main()
