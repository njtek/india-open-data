from datetime import date

import pytest

from indiaopendata.liquidity.parse.cga import NotCgaAccounts, parse_cga_accounts
from indiaopendata.liquidity.sources import cga_accounts_url


def test_cga_url_names_month_year_and_fiscal_years():
    assert cga_accounts_url(date(2026, 7, 1)) == "https://cga.nic.in/writereaddata/MonthAccount/72026/DATA2627.htm"
    assert cga_accounts_url(date(2026, 3, 1)) == "https://cga.nic.in/writereaddata/MonthAccount/32026/DATA2526.htm"


def test_cga_accounts_lines(fixture_html):
    found = parse_cga_accounts(fixture_html("cga_accounts_2026_07.html"))
    assert found.as_on == date(2026, 7, 31)
    deficit = found.lines["fiscal_deficit"]
    assert (deficit.budget, deficit.actual) == (1695768.0, 455144.0)
    assert deficit.share == pytest.approx(0.268) and deficit.share_last_year == pytest.approx(0.299)
    assert found.lines["tax_revenue_net"].actual == 844560.0
    assert found.lines["non_tax_revenue"].actual == 423013.0
    assert found.lines["interest"].actual == 426566.0
    assert found.lines["market_borrowings"].actual == pytest.approx(348505.11)
    assert found.lines["surplus_cash"] == found.lines["surplus_cash"].__class__(None, -228225.0, None, None)
    with pytest.raises(NotCgaAccounts):
        parse_cga_accounts("<html><body>Something else</body></html>")
