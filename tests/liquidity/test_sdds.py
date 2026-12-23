from dataclasses import replace
from datetime import date

import pytest

from indiaopendata.liquidity.crawl import crawl_reserves_template
from indiaopendata.liquidity.fetch import PoliteFetcher
from indiaopendata.liquidity.parse.sdds import NotReservesTemplate, parse_release_calendar, parse_reserves_template
from indiaopendata.liquidity.sources import SDDS_CALENDAR_KNOWN_ID, sdds_calendar_url, sdds_template_url
from indiaopendata.liquidity.store import Store


def test_calendar_lists_released_months_with_their_dates(fixture_html):
    listed = parse_release_calendar(fixture_html("sdds_reserves_calendar_2026_27.html"))
    assert [r.as_on for r in listed][-2:] == [date(2026, 9, 30), date(2026, 10, 31)]
    newest = listed[-1]
    assert newest.released_on == date(2026, 11, 30)
    assert newest.page == "IMF30112026.html"
    # The page name does not always spell the release date: September's template came out on Oct 30.
    assert listed[-2].released_on == date(2026, 10, 30) and listed[-2].page == "IMF31102026.html"
    assert all(r.as_on < date(2026, 11, 30) for r in listed)  # months not yet out are left out


def test_template_gives_net_forwards_by_bucket(fixture_html):
    book = parse_reserves_template(fixture_html("sdds_reserves_2026_10_31.html"), date(2026, 11, 30))
    assert book.as_on == date(2026, 10, 31)
    assert book.released_on == date(2026, 11, 30)
    # Short plus long: -18,725 + 2,286, -8,875 + 3,527 and -21,914 + 10,953 (US$ million).
    assert (book.up_to_1m, book.m1_to_3m, book.m3_to_1y) == (-16439.0, -5348.0, -10961.0)
    assert book.over_1y == -198633.0  # memo item 1(f), forwards with more than a year to run


def test_other_pages_are_refused():
    with pytest.raises(NotReservesTemplate):
        parse_reserves_template("<html><body><table><tr><td>October 2026</td></tr></table></body></html>", date.today())


def test_template_page_names_are_checked():
    assert sdds_template_url("IMF30112026.html").endswith("pg=IMF30112026.html")
    for bad in ("../IMF30112026.html", "IMF30112026.html&x=1", "https://example.com/IMF1.html"):
        with pytest.raises(ValueError):
            sdds_template_url(bad)


class Backend:
    def __init__(self, pages: dict[str, str]) -> None:
        self.pages = pages
        self.calls: list[str] = []

    def get(self, url: str, timeout_s: float, form: dict[str, str] | None = None) -> str:
        self.calls.append(url)
        if url not in self.pages:
            raise OSError("not found")
        return self.pages[url]


def _fetcher(tmp_path, backend):
    return PoliteFetcher(backend, tmp_path / "raw", min_interval_s=0, sleep=lambda s: None, retries=1)


def test_crawl_keeps_new_templates_once(tmp_path, fixture_html):
    calendar = sdds_calendar_url(SDDS_CALENDAR_KNOWN_ID)
    template = fixture_html("sdds_reserves_2026_10_31.html")
    backend = Backend(
        {
            calendar: fixture_html("sdds_reserves_calendar_2026_27.html"),
            sdds_template_url("IMF30112026.html"): template,
            sdds_template_url("IMF31102026.html"): template.replace("October 2026", "September 2026"),
        }
    )
    store = Store(tmp_path)
    counts = crawl_reserves_template(_fetcher(tmp_path, backend), store, date(2026, 12, 23), max_pages=2)
    assert counts["ok"] == 2
    assert sorted(b.as_on for b in store.template_books()) == [date(2026, 9, 30), date(2026, 10, 31)]
    assert store.template_pages() == {"IMF30112026.html", "IMF31102026.html"}
    # Nothing is due yet, so no other calendar id is tried, and kept templates are not fetched again.
    assert not any("SDDSID=286" in url for url in backend.calls)
    before = len(backend.calls)
    again = crawl_reserves_template(_fetcher(tmp_path, backend), store, date(2026, 12, 23), max_pages=2)
    later = backend.calls[before:]
    assert again["ok"] == 0
    assert not any(url.endswith(("IMF30112026.html", "IMF31102026.html")) for url in later)
    assert again["missing"] == 2  # older months are tried next; here they do not load


def test_crawl_tries_the_next_calendar_when_a_template_is_due(tmp_path, fixture_html):
    calendar = sdds_calendar_url(SDDS_CALENDAR_KNOWN_ID)
    backend = Backend(
        {
            calendar: fixture_html("sdds_reserves_calendar_2026_27.html"),
            sdds_template_url("IMF30112026.html"): fixture_html("sdds_reserves_2026_10_31.html"),
        }
    )
    store = Store(tmp_path)
    counts = crawl_reserves_template(_fetcher(tmp_path, backend), store, date(2027, 2, 1), max_pages=1)
    assert counts["ok"] == 1
    assert counts["calendar_missing"] == 3  # ids 286 to 288 do not load here; the run goes on


def test_template_without_memo_item_has_no_over_1_year(fixture_html):
    html = fixture_html("sdds_reserves_2026_10_31.html").replace("(f) derivatives", "(g) other items")
    assert parse_reserves_template(html, date(2026, 11, 30)).over_1y is None


def test_template_kept_without_over_1_year_is_read_again(tmp_path, fixture_html):
    calendar = sdds_calendar_url(SDDS_CALENDAR_KNOWN_ID)
    page = sdds_template_url("IMF30112026.html")
    backend = Backend({calendar: fixture_html("sdds_reserves_calendar_2026_27.html"), page: ""})
    store = Store(tmp_path)
    old = parse_reserves_template(fixture_html("sdds_reserves_2026_10_31.html"), date(2026, 11, 30))
    store.save_template_book(replace(old, over_1y=None), "IMF30112026.html")
    assert store.template_pages() == set()
    backend.pages[page] = fixture_html("sdds_reserves_2026_10_31.html")
    crawl_reserves_template(_fetcher(tmp_path, backend), store, date(2026, 12, 23), max_pages=1)
    assert store.template_pages() == {"IMF30112026.html"}
    assert {b.as_on: b.over_1y for b in store.template_books()}[date(2026, 10, 31)] == -198633.0
