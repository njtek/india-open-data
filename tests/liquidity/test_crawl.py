from datetime import date

from indiaopendata.liquidity.crawl import crawl, crawl_recent_first, months, reparse
from indiaopendata.liquidity.fetch import PoliteFetcher
from indiaopendata.liquidity.sources import ReleaseKind, listing_url, release_api_url
from indiaopendata.liquidity.store import Store


class FakeBackend:
    def __init__(self, pages: dict[str, str]) -> None:
        self.pages = pages
        self.calls: list[tuple[str, bool]] = []

    def get(self, url: str, timeout_s: float, form: dict[str, str] | None = None) -> str:
        self.calls.append((url, form is not None))
        return self.pages[url]


def _fetcher(tmp_path, backend):
    return PoliteFetcher(backend, tmp_path / "raw", min_interval_s=0, sleep=lambda s: None)


MMO = "press-releases/money-market-operations-december-31-2026-645759"
BROKEN = "press-releases/money-market-operations-december-31-2026-645760"
TBILLS = "press-releases/calendar-auction-government-india-treasury-bills-645787"
JAN, TODAY = date(2027, 1, 1), date(2027, 1, 20)


def _pages(fixture_html):
    mmo = fixture_html("mmo_2026_12_31.json")
    return {
        listing_url(JAN, 1): fixture_html("press_release_list_2027_01.json"),
        listing_url(date(2026, 12, 1), 1): fixture_html("press_release_list_2026_12.json"),
        release_api_url(MMO): mmo,
        release_api_url(BROKEN): mmo.replace("December 31, 2026", "x"),
        release_api_url(TBILLS): fixture_html("tbill_calendar_q4fy27.json"),
    }


def _releases(calls):
    return [url for url, _ in calls if "/press-releases/" in url]


def test_months_newest_first():
    assert months(date(2025, 11, 5), date(2026, 2, 1)) == [
        date(2026, 2, 1),
        date(2026, 1, 1),
        date(2025, 12, 1),
        date(2025, 11, 1),
    ]


def test_crawl_reads_known_kinds_once(tmp_path, fixture_html):
    backend = FakeBackend(_pages(fixture_html))
    store = Store(tmp_path)
    counts = crawl(_fetcher(tmp_path, backend), store, JAN, JAN, TODAY, 10)
    assert counts["mmo_ok"] == 1
    assert counts["mmo_unparsed"] == 1
    assert counts["tbill_calendar_ok"] == 1
    [mmo] = store.mmo()
    assert (mmo.as_on, mmo.net_liquidity_injected, len(mmo.operations)) == (date(2026, 12, 31), 150960.72, 4)
    assert len(store.tbill_auctions()) == 36
    assert store.seen_rows()[0]["slug"]  # kept, so a kept copy can be read again
    calls = len(backend.calls)
    crawl(_fetcher(tmp_path, backend), store, JAN, JAN, TODAY, 10)
    assert _releases(backend.calls[calls:]) == []


def test_months_before_the_move_list_nothing_and_old_site_reads_are_not_repeated(tmp_path, fixture_html):
    backend = FakeBackend(_pages(fixture_html))
    store = Store(tmp_path)
    store.mark_seen(64289, "mmo", "Money Market Operations as on December 30, 2026", True)  # read on the old site
    counts = crawl(_fetcher(tmp_path, backend), store, date(2026, 11, 1), date(2026, 12, 1), TODAY, 10)
    assert counts["fetched"] == 0
    assert [url for url, _ in backend.calls] == [listing_url(date(2026, 12, 1), 1)]


def test_budget_stops_the_run(tmp_path, fixture_html):
    backend = FakeBackend(_pages(fixture_html))
    counts = crawl(_fetcher(tmp_path, backend), Store(tmp_path), JAN, JAN, TODAY, 1)
    assert counts["fetched"] == 1
    assert counts["releases_left"] == 2


