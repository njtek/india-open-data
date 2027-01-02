"""Read RBI's press releases month by month and keep the ones used for banking liquidity data.

    python -m indiaopendata.liquidity.crawl --from 2016-04 --recent-years 3 --max-releases 60 --backfill-releases 15

The last three years are read first. Once they are complete, each run also goes a few releases
further back, towards --from, so older years are added slowly.

Since RBI's new website (January 1, 2027), each month's list comes from the site's content API, 50 releases a
page, and each release's text from the same API (`sources.NEW_SITE_FROM`). Months before the move were read on
the old site, whose kept copies stay under `data/raw/` and are still parsed again after a parser fix. Each
release is fetched once and kept unchanged; parsed records go to `data/parsed/`. The current and previous
month's lists are read again after six hours, because RBI adds to them; older lists are never fetched twice.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

from indiaopendata.liquidity.fetch import FetchError, PoliteFetcher
from indiaopendata.liquidity.http import HttpBackend
from indiaopendata.liquidity.parse.calendars import parse_fx_swap, parse_gsec_calendar, parse_tbill_calendar
from indiaopendata.liquidity.parse.cga import NotCgaAccounts, parse_cga_accounts
from indiaopendata.liquidity.parse.forwards import NotForwardBook, parse_forward_book
from indiaopendata.liquidity.parse.imf import NotImfData, parse_imf_forwards
from indiaopendata.liquidity.parse.listing import ListedRelease, ListedWssTable, parse_listing_items, parse_wss_listing
from indiaopendata.liquidity.parse.mmo import NotMoneyMarketOperations, parse_mmo
from indiaopendata.liquidity.parse.money_map import BALANCE, RESERVE, STOCK, parse_money_table
from indiaopendata.liquidity.parse.notices import parse_notice
from indiaopendata.liquidity.parse.outstanding import NotOutstandingList, parse_outstanding
from indiaopendata.liquidity.parse.release import parse_release, release_text, static_page_text, wss_table_text
from indiaopendata.liquidity.parse.sdds import NotReservesTemplate, parse_release_calendar, parse_reserves_template
from indiaopendata.liquidity.parse.wss import NotWssTable, parse_rbi_balance_sheet, parse_reserve_money
from indiaopendata.liquidity.sources import (
    FORWARD_BOOK_KNOWN_ID,
    GSEC_OUTSTANDING_URL,
    IMF_FORWARD_URL,
    NEW_SITE_FROM,
    NEW_SITE_IDS,
    SDDS_CALENDAR_KNOWN_ID,
    ReleaseKind,
    bulletin_page_url,
    cga_accounts_url,
    listing_url,
    press_release_url,
    release_api_url,
    sdds_calendar_url,
    sdds_template_url,
    wss_listing_url,
    wss_page_url,
    wss_table_api_url,
)
from indiaopendata.liquidity.store import Store

DAY_S = 24 * 3600
# Recent lists are read again on every daily run, but not twice in one day (the backup run reuses them).
LIST_MAX_AGE_S = 6 * 3600
READ_KINDS = (
    ReleaseKind.MONEY_MARKET_OPERATIONS,
    ReleaseKind.TBILL_CALENDAR,
    ReleaseKind.DATED_SECURITIES_CALENDAR,
    ReleaseKind.FX_SWAP,
    ReleaseKind.GSEC_BUYBACK,
    ReleaseKind.GSEC_SWITCH,
    ReleaseKind.RBI_SURPLUS,
    ReleaseKind.OMO,
)
NOTICE_KINDS = (ReleaseKind.GSEC_BUYBACK, ReleaseKind.GSEC_SWITCH, ReleaseKind.RBI_SURPLUS, ReleaseKind.OMO)


def months(start: date, end: date) -> list[date]:
    """First day of each month from `start` to `end`, newest first."""
    found: list[date] = []
    current = date(end.year, end.month, 1)
    first = date(start.year, start.month, 1)
    while current >= first:
        found.append(current)
        current = date(current.year - 1, 12, 1) if current.month == 1 else date(current.year, current.month - 1, 1)
    return found


MAX_LISTING_PAGES = 20  # 50 releases a page; RBI puts out about 250 a month


def list_month(fetcher: PoliteFetcher, month: date, today: date) -> list[ListedRelease]:
    """A month's press releases from the new site's list, from NEW_SITE_FROM on. Months before it were read
    on the old site, which is gone, so they list nothing."""
    if (month.year, month.month) < (NEW_SITE_FROM.year, NEW_SITE_FROM.month):
        return []
    recent = (today.year * 12 + today.month) - (month.year * 12 + month.month) <= 1
    max_age = LIST_MAX_AGE_S if recent else None
    found: list[ListedRelease] = []
    for page in range(1, MAX_LISTING_PAGES + 1):
        items, pages = parse_listing_items(api_text(fetcher, listing_url(month, page), max_age))
        found += items
        if not items or page >= pages:
            break
    return [r for r in found if r.listed_on is None or r.listed_on >= NEW_SITE_FROM]


def release_url(listed: ListedRelease) -> str:
    """Where a release's text is read: the new site's content API, or the old site's page."""
    return release_api_url(listed.slug) if listed.slug else press_release_url(listed.prid)


