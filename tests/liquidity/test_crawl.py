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


def test_wss_walk_finds_tables_and_stops_past_the_newest(tmp_path, fixture_html):
    from indiaopendata.liquidity.crawl import WSS_GAP_TO_STOP, crawl_wss
    from indiaopendata.liquidity.sources import WSS_FIRST_KNOWN_ID, wss_page_url

    first = WSS_FIRST_KNOWN_ID
    pages = {wss_page_url(i): "<html><body>not yet</body></html>" for i in range(first - 5, first + 60)}
    pages[wss_page_url(first)] = fixture_html("wss_reserve_money_2026_09_26.html")
    pages[wss_page_url(first + 1)] = fixture_html("wss_rbi_balance_2026_09_04.html")
    pages[wss_page_url(first - 2)] = fixture_html("wss_rbi_balance_2026_09_04.html")
    store = Store(tmp_path)
    counts = crawl_wss(
        _fetcher(tmp_path, FakeBackend(pages)), store, max_pages=WSS_GAP_TO_STOP + 5, oldest=date(2026, 1, 1)
    )
    assert counts["wss_reserve_money"] == 1
    assert counts["wss_rbi_balance"] == 2
    assert [r.as_on for r in store.reserve_money()] == [date(2026, 9, 26)]
    seen = store.wss_pages()
    assert first + 2 not in seen  # past the newest page: tried again next run
    assert seen[first - 2] == "wss_rbi_balance"


def test_wss_pages_rbi_turned_away_are_not_marked_and_are_read_again(tmp_path, fixture_html):
    from indiaopendata.liquidity.crawl import crawl_wss
    from indiaopendata.liquidity.sources import WSS_FIRST_KNOWN_ID, wss_page_url

    first, wall = WSS_FIRST_KNOWN_ID, "<html><head><title>Request Rejected</title></head><body>no</body></html>"
    store = Store(tmp_path)
    store.mark_wss_pages({first: "wss_reserve_money", first - 1: "empty", first - 2: "empty"})
    fetcher = _fetcher(tmp_path, FakeBackend({wss_page_url(i): wall for i in range(first - 4, first + 3)}))
    for i in (first - 1, first - 2):
        fetcher.get(wss_page_url(i))  # an earlier run kept the firewall page and marked the page empty
    counts = crawl_wss(fetcher, store, max_pages=10, oldest=date(2016, 1, 1))
    assert counts["rejected"] == 2  # once going forward, once going back: each walk stops at the first
    assert counts["fetched"] == 2
    assert store.wss_pages() == {first: "wss_reserve_money", first - 1: "empty", first - 2: "empty"}
    pages = {wss_page_url(i): "<html><body>not yet</body></html>" for i in range(first - 10, first + 50)}
    pages[wss_page_url(first - 2)] = fixture_html("wss_rbi_balance_2026_09_04.html")
    counts = crawl_wss(_fetcher(tmp_path, FakeBackend(pages)), store, max_pages=45, oldest=date(2016, 1, 1))
    assert store.wss_pages()[first - 2] == "wss_rbi_balance"  # read again once RBI answers
    assert store.wss_pages()[first - 1] == "empty"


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
