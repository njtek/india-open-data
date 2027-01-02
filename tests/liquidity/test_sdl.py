import json
from datetime import date
from pathlib import Path

import pytest

from indiaopendata.liquidity.fetch import PoliteFetcher
from indiaopendata.liquidity.parse.release import release_text
from indiaopendata.liquidity.parse.sdl import (
    calendar_quarter_total,
    parse_calendar_html,
    parse_calendar_pdf,
    parse_sdl_notice,
    parse_sdl_result,
    state_name,
)
from indiaopendata.liquidity.sdl import CALENDAR, NOTICE, RESULT, CountingBackend, SdlCrawl, calendar_files, sdl_kind
from indiaopendata.liquidity.sources import listing_url, release_api_url
from indiaopendata.liquidity.store import Store

FIXTURES = Path(__file__).parent / "fixtures"


def _html(name: str) -> str:
    return release_text((FIXTURES / name).read_text(encoding="utf-8"))


def test_kinds_by_title():
    assert sdl_kind("Result of Yield/Price Based Auction of State Government Securities") == RESULT
    assert sdl_kind("Result of Yield Based Auction of State Development Loans of State Governments") == RESULT
    assert sdl_kind("Results of Auctions State Development Loans of Nine State Governments - Full Auction") is None
    assert sdl_kind("State Government Securities - Full Auction Result") is None
    assert sdl_kind("Auction of State Government Securities (Revised)") == NOTICE
    assert sdl_kind("Result of OMO Purchase auction of State Development Loans of State Governments") is None
    assert sdl_kind("Result: Conversion/Switch Auction of State Government Securities") is None
    assert (
        sdl_kind(
            "Indicative Calendar of Market borrowings by State Governments/ Union Territories for the Quarter "
            "January – March 2027"
        )
        == CALENDAR
    )
    assert sdl_kind("Auction of Government of India Dated Securities") is None


def test_state_names():
    assert state_name("Goa*") == "Goa"
    assert state_name("Madhya Pradesh#") == "Madhya Pradesh"
    assert state_name("Keralam") == "Kerala"
    assert state_name("Total") is None


def test_result_new_and_reissued_loans():
    loans = parse_sdl_result(_html("sdl_result_2026_12_29.json"))
    assert len(loans) == 17
    assert sum(loan.accepted for loan in loans) == pytest.approx(24118.154)
    delhi = loans[0]
    assert (delhi.state, delhi.security, delhi.accepted) == ("Delhi", "7.95% Delhi SGS 2035", 500.0)
    assert delhi.first_issued_on == date(2026, 12, 2)
    assert delhi.matures_on == date(2035, 12, 2)
    karnataka = next(loan for loan in loans if loan.state == "Karnataka")
    assert karnataka.tenor_years == 14
    assert karnataka.matures_on == date(2040, 12, 30)  # settles the next working day, then 14 years
    assert karnataka.coupon == 8.06
    goa = next(loan for loan in loans if loan.state == "Goa")
    assert goa.accepted == 0.0
    west_bengal = [loan for loan in loans if loan.state == "West Bengal"]
    assert [loan.tenor_years for loan in west_bengal] == [9, None, 21]


def test_result_2020_layout():
    loans = parse_sdl_result(_html("sdl_result_2020_06_02.json"))
    assert len(loans) == 16
    assert sum(loan.accepted for loan in loans) == 19000.0
    assert loans[0].auction_on == date(2020, 6, 2)
    assert loans[1].matures_on == date(2030, 6, 3)


def test_notice():
    offered = parse_sdl_notice(_html("sdl_notice_2026_12_24.json"))
    assert len(offered) == 17
    assert sum(o.amount for o in offered) == 24800.0
    assert {o.auction_on for o in offered} == {date(2026, 12, 29)}
    punjab = [o for o in offered if o.state == "Punjab"]
    assert [(o.greenshoe, o.tenor_years) for o in punjab] == [(500.0, None), (500.0, 15)]


def test_calendar_in_the_release():
    html = _html("sdl_calendar_q3fy26.json")
    planned = parse_calendar_html(html)
    assert sum(p.amount for p in planned) == 281865.0
    assert calendar_quarter_total(html) == 281865.0
    assert planned[0].auction_on == date(2025, 10, 7)
    assert (planned[0].state, planned[0].amount) == ("Andhra Pradesh", 1900.0)


