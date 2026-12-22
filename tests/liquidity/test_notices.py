from datetime import date

from indiaopendata.liquidity.parse.notices import parse_notice
from indiaopendata.liquidity.sources import ReleaseKind, release_kind

# Made-up pages in the layout of RBI's press releases (see fixtures/fx_swap_2026_05_20.html).
PAGE = """<html><body><table class="tablebg" width="100%">
<tr><td align="right" class="tableheader"><b> Date : {day}</b></td></tr>
<tr><td align="center" class="tableheader"><b>{title}</b></td></tr>
<tr class="tablecontent1"><td><table class="td"><tr><td><p>{body}</p></td></tr></table></td></tr>
</table></body></html>"""


def test_titles_name_government_operations():
    assert release_kind("Result of Buyback Auction of Government of India Dated Securities") is ReleaseKind.GSEC_BUYBACK
    assert release_kind("Buyback of Government of India Dated Securities") is ReleaseKind.GSEC_BUYBACK
    assert (
        release_kind("Result: Conversion/Switch Auction of Government of India Securities") is ReleaseKind.GSEC_SWITCH
    )
    assert release_kind("Conversion/Switch of State Government Securities") is None
    assert release_kind("RBI Board approves transfer of surplus to the Central Government") is ReleaseKind.RBI_SURPLUS


def test_notice_keeps_amounts_and_dates():
    html = PAGE.format(
        day="November 20, 2026",
        title="Result of Buyback Auction of Government of India Dated Securities",
        body="The Government of India bought back securities for ₹10,512 crore against a notified amount of "
        "₹25,000 crore. Settlement will take place on November 24, 2026. A transfer of ₹2.69 lakh crore was made.",
    )
    notice = parse_notice(html)
    assert notice.result
    assert notice.released_on == date(2026, 11, 20)
    assert notice.amounts_crore == [10512.0, 25000.0, 269000.0]
    assert date(2026, 11, 24) in notice.dates
    assert parse_notice("<html></html>") is None


def test_titles_name_open_market_operations():
    for title in (
        "RBI announces OMO Sale of Government of India Securities",
        "Detailed Result: OMO Sale Auction held on Oct 13, 2026 and Settlement on Oct 14, 2026",
        "RBI Announces Measures to Manage Liquidity Conditions",
    ):
        assert release_kind(title) is ReleaseKind.OMO, title
    cut_offs = "Open Market Operation (OMO) – Sale of Government of India Securities held on Sep 17, 2026: Cut-Offs"
    assert release_kind(cut_offs) is None