def read_release(fetcher: PoliteFetcher, store: Store, listed: ListedRelease) -> bool:
    url = release_url(listed)
    html = release_text(api_text(fetcher, url, None) if listed.slug else fetcher.get(url).text())
    kind = listed.kind
    try:
        if kind is ReleaseKind.MONEY_MARKET_OPERATIONS:
            store.save_mmo([(listed.prid, parse_mmo(html))])
            return True
        released_on = parse_release(html).released_on or listed.listed_on
        if kind is ReleaseKind.TBILL_CALENDAR:
            items = parse_tbill_calendar(html)
        elif kind is ReleaseKind.DATED_SECURITIES_CALENDAR:
            items = parse_gsec_calendar(html)
        elif kind is ReleaseKind.FX_SWAP:
            swap = parse_fx_swap(html)
            items = [swap] if swap is not None else []
        elif kind in NOTICE_KINDS:
            notice = parse_notice(html)
            items = [notice] if notice is not None else []
        else:
            return False
        if items:
            store.save_release_items(kind.value, listed.prid, released_on, items)
        return bool(items)
    except NotMoneyMarketOperations:
        return False


def crawl(
    fetcher: PoliteFetcher,
    store: Store,
    start: date,
    end: date,
    today: date,
    max_releases: int,
    kinds: tuple[ReleaseKind, ...] = READ_KINDS,
) -> Counter:
    counts: Counter = Counter()
    rows = store.seen_rows()
    seen = {row["prid"] for row in rows if row["ok"]}
    failed = {row["prid"] for row in rows if not row["ok"]}
    # December 31, 2026 releases already read on the old site, under their old prids, are not read again.
    old_site = {(row["kind"], row["title"]) for row in rows if row["ok"] and row["prid"] < NEW_SITE_IDS}
    for month in months(start, end):
        if counts["fetched"] >= max_releases:
            counts["months_left"] += 1
            continue
        if counts["rejected"]:
            counts["months_left"] += 1
            continue
        try:
            listed = [r for r in list_month(fetcher, month, today) if r.kind in kinds]
        except RbiRefused:
            counts["rejected"] += 1
            continue
        counts["months"] += 1
        for release in listed:
            if counts["rejected"]:
                counts["releases_left"] += 1
                continue
            kind = release.kind.value if release.kind else ""
            if release.prid in seen or (_before_move(release) and (kind, release.title) in old_site):
                continue
            if release.prid in failed and fetcher.latest(release_url(release)) is not None:
                # Read again from the kept copy, outside the fetch budget, so a parser fix picks it up.
                try:
                    ok = read_release(fetcher, store, release)
                except RbiRefused:
                    counts["rejected"] += 1
                    continue
                store.mark_seen(release.prid, kind, release.title, ok, release.slug)
                seen.add(release.prid)
                counts[f"{kind}_{'ok' if ok else 'unparsed'}_again"] += 1
                continue
            if counts["fetched"] >= max_releases:
                counts["releases_left"] += 1
                continue
            try:
                ok = read_release(fetcher, store, release)
            except RbiRefused:
                counts["rejected"] += 1
                continue
            store.mark_seen(release.prid, kind, release.title, ok, release.slug)
            seen.add(release.prid)
            counts["fetched"] += 1
            counts[f"{kind}_{'ok' if ok else 'unparsed'}"] += 1
    return counts


