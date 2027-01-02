from datetime import date

import pytest

from indiaopendata.liquidity.crawl import fill_money_tables, save_wss
from indiaopendata.liquidity.fetch import PoliteFetcher
from indiaopendata.liquidity.parse.money_map import BALANCE, RESERVE, STOCK, parse_money_table
from indiaopendata.liquidity.parse.wss import NotWssTable
from indiaopendata.liquidity.sources import wss_page_url
from indiaopendata.liquidity.store import Store

BALANCE_PAGE = "wss_balance_full_2026_12_18.html"
RESERVE_PAGE = "wss_reserve_money_full_2026_12_15.html"
STOCK_PAGE = "wss_money_stock_2026_12_15.html"


def test_balance_sheet_reads_both_halves_and_the_year_ago_column(fixture_html):
    found = parse_money_table(fixture_html(BALANCE_PAGE))
    assert (found.table, found.as_on, found.year_ago_on) == (BALANCE, date(2026, 12, 18), date(2025, 12, 19))
    assert found.levels["dep_centre"] == 101 and found.levels["loans_centre"] == 0
    assert found.levels["loans_banks"] == 403368 and found.levels["dep_banks"] == 885409
    assert found.year_ago["securities"] == 1826827
    assert found.year_end == {}


def test_reserve_money_adds_up_now_a_year_ago_and_on_march_31(fixture_html):
    found = parse_money_table(fixture_html(RESERVE_PAGE))
    assert (found.table, found.as_on, found.year_end_on) == (RESERVE, date(2026, 12, 15), date(2026, 3, 31))
    for levels in (found.levels, found.year_ago, found.year_end, found.two_years_ago):
        sources = sum(levels[k] for k in ("credit_government", "credit_banks", "foreign_assets", "coins"))
        assert sources - levels["other_net"] == pytest.approx(levels["reserve_money"], abs=5)
        parts = sum(levels[k] for k in ("currency", "bank_deposits", "other_deposits"))
        assert parts == pytest.approx(levels["reserve_money"], abs=5)


def test_money_stock_reads_each_part(fixture_html):
    found = parse_money_table(fixture_html(STOCK_PAGE))
    assert (found.table, found.as_on) == (STOCK, date(2026, 12, 15))
    assert found.levels["m3"] == 33584513
    assert found.year_ago["m3"] == 33584513 - 4526173
    assert found.two_years_ago["m3"] == 33584513 - 4526173 - 2468333
    assert found.levels["commercial_credit"] == 24420016
    assert found.levels["government_credit_banks"] == 7969662


def test_an_empty_headline_row_is_the_sum_of_its_parts(fixture_html):
    html = fixture_html(RESERVE_PAGE).replace("<td>5468403</td>", "<td></td>")
    assert parse_money_table(html).levels["reserve_money"] == pytest.approx(5468403, abs=2)


def test_other_pages_are_refused():
    with pytest.raises(NotWssTable):
        parse_money_table("<html><body><table><tr><td>Ratios and Rates</td></tr></table></body></html>")


def test_a_later_page_with_an_old_date_does_not_replace_the_first(tmp_path, fixture_html):
    store = Store(tmp_path)
    html = fixture_html(RESERVE_PAGE)
    store.save_money_table(parse_money_table(html), 100)
    store.save_money_table(parse_money_table(html.replace("4454844", "9999999")), 115)
    assert store.money_tables(RESERVE)[0].levels["currency"] == 4454844
    store.save_money_table(parse_money_table(html.replace("4454844", "4454845")), 90)
    assert store.money_tables(RESERVE)[0].levels["currency"] == 4454845


class Backend:
    def __init__(self, pages):
        self.pages, self.calls = pages, 0

    def get(self, url, timeout_s, form=None):
        self.calls += 1
        return self.pages[url]


def test_tables_are_filled_from_kept_pages_without_asking_rbi(tmp_path, fixture_html):
    names = {1: BALANCE_PAGE, 2: STOCK_PAGE, 3: RESERVE_PAGE}
    backend = Backend({wss_page_url(i): fixture_html(name) for i, name in names.items()})
    fetcher = PoliteFetcher(backend, tmp_path / "raw", min_interval_s=0, sleep=lambda s: None)
    store = Store(tmp_path)
    kinds = {i: save_wss(store, fetcher.get(wss_page_url(i)).text(), i) for i in names}  # kept on the old site
    assert kinds == {1: "wss_rbi_balance", 2: "table", 3: "wss_reserve_money"}
    store.mark_wss_pages(kinds)
    for table in (BALANCE, RESERVE, STOCK):
        assert len(store.money_tables(table)) == 1
        (tmp_path / "parsed" / f"money_{table}.jsonl").unlink()
    calls = backend.calls
    assert fill_money_tables(fetcher, store) == 3
    assert backend.calls == calls
    assert len(store.money_tables(STOCK)) == 1


def test_money_stock_takes_the_figures_with_the_merger(fixture_html):
    found = parse_money_table(fixture_html("wss_money_stock_2025_06_27.html"))
    assert found.as_on == date(2025, 6, 27)
    assert found.levels["commercial_credit"] == 19280269
    assert found.year_ago["commercial_credit"] == 19280269 - 1631276
    assert found.year_end["commercial_credit"] == 19068129
    assert found.levels["currency_public"] == 3722292  # no row in brackets
    assert found.growth["commercial_credit"] == pytest.approx(10.1, abs=0.05)  # RBI's own rate
    early = parse_money_table(fixture_html("wss_money_stock_2023_12_01.html"))
    assert early.levels["commercial_credit"] == 16573937
    assert early.year_ago["commercial_credit"] == 15995744 - 2150407  # before the merger
    assert early.year_end["commercial_credit"] == 14429636
    assert early.two_years_ago["commercial_credit"] == 15995744 - 2150407 - 1979767
