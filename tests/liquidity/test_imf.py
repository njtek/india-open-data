from datetime import date

import pytest

from indiaopendata.liquidity.crawl import IMF_LAG_DAYS, crawl_imf_forward_book
from indiaopendata.liquidity.fetch import PoliteFetcher
from indiaopendata.liquidity.parse.forwards import ForwardBook
from indiaopendata.liquidity.parse.imf import NotImfData, parse_imf_forwards
from indiaopendata.liquidity.sources import IMF_FORWARD_URL
from indiaopendata.liquidity.store import Store

FIXTURE = "imf_irfcl_forwards.csv"


def test_imf_buckets_match_rbis_template(fixture_html):
    books = {b.as_on: b for b in parse_imf_forwards(fixture_html(FIXTURE))}
    assert sorted(books) == [date(2026, 9, 30), date(2026, 10, 31), date(2026, 11, 30)]
    # The same figures as RBI's own template for October (see test_sdds), short plus long, US$ million.
    october = books[date(2026, 10, 31)]
    assert (october.up_to_1m, october.m1_to_3m, october.m3_to_1y, october.over_1y) == (
        -16439.0,
        -5348.0,
        -10961.0,
        -198633.0,
    )
    november = books[date(2026, 11, 30)]
    assert (november.up_to_1m, november.m1_to_3m, november.m3_to_1y) == (-4045.0, -4915.0, -8111.0)
    assert all(b.released_on is None for b in books.values())


def test_other_answers_are_refused():
    with pytest.raises(NotImfData):
        parse_imf_forwards("<html>Request Rejected</html>")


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


def test_crawl_dates_months_from_rbis_pages_else_estimates(tmp_path, fixture_html):
    store = Store(tmp_path)
    store.save_template_book(
        ForwardBook(date(2026, 10, 31), date(2026, 11, 30), 1.0, 2.0, 3.0, 4.0), "IMF30112026.html"
    )
    backend = Backend({IMF_FORWARD_URL: fixture_html(FIXTURE)})
    counts = crawl_imf_forward_book(_fetcher(tmp_path, backend), store, date(2027, 1, 2))
    assert counts["months"] == 3 and counts["new"] == 3
    rows = {r["as_on"]: r for r in store.imf_rows()}
    assert rows["2026-10-31"]["released_on"] == "2026-11-30" and not rows["2026-10-31"]["released_on_estimated"]
    assert rows["2026-11-30"]["released_on"] == "2026-12-31" and rows["2026-11-30"]["released_on_estimated"]
    assert IMF_LAG_DAYS == 31
    # The template's own figures stay as they were; the IMF's copy is kept beside them.
    assert store.template_books()[0].up_to_1m == 1.0
    assert rows["2026-10-31"]["up_to_1m"] == -16439.0

    # A later run keeps each month's first date, and reads the IMF at most once in 6 hours.
    crawl_imf_forward_book(_fetcher(tmp_path, backend), store, date(2027, 3, 1))
    assert {r["as_on"]: r["released_on"] for r in store.imf_rows()}["2026-11-30"] == "2026-12-31"
    assert len(backend.calls) == 1


def test_crawl_counts_a_failed_or_odd_answer(tmp_path):
    store = Store(tmp_path)
    assert crawl_imf_forward_book(_fetcher(tmp_path, Backend({})), store, date(2027, 1, 2))["missing"] == 1
    odd = Backend({IMF_FORWARD_URL: "Request Rejected"})
    assert crawl_imf_forward_book(_fetcher(tmp_path / "b", odd), store, date(2027, 1, 2))["unparsed"] == 1
    assert store.imf_rows() == []