def _before_move(release: ListedRelease) -> bool:
    """Listed on the new site but put out before January 1, 2027, when the old site was still read."""
    return release.listed_on is not None and release.listed_on < date(2027, 1, 1)


REJECTED = "<title>Request Rejected</title>"  # RBI's firewall page, sent instead of the page asked for


def rejected(html: str) -> bool:
    """RBI's firewall turned the request away, so nothing is known about the page."""
    return REJECTED in html[:500]


class RbiRefused(Exception):
    """RBI's firewall refused a request, or the site answered with something that is not its content API:
    the run stops reading that kind of page and tries again next time."""


def api_text(fetcher: PoliteFetcher, url: str, max_age_s: float | None) -> str:
    """An answer from the new site's content API. A kept firewall page is asked for again; a new one, or an
    answer that is not JSON (the site changed), raises RbiRefused rather than being read as empty."""
    kept = fetcher.latest(url)
    if kept is not None and rejected(kept.text()):
        max_age_s = 0.0
    text = fetcher.get(url, max_age_s=max_age_s).text()
    if rejected(text) or not text.lstrip().startswith("{"):
        raise RbiRefused(url)
    return text


# The three WSS tables read: the forecast's two (RBI's balance sheet, reserve money) and the money stock.
WSS_TITLES = re.compile(r"liabilities and assets|reserve money\s*:?\s*components|money stock\s*:?\s*components", re.I)


def read_wss_table(fetcher: PoliteFetcher, store: Store, table: ListedWssTable) -> str:
    """Fetch one WSS table from the new site and keep what it holds. Returns what it held, or "rejected"
    when RBI's firewall turned the request away (then nothing is kept, and it is asked for again)."""
    try:
        text = api_text(fetcher, wss_table_api_url(table.slug), None)
    except RbiRefused:
        return "rejected"
    return save_wss(store, wss_table_text(text), table.nid)


def save_wss(store: Store, html: str, page_id: int) -> str:
    """Keep a WSS table's figures: the full money table, and the forecast's own records of the first two."""
    money = save_money_table(store, html, page_id)
    for kind, parse in (("wss_rbi_balance", parse_rbi_balance_sheet), ("wss_reserve_money", parse_reserve_money)):
        try:
            store.save_dated(kind, parse(html), page_id)
            return kind
        except NotWssTable:
            continue
    return "table" if money or "crore" in html.lower() else "empty"


def save_money_table(store: Store, html: str, page_id: int) -> bool:
    """Keep the page's full table when it is one the Money map page uses."""
    try:
        store.save_money_table(parse_money_table(html), page_id)
        return True
    except NotWssTable:
        return False


FEW_TABLES = 20  # fewer fortnights of money stock than this: read them from the kept pages


def fill_money_tables(fetcher: PoliteFetcher, store: Store) -> int:
    """Read the money tables from WSS pages already kept, with no request to RBI. Returns tables read.
    The forecast's own WSS records are left as they are."""
    read, slugs = 0, store.wss_slugs()
    for page_id, kind in sorted(store.wss_pages().items()):
        url = wss_table_api_url(slugs[page_id]) if page_id in slugs else wss_page_url(page_id)
        kept = fetcher.latest(url) if kind != "empty" else None
        if kept is not None:
            read += save_money_table(store, wss_table_text(kept.text()), page_id)
    return read


WSS_BACK_MONTHS_EMPTY = 3  # going back, stop after this many months in a row with none of the three tables


def list_wss_tables(fetcher: PoliteFetcher, month: date, max_age_s: float | None) -> list[ListedWssTable]:
    """The month's WSS tables that are read here, from the new site's list, newest first."""
    found: list[ListedWssTable] = []
    for page in range(1, MAX_LISTING_PAGES + 1):
        items, pages = parse_wss_listing(api_text(fetcher, wss_listing_url(month, page), max_age_s))
        found += [t for t in items if WSS_TITLES.search(t.title)]
        if not items or page >= pages:
            break
    return found


