from datetime import date

from indiaopendata.liquidity.parse.listing import form_fields, parse_press_release_list
from indiaopendata.liquidity.sources import PRESS_RELEASES_URL, ReleaseKind, press_release_url, release_kind


def test_lists_releases_with_dates_and_kinds(fixture_html):
    found = parse_press_release_list(fixture_html("press_releases_2025_09.html"), PRESS_RELEASES_URL)
    assert [r.prid for r in found] == [61219, 61218, 61200, 61199]
    assert found[0].listed_on == date(2025, 9, 19)
    assert found[2].listed_on == date(2025, 9, 18)
    assert found[0].kind is ReleaseKind.MONEY_MARKET_OPERATIONS
    assert found[1].kind is None
    assert found[3].kind is ReleaseKind.TBILL_CALENDAR


def test_form_fields(fixture_html):
    fields = form_fields(fixture_html("press_releases_2025_09.html"))
    assert fields["__VIEWSTATE"] == "vs"
    assert "hdnYear" in fields


def test_release_kinds():
    state = (
        "Indicative Calendar of Market borrowings by State Governments/ Union Territories"
        " for the Quarter October – December 2026"
    )
    assert release_kind(state) is ReleaseKind.SDL_CALENDAR
    assert release_kind("Issuance Calendar for Marketable Dated Securities for October 2026 - March 2027") is (
        ReleaseKind.DATED_SECURITIES_CALENDAR
    )
    assert (
        release_kind("RBI to inject liquidity through long term USD/INR Buy/Sell Swap auction") is ReleaseKind.FX_SWAP
    )
    assert release_kind("Money Market Operations as on March 26, 2026") is ReleaseKind.MONEY_MARKET_OPERATIONS
    assert press_release_url(5).endswith("prid=5")


def test_gsap_purchases_are_omos():
    for title in (
        "RBI announces Open Market Purchase of Government of India Securities under "
        "G-sec Acquisition Programme (G-SAP 2.0)",
        "G-SAP 1.0 Purchase Auction Result",
    ):
        assert release_kind(title) is ReleaseKind.OMO, title