def test_calendar_in_pdf_annexes():
    html = _html("sdl_calendar_q4fy27.json")
    assert parse_calendar_html(html) == []
    assert calendar_quarter_total(html) == 485243.0
    first = parse_calendar_pdf((FIXTURES / "sdl_calendar_q4fy27_annex1.pdf").read_bytes())
    second = parse_calendar_pdf((FIXTURES / "sdl_calendar_q4fy27_annex2.pdf").read_bytes())
    assert sum(p.amount for p in first) + sum(p.amount for p in second) == 485243.0
    assert first[0].bucket == "06-10"
    assert (first[0].auction_on, first[0].settles_on) == (date(2027, 1, 5), date(2027, 1, 6))
    jk = next(p for p in first if p.state == "Jammu and Kashmir")
    assert jk.amount == 700.0
    assert any(p.state == "Arunachal Pradesh" for p in second)
    assert {p.bucket for p in second} == {None}


class FakeBackend:
    def __init__(self, pages: dict[str, str]) -> None:
        self.pages = pages
        self.calls: list[str] = []

    def get(self, url: str, timeout_s: float, form: dict[str, str] | None = None) -> str:
        self.calls.append(url)
        return self.pages[url]


CAL = (
    "press-releases/indicative-calendar-market-borrowings-state-governments-union-territories-quarter-"
    "january-march-2027-645794"
)
RES = "press-releases/result-yieldprice-based-auction-state-government-securities-645654"
OLD_NOTICE = "press-releases/auction-state-government-securities-645396"


def _listing(items: list[tuple[str, str, str]]) -> str:
    return json.dumps(
        {
            "items": [{"slug": s, "title": t, "date_iso": f"{d}T10:00:00"} for s, t, d in items],
            "pagination": {"total_pages": 1},
        }
    )


def _crawl(tmp_path, pages, pdfs):
    counter = CountingBackend(FakeBackend(pages))
    fetcher = PoliteFetcher(counter, tmp_path / "raw", min_interval_s=0, sleep=lambda s: None)
    got: list[str] = []

    def get_bytes(url: str) -> bytes:
        got.append(url)
        return pdfs[url]

    return SdlCrawl(fetcher, Store(tmp_path), tmp_path, counter, get_bytes), counter, got


def test_crawl_reads_each_kind_and_keeps_pdfs(tmp_path):
    jan, dec = date(2027, 1, 1), date(2026, 12, 1)
    calendar = (FIXTURES / "sdl_calendar_q4fy27.json").read_text(encoding="utf-8")
    pages = {
        listing_url(jan, 1): _listing(
            [
                (
                    CAL,
                    "Indicative Calendar of Market borrowings by State Governments/ Union Territories for the "
                    "Quarter January – March 2027",
                    "2027-01-01",
                )
            ]
        ),
        listing_url(dec, 1): _listing(
            [
                (RES, "Result of Yield/Price Based Auction of State Government Securities", "2026-12-29"),
                (OLD_NOTICE, "Auction of State Government Securities", "2026-12-24"),
            ]
        ),
        release_api_url(CAL): calendar,
        release_api_url(RES): (FIXTURES / "sdl_result_2026_12_29.json").read_text(encoding="utf-8"),
    }
    annexes = calendar_files(calendar)
    assert len(annexes) == 2
    pdfs = {
        annexes[0]: (FIXTURES / "sdl_calendar_q4fy27_annex1.pdf").read_bytes(),
        annexes[1]: (FIXTURES / "sdl_calendar_q4fy27_annex2.pdf").read_bytes(),
    }
    crawl, counter, got = _crawl(tmp_path, pages, pdfs)
    counts = crawl.run(dec, date(2027, 1, 30), 50)
    assert counts[f"{CALENDAR}_ok"] == 1
    assert counts[f"{RESULT}_ok"] == 1
    assert counts[f"{NOTICE}_ok"] == 0  # listed more than three weeks before: past its auction
    rows = [json.loads(line) for line in (tmp_path / "parsed" / "sdl_calendar.jsonl").read_text().splitlines()]
    assert rows[0]["total"] == 485243.0
    assert sum(item["amount"] for item in rows[0]["items"]) == 485243.0
    assert got == annexes
    # A second run fetches nothing new: the old month's list and every release and PDF are kept.
    crawl, counter, got = _crawl(tmp_path, pages, pdfs)
    crawl.run(dec, date(2027, 1, 30), 50)
    assert got == []
    assert counter.backend.calls == [], counter.backend.calls