def crawl_wss(fetcher: PoliteFetcher, store: Store, max_pages: int, today: date, oldest: date | None = None) -> Counter:
    """WSS tables from the new site's monthly lists. With no `oldest`: this month and last, read again
    after six hours since RBI adds to them. With `oldest`: from the earliest month held,
    back towards `oldest`, a few tables a run. Tables already read are skipped; a run stops at `max_pages`
    tables, or at the first request RBI's firewall turns away, and resumes next run. Going back, the month it
    stopped in is listed again, and its tables not yet read are read."""
    counts: Counter = Counter()
    seen, new, slugs = store.wss_pages(), {}, {}
    if oldest is None:
        last = date(today.year, today.month, 1) - timedelta(days=1)
        todo, max_age = months(last, today), LIST_MAX_AGE_S
    else:
        # From the month of the latest of the three tables' earliest dates, so all three go back together.
        starts = [min(t.as_on for t in found) for k in (BALANCE, RESERVE, STOCK) if (found := store.money_tables(k))]
        start = max(starts) if starts else today
        todo, max_age = (months(oldest, start) if start >= oldest else []), None
    empty_months = 0
    for month in todo:
        if counts["fetched"] >= max_pages or counts["rejected"] or empty_months >= WSS_BACK_MONTHS_EMPTY:
            counts["months_left"] += 1
            continue
        try:
            tables = list_wss_tables(fetcher, month, max_age)
        except RbiRefused:
            counts["rejected"] += 1
            continue
        counts["months"] += 1
        empty_months = empty_months + 1 if oldest is not None and not tables else 0
        for table in tables:
            if table.nid in seen or counts["rejected"]:
                continue
            if counts["fetched"] >= max_pages:
                counts["left"] += 1
                continue
            kind = read_wss_table(fetcher, store, table)
            counts["fetched"] += 1
            counts[kind] += 1
            if kind != "rejected":
                new[table.nid], slugs[table.nid] = kind, table.slug
    store.mark_wss_pages(new, slugs)
    return counts


# Each month's forward book table sits about 64 to 68 Bulletin page ids after the month before.
# Ids are tried nearest the usual gap first.
FORWARD_GAPS = tuple(sorted(range(55, 81), key=lambda gap: abs(gap - 66)))
FORWARD_LAG_DAYS = 31 + 56  # a month's table appears about eight weeks after the month ends


def read_bulletin_page(fetcher: PoliteFetcher, store: Store, page_id: int, max_age_s: float | None = None) -> str:
    html = fetcher.get(bulletin_page_url(page_id), max_age_s=max_age_s).text()
    try:
        store.save_dated("forward_book", parse_forward_book(html), page_id)
        return "forward_book"
    except NotForwardBook:
        return "other"


def crawl_forwards(fetcher: PoliteFetcher, store: Store, max_pages: int, oldest: date, today: date) -> Counter:
    """Find RBI's monthly forward book table (Bulletin table 4A): the next month's table once it is
    due, then earlier months back to `oldest`. Stops at `max_pages` and resumes next run."""
    counts: Counter = Counter()
    seen = store.bulletin_pages()
    new: dict[int, str] = {}
    pages = store.forward_book_pages()

    def probe(base: int, step: int, max_age_s: float | None) -> int | None:
        for gap in FORWARD_GAPS:
            page_id = base + step * gap
            if page_id <= 0 or page_id in seen or page_id in new:
                continue
            if counts["fetched"] >= max_pages:
                return None
            kind = read_bulletin_page(fetcher, store, page_id, max_age_s)
            new[page_id] = kind
            counts["fetched"] += 1
            counts[kind] += 1
            if kind == "forward_book":
                return page_id
        return None

    if not pages and FORWARD_BOOK_KNOWN_ID not in seen:
        new[FORWARD_BOOK_KNOWN_ID] = read_bulletin_page(fetcher, store, FORWARD_BOOK_KNOWN_ID)
        counts["fetched"] += 1
        counts[new[FORWARD_BOOK_KNOWN_ID]] += 1
        pages = store.forward_book_pages()
    if pages:
        newest = max(pages)
        if today > pages[newest] + timedelta(days=FORWARD_LAG_DAYS):
            before = dict(new)
            if probe(newest, 1, DAY_S) is None:
                # The next table may not be out yet: forget these ids so a later run tries them again.
                new = before
                counts["next_not_found"] += 1
        pages = store.forward_book_pages()
        while counts["fetched"] < max_pages and pages[min(pages)] > oldest:
            if probe(min(pages), -1, None) is None:
                if counts["fetched"] < max_pages:
                    counts["gap"] += 1  # no table within the usual gap: stop going back
                break
            pages = store.forward_book_pages()
    store.mark_bulletin_pages(new)
    return counts