def test_reparse_uses_kept_copies(tmp_path, fixture_html):
    backend = FakeBackend(_pages(fixture_html))
    store = Store(tmp_path)
    crawl(_fetcher(tmp_path, backend), store, JAN, JAN, TODAY, 10)
    calls = len(backend.calls)
    counts = reparse(_fetcher(tmp_path, backend), store)
    assert counts["mmo_ok"] == 1
    assert len(backend.calls) == calls


ISSUES = "publications/weekly-statistical-supplement/monthly-issues/weekly-statistical-supplement-"
WSS_DEC = ISSUES + "december-18-2026-18-december-2026/"
WSS_MAR = ISSUES + "march-31-2023-31-march-2023-409356/"
EMPTY_LIST = '{"items": [], "pagination": {"page": 1, "total_pages": 0}}'


def _wss_pages(fixture_html):
    from indiaopendata.liquidity.sources import wss_listing_url, wss_table_api_url

    pages = {
        wss_listing_url(date(2027, 1, 1), 1): EMPTY_LIST,
        wss_listing_url(date(2026, 12, 1), 1): fixture_html("wss_list_2026_12.json"),
        wss_listing_url(date(2023, 4, 1), 1): EMPTY_LIST,
        wss_listing_url(date(2023, 3, 1), 1): fixture_html("wss_list_2023_03.json"),
    }
    names = ("liabilities-and-assets", "money-stock", "reserve-money")
    for prefix, day, ids in (
        (WSS_DEC, "2026_12", (644946, 644939, 644937)),
        (WSS_MAR, "2023_03", (409357, 409362, 409363)),
    ):
        when = "18-december-2026" if day == "2026_12" else "31-march-2023"
        for name, nid in zip(names, ids, strict=True):
            table = ("reserve-bank-india-" if name == "liabilities-and-assets" else "") + name
            table += "" if name == "liabilities-and-assets" else "-components-and-sources"
            slug = f"{prefix}{table}-{when}-{nid}"
            pages[wss_table_api_url(slug)] = fixture_html(f"wss_api_{day}_{name}.json")
    return pages


def test_wss_tables_come_from_the_new_site_list(tmp_path, fixture_html):
    from indiaopendata.liquidity.crawl import crawl_wss, fill_money_tables
    from indiaopendata.liquidity.parse.money_map import BALANCE, STOCK

    backend, store = FakeBackend(_wss_pages(fixture_html)), Store(tmp_path)
    counts = crawl_wss(_fetcher(tmp_path, backend), store, max_pages=10, today=date(2027, 1, 2))
    assert (counts["fetched"], counts["wss_rbi_balance"], counts["wss_reserve_money"], counts["table"]) == (3, 1, 1, 1)
    assert [t.as_on for t in store.money_tables(STOCK)] == [date(2026, 11, 30)]
    assert [t.as_on for t in store.money_tables(BALANCE)] == [date(2026, 12, 11)]
    assert len(store.wss_slugs()) == 3  # so the kept copies can be read again
    for table in (BALANCE, STOCK):
        (tmp_path / "parsed" / f"money_{table}.jsonl").unlink()
    assert fill_money_tables(_fetcher(tmp_path, backend), store) == 3
    calls = len(backend.calls)
    assert crawl_wss(_fetcher(tmp_path, backend), store, max_pages=10, today=date(2027, 1, 2))["fetched"] == 0
    assert not [url for url, _ in backend.calls[calls:] if "/monthly-issues/" in url and "listing" not in url]


def test_wss_backfill_goes_back_to_march_2023(tmp_path, fixture_html):
    from indiaopendata.liquidity.crawl import crawl_wss
    from indiaopendata.liquidity.parse.money_map import BALANCE, RESERVE

    store = Store(tmp_path)
    fetcher = _fetcher(tmp_path, FakeBackend(_wss_pages(fixture_html)))
    counts = crawl_wss(fetcher, store, max_pages=10, today=date(2023, 4, 10), oldest=date(2023, 3, 1))
    assert counts["fetched"] == 3
    [sheet] = store.money_tables(BALANCE)
    assert (sheet.as_on, sheet.year_ago_on) == (date(2023, 3, 24), date(2022, 3, 25))
    [reserve] = store.money_tables(RESERVE)
    assert reserve.year_end_on == date(2022, 3, 31)  # where FY23 starts


