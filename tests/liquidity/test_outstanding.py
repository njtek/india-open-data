from datetime import date

import pytest

from indiaopendata.liquidity.parse.outstanding import NotOutstandingList, parse_outstanding


def test_outstanding_list(fixture_html):
    found = parse_outstanding(fixture_html("gsec_outstanding_2026_11_30.html"))
    assert found.as_on == date(2026, 11, 30)
    assert [s.security for s in found.securities] == [
        "8.24% GS 2027",
        "6.79% GS 2027",
        "7.10% GOI SGrB 2028",
        "FRB 2028",
    ]
    assert found.securities[0].matures_on == date(2027, 2, 15)  # maturity, not issue date
    assert found.securities[1].amount == 101908.561
    assert found.total == pytest.approx(sum(s.amount for s in found.securities))


def test_other_pages_are_not_taken_for_the_list(fixture_html):
    with pytest.raises(NotOutstandingList):
        parse_outstanding(fixture_html("forward_book_2026_09_30.html"))


def test_crawl_keeps_the_list_and_checks_its_total(tmp_path, fixture_html):
    from indiaopendata.liquidity.crawl import crawl_outstanding
    from indiaopendata.liquidity.fetch import PoliteFetcher
    from indiaopendata.liquidity.sources import GSEC_OUTSTANDING_URL
    from indiaopendata.liquidity.store import Store

    class Backend:
        def get(self, url: str, timeout_s: float, form: dict[str, str] | None = None) -> str:
            assert url == GSEC_OUTSTANDING_URL
            return fixture_html("gsec_outstanding_2026_11_30.html")

    fetcher = PoliteFetcher(Backend(), tmp_path / "raw", min_interval_s=0, sleep=lambda s: None)
    store = Store(tmp_path)
    counts = crawl_outstanding(fetcher, store)
    assert counts["securities"] == 4 and counts["total_mismatch"] == 0
    kept = store.outstanding_lists()
    assert kept[0].as_on == date(2026, 11, 30) and kept[0].securities[0].matures_on == date(2027, 2, 15)


def test_crawl_reads_the_list_from_the_new_site(tmp_path, fixture_html):
    from indiaopendata.liquidity.crawl import crawl_outstanding
    from indiaopendata.liquidity.fetch import PoliteFetcher
    from indiaopendata.liquidity.store import Store

    class Backend:
        def get(self, url: str, timeout_s: float, form: dict[str, str] | None = None) -> str:
            return fixture_html("gsec_outstanding_2026_12_21.json")

    store = Store(tmp_path)
    counts = crawl_outstanding(PoliteFetcher(Backend(), tmp_path / "raw", min_interval_s=0), store)
    assert counts["securities"] == 122 and counts["total_mismatch"] == 0
    assert store.outstanding_lists()[0].as_on == date(2026, 12, 21)