SDDS_DUE_DAYS = 62  # the next month's template is out about a month after that month ends
SDDS_NEXT_IDS = 3  # calendar ids tried after the known one when a template is due and not found


def crawl_reserves_template(fetcher: PoliteFetcher, store: Store, today: date, max_pages: int = 6) -> Counter:
    """RBI's monthly reserves template (SDDS), for its net forward buckets. Reads the year's release
    calendar (at most once in 6 hours) and fetches each listed template not kept yet, newest first,
    trying at most `max_pages`. Pages that will not load are counted, not fatal: the Bulletin's
    forward book is the backup."""
    counts: Counter = Counter()
    kept = store.template_pages()
    newest = max((b.as_on for b in store.template_books()), default=None)
    for i, sdds_id in enumerate(range(SDDS_CALENDAR_KNOWN_ID, SDDS_CALENDAR_KNOWN_ID + SDDS_NEXT_IDS + 1)):
        if i and newest is not None and today <= newest + timedelta(days=SDDS_DUE_DAYS):
            break  # nothing due: the known calendar is enough
        try:
            listed = parse_release_calendar(fetcher.get(sdds_calendar_url(sdds_id), max_age_s=LIST_MAX_AGE_S).text())
        except FetchError:
            counts["calendar_missing"] += 1
            continue
        for release in reversed(listed):
            if release.page in kept or counts["fetched"] + counts["missing"] >= max_pages:
                continue
            try:  # a page fetched before comes from its kept copy, with no request to RBI
                html = fetcher.get(sdds_template_url(release.page)).text()
            except FetchError:
                counts["missing"] += 1
                continue
            counts["fetched"] += 1
            try:
                book = parse_reserves_template(html, release.released_on)
            except NotReservesTemplate:
                counts["unparsed"] += 1
                continue
            store.save_template_book(book, release.page)
            kept.add(release.page)
            newest = max(newest or book.as_on, book.as_on)
            counts["ok"] += 1
    return counts


IMF_LAG_DAYS = 31  # RBI's template is out about a month after the month it covers


def crawl_imf_forward_book(fetcher: PoliteFetcher, store: Store, today: date) -> Counter:
    """RBI's forward book from the IMF's copy of the reserves template, read from the IMF's data API at
    most once in 6 hours. The IMF revises past months, so every month it gives is saved again. A month's
    release date is the one an RBI page gave (template, then Bulletin), else the date kept before, else
    its month end plus IMF_LAG_DAYS (no later than today), marked as estimated."""
    counts: Counter = Counter()
    try:
        text = fetcher.get(IMF_FORWARD_URL, max_age_s=LIST_MAX_AGE_S).text()
    except FetchError:
        counts["missing"] += 1
        return counts
    try:
        books = parse_imf_forwards(text)
    except NotImfData:
        counts["unparsed"] += 1
        return counts
    known: dict[date, date] = {}
    for book in [*store.forward_books(), *store.template_books()]:  # the template's date wins where both
        if book.released_on is not None:
            known[book.as_on] = book.released_on
    kept = {
        date.fromisoformat(r["as_on"]): (date.fromisoformat(r["released_on"]), bool(r.get("released_on_estimated")))
        for r in store.imf_rows()
        if r.get("released_on")
    }
    rows = []
    for book in books:
        if book.as_on in known:
            released, estimated = known[book.as_on], False
        elif book.as_on in kept:
            released, estimated = kept[book.as_on]
        else:
            released, estimated = min(today, book.as_on + timedelta(days=IMF_LAG_DAYS)), True
        rows.append((replace(book, released_on=released), estimated))
    counts["new"] = store.save_imf_books(rows)
    counts["months"] = len(rows)
    return counts