def test_wss_tables_rbi_turned_away_are_not_marked_and_are_read_again(tmp_path, fixture_html):
    from indiaopendata.liquidity.crawl import crawl_wss

    wall = "<html><head><title>Request Rejected</title></head><body>no</body></html>"
    pages = {url: (text if "listing" in url else wall) for url, text in _wss_pages(fixture_html).items()}
    store = Store(tmp_path)
    counts = crawl_wss(_fetcher(tmp_path, FakeBackend(pages)), store, max_pages=10, today=date(2027, 1, 2))
    assert (counts["rejected"], counts["fetched"]) == (1, 1)  # stops at the first
    assert store.wss_pages() == {}
    counts = crawl_wss(
        _fetcher(tmp_path, FakeBackend(_wss_pages(fixture_html))), store, max_pages=10, today=date(2027, 1, 2)
    )
    assert counts["fetched"] == 3 and len(store.wss_pages()) == 3


def test_recent_years_come_first_then_older_ones_slowly(tmp_path, fixture_html):
    backend = FakeBackend(_pages(fixture_html))
    store = Store(tmp_path)
    store.mark_seen(64289, "mmo", "Money Market Operations as on December 30, 2026", True)  # read on the old site
    args = (date(2026, 6, 1), date(2027, 1, 1), TODAY, 0)
    # Budget runs out inside the recent window: nothing older is read.
    counts = crawl_recent_first(_fetcher(tmp_path, backend), store, *args, 1, 0, 5, 0)
    assert counts["releases_left"] == 2
    assert not any(key.startswith("backfill") for key in counts)
    # Recent window complete: the run goes back towards the oldest month.
    counts = crawl_recent_first(_fetcher(tmp_path, backend), store, *args, 10, 0, 5, 0)
    assert counts["releases_left"] == 0
    assert counts["backfill_months"] == 7


def test_unparsed_releases_are_read_again_from_the_kept_copy(tmp_path, fixture_html):
    backend = FakeBackend(_pages(fixture_html))
    store = Store(tmp_path)
    crawl(_fetcher(tmp_path, backend), store, JAN, JAN, TODAY, 10)
    calls = len(backend.calls)
    counts = crawl(_fetcher(tmp_path, backend), store, JAN, JAN, TODAY, 10)
    assert counts["mmo_unparsed_again"] == 1
    assert counts["fetched"] == 0
    assert _releases(backend.calls[calls:]) == []


def test_cga_crawl_stops_after_missing_pages(tmp_path):
    from datetime import date

    from indiaopendata.liquidity.crawl import crawl_cga
    from indiaopendata.liquidity.fetch import PoliteFetcher
    from indiaopendata.liquidity.store import Store

    class Down:
        calls = 0

        def get(self, url, timeout_s, form=None):
            Down.calls += 1
            raise OSError("offline")

    fetcher = PoliteFetcher(Down(), tmp_path / "raw", min_interval_s=0, retries=1, sleep=lambda s: None)
    counts = crawl_cga(fetcher, Store(tmp_path), 24, date(2016, 4, 1), date(2026, 12, 21))
    assert counts["missing"] == 3 and counts["fetched"] == 0
    assert Down.calls == 3


def test_only_named_kinds_are_fetched(tmp_path, fixture_html):
    backend = FakeBackend(_pages(fixture_html))
    kinds = (ReleaseKind.TBILL_CALENDAR,)
    counts = crawl(_fetcher(tmp_path, backend), Store(tmp_path), JAN, JAN, TODAY, 10, kinds)
    assert counts["fetched"] == 1 and counts["tbill_calendar_ok"] == 1
    assert _releases(backend.calls) == [release_api_url(TBILLS)]