def test_crawl_stops_at_the_request_budget(tmp_path):
    dec = date(2026, 12, 1)
    pages = {
        listing_url(dec, 1): _listing(
            [(RES, "Result of Yield/Price Based Auction of State Government Securities", "2026-12-29")]
        ),
        release_api_url(RES): (FIXTURES / "sdl_result_2026_12_29.json").read_text(encoding="utf-8"),
    }
    crawl, counter, _ = _crawl(tmp_path, pages, {})
    counts = crawl.run(dec, date(2026, 12, 30), 1)
    assert counts["releases_left"] == 1
    assert counter.calls == 1


def test_notice_without_greenshoe_column():
    offered = parse_sdl_notice(_html("sdl_notice_2026_12_18.json"))
    assert sum(o.amount for o in offered) == 36550.0
    assert offered[0].state == "Assam" and offered[0].security == "7.66% Assam SGS 2036"
    assert {o.greenshoe for o in offered} == {None}


def test_outstanding_list_from_csv():
    from indiaopendata.liquidity.parse.sdl import parse_sdl_outstanding

    found = parse_sdl_outstanding((FIXTURES / "sdl_outstanding_excerpt.csv").read_text(encoding="utf-8-sig"))
    assert found.as_on == date(2026, 12, 30)
    assert [loan.state for loan in found.loans] == ["Andhra Pradesh"] * 3 + ["Tamil Nadu", "Jammu and Kashmir"]
    first = found.loans[0]
    assert (first.isin, first.security, first.amount) == ("IN1020160421", "7.14% ANDHRA SDL 2027", 1000.0)
    assert (first.issued_on, first.matures_on) == (date(2017, 1, 11), date(2027, 1, 11))
    assert found.total == 3000.0


def test_lists_are_saved_once_by_date(tmp_path):
    from indiaopendata.liquidity.sdl import save_lists

    folder = tmp_path / "lists"
    folder.mkdir()
    (folder / "2026-12-30.csv").write_bytes((FIXTURES / "sdl_outstanding_excerpt.csv").read_bytes())
    (folder / "broken.csv").write_text("not a list", encoding="utf-8")
    store = Store(tmp_path / "data")
    assert save_lists(folder, store) == {"lists": 1, "list_unparsed": 1}
    save_lists(folder, store)
    rows = [
        json.loads(line) for line in (tmp_path / "data" / "parsed" / "sdl_outstanding.jsonl").read_text().splitlines()
    ]
    assert len(rows) == 1 and rows[0]["as_on"] == "2026-12-30" and len(rows[0]["loans"]) == 5


def test_market_borrowings_from_csv():
    from indiaopendata.liquidity.parse.borrowings import NotMarketBorrowings, parse_market_borrowings

    weeks = parse_market_borrowings((FIXTURES / "market_borrowings_excerpt.csv").read_text(encoding="utf-8-sig"))
    latest = weeks[0]
    assert (latest.as_on, latest.fy) == (date(2026, 12, 25), "2026-27")
    assert (latest.gsec_gross, latest.gsec_net, latest.sdl_gross, latest.sdl_net) == (1216183, 841731, 815048, 546082)
    april = next(w for w in weeks if w.as_on == date(2012, 4, 6))
    assert (april.fy, april.gsec_net, april.sdl_gross) == ("2012-13", -8000, None)
    assert weeks[-1].as_on == date(2012, 3, 30) and weeks[-1].fy == "2011-12"
    with pytest.raises(NotMarketBorrowings):
        parse_market_borrowings("a,b\n1,2\n")


def test_market_borrowings_saved_by_week(tmp_path):
    from indiaopendata.liquidity.sdl import save_borrowings

    folder = tmp_path / "borrowings"
    folder.mkdir()
    (folder / "2026-12-25.csv").write_bytes((FIXTURES / "market_borrowings_excerpt.csv").read_bytes())
    store = Store(tmp_path / "data")
    first = save_borrowings(folder, store)
    save_borrowings(folder, store)
    rows = [
        json.loads(line) for line in (tmp_path / "data" / "parsed" / "market_borrowings.jsonl").read_text().splitlines()
    ]
    assert first["borrowing_weeks"] == len(rows) and rows[-1]["as_on"] == "2026-12-25"