def reparse(fetcher: PoliteFetcher, store: Store) -> Counter:
    """Parse every stored release again from its kept copy, after a parser fix. Fetches nothing new."""
    counts: Counter = Counter()
    for row in store.seen_rows():
        kind = ReleaseKind(row["kind"]) if row["kind"] else None
        listed = ListedRelease(int(row["prid"]), row["title"], None, kind, row.get("slug") or "")
        if kind not in READ_KINDS or fetcher.latest(release_url(listed)) is None:
            continue
        ok = read_release(fetcher, store, listed)
        store.mark_seen(listed.prid, row["kind"], row["title"], ok, listed.slug)
        counts[f"{row['kind']}_{'ok' if ok else 'unparsed'}"] += 1
    return counts


def years_back(today: date, years: int) -> date:
    """First day of the month `years` years before `today`."""
    return date(today.year - years, today.month, 1)


def crawl_recent_first(
    fetcher: PoliteFetcher,
    store: Store,
    oldest: date,
    end: date,
    today: date,
    recent_years: int,
    max_releases: int,
    max_wss_pages: int,
    backfill_releases: int,
    backfill_wss_pages: int,
) -> Counter:
    """Read the last `recent_years` first. Once they are complete, go back towards `oldest` a few
    pages a run, so older years are added slowly and the daily job stays short."""
    recent = max(years_back(today, recent_years), oldest)
    counts = crawl(fetcher, store, recent, end, today, max_releases)
    if counts["releases_left"] == 0 and counts["months_left"] == 0 and backfill_releases and recent > oldest:
        before = date(recent.year - 1, 12, 1) if recent.month == 1 else date(recent.year, recent.month - 1, 1)
        older = crawl(fetcher, store, oldest, before, today, backfill_releases)
        counts.update({f"backfill_{k}": v for k, v in older.items()})
    if max_wss_pages:
        counts.update({f"wss_{k}": v for k, v in crawl_wss(fetcher, store, max_wss_pages, today).items()})
        if backfill_wss_pages:
            older = crawl_wss(fetcher, store, backfill_wss_pages, today, oldest=oldest)
            counts.update({f"backfill_wss_{k}": v for k, v in older.items()})
    return counts


TOTAL_TOLERANCE = 1.0  # ₹ crore: rows must add up to the page's own total


def crawl_outstanding(fetcher: PoliteFetcher, store: Store) -> Counter:
    """RBI's monthly list of Government securities outstanding: maturity dates and amounts.

    Read at most once a day. A list whose rows do not add up to the page's total is kept but counted,
    so the data job's log shows it.
    """
    counts: Counter = Counter()
    try:
        text = api_text(fetcher, GSEC_OUTSTANDING_URL, DAY_S)
    except RbiRefused:
        counts["rejected"] += 1
        return counts
    try:
        found = parse_outstanding(static_page_text(text))
    except NotOutstandingList:
        counts["unparsed"] += 1
        return counts
    store.save_outstanding(found)
    counts["securities"] = len(found.securities)
    if found.total is not None and abs(sum(s.amount for s in found.securities) - found.total) > TOTAL_TOLERANCE:
        counts["total_mismatch"] += 1
    return counts


CGA_RECHECK_MONTHS = 2  # CGA revises the latest months, so these are read again after a week
WEEK_S = 7 * DAY_S
CGA_MAX_MISSING = 3  # stop after this many pages that would not load, so a CGA outage costs little time


def crawl_cga(fetcher: PoliteFetcher, store: Store, max_pages: int, oldest: date, today: date) -> Counter:
    """CGA's monthly accounts, newest first. A month is published about a month after it ends, so
    the newest month tried is the one before last. Missing pages are counted, not fatal."""
    counts: Counter = Counter()
    kept = store.cga_months()
    latest = date(today.year, today.month, 1) - timedelta(days=1)
    latest = date(latest.year, latest.month, 1) - timedelta(days=1)  # the month before last, last day
    for i, month in enumerate(months(oldest, latest)):
        if counts["fetched"] >= max_pages or counts["missing"] >= CGA_MAX_MISSING:
            break
        end = (date(month.year + (month.month == 12), month.month % 12 + 1, 1) - timedelta(days=1)).isoformat()
        recheck = i < CGA_RECHECK_MONTHS
        if end in kept and not recheck:
            continue
        url = cga_accounts_url(month)
        try:
            html = fetcher.get(url, max_age_s=WEEK_S if recheck else None).text()
        except FetchError:
            counts["missing"] += 1
            continue
        counts["fetched"] += 1
        try:
            store.save_cga(parse_cga_accounts(html))
            counts["ok"] += 1
        except NotCgaAccounts:
            counts["unparsed"] += 1
    return counts


def _month(text: str) -> date:
    year, month = text.split("-")
    return date(int(year), int(month), 1)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--from", dest="start", default="2016-04", help="oldest month to go back to, YYYY-MM")
    parser.add_argument("--recent-years", type=int, default=3, help="years read first, before older ones")
    parser.add_argument("--backfill-releases", type=int, default=0, help="older releases to fetch per run")
    parser.add_argument("--backfill-wss-pages", type=int, default=0, help="older WSS pages to fetch per run")
    parser.add_argument("--to", dest="end", default=None, help="last month, YYYY-MM (default: this month)")
    parser.add_argument("--max-releases", type=int, default=300, help="most releases to fetch in this run")
    parser.add_argument("--max-wss-pages", type=int, default=0, help="most WSS pages to fetch in this run")
    parser.add_argument("--reserves-template", action="store_true", help="read RBI's SDDS reserves template")
    parser.add_argument("--imf-forward-book", action="store_true", help="read the IMF's copy of the template")
    parser.add_argument("--max-bulletin-pages", type=int, default=0, help="most Bulletin pages to probe")
    parser.add_argument("--max-cga-pages", type=int, default=0, help="most CGA monthly accounts pages to fetch")
    parser.add_argument("--interval", type=float, default=2.5, help="least seconds between two requests to RBI")
    parser.add_argument(
        "--only",
        default="",
        help="kinds to read, comma separated (such as omo,gsec_switch): every month from --from, and nothing else",
    )
    parser.add_argument("--skip-outstanding", action="store_true", help="don't read the G-sec outstanding list")
    parser.add_argument("--reparse", action="store_true", help="parse kept copies again; fetch nothing")
    args = parser.parse_args(argv)
    today = date.today()
    end = _month(args.end) if args.end else today
    fetcher = PoliteFetcher(HttpBackend(), args.data / "raw", min_interval_s=max(args.interval, 2.5))
    store = Store(args.data)
    if args.reparse:
        counts = reparse(fetcher, store)
        counts["money_tables"] = fill_money_tables(fetcher, store)
    elif args.only:
        kinds = tuple(ReleaseKind(k.strip()) for k in args.only.split(","))
        counts = crawl(fetcher, store, _month(args.start), end, today, args.max_releases, kinds)
    else:
        counts = crawl_recent_first(
            fetcher,
            store,
            _month(args.start),
            end,
            today,
            args.recent_years,
            args.max_releases,
            args.max_wss_pages,
            args.backfill_releases,
            args.backfill_wss_pages,
        )
        if len(store.money_tables(STOCK)) < FEW_TABLES:  # added after most pages were read: use the kept pages
            counts["money_tables"] = fill_money_tables(fetcher, store)
        if not args.skip_outstanding:
            outstanding = crawl_outstanding(fetcher, store)
            counts.update({f"outstanding_{k}": v for k, v in outstanding.items()})
        if args.max_cga_pages:
            cga = crawl_cga(fetcher, store, args.max_cga_pages, _month(args.start), today)
            counts.update({f"cga_{k}": v for k, v in cga.items()})
        if args.reserves_template:
            template = crawl_reserves_template(fetcher, store, today)
            counts.update({f"sdds_{k}": v for k, v in template.items()})
        if args.imf_forward_book:
            imf = crawl_imf_forward_book(fetcher, store, today)
            counts.update({f"imf_{k}": v for k, v in imf.items()})
        if args.max_bulletin_pages:
            forwards = crawl_forwards(fetcher, store, args.max_bulletin_pages, _month(args.start), today)
            counts.update({f"bulletin_{k}": v for k, v in forwards.items()})
    for key in sorted(counts):
        print(f"{key}: {counts[key]}")
    # For finish.py's health check: what this run read, refused and could not parse.
    (args.data / "crawl_counts.json").write_text(json.dumps(dict(sorted(counts.items())), indent=1) + "\n", "utf-8")


if __name__ == "__main__":
    main()
