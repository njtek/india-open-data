from datetime import date

from indiaopendata.liquidity.parse.calendars import parse_fx_swap, parse_gsec_calendar, parse_tbill_calendar


def test_tbill_calendar_rows(fixture_html):
    auctions = parse_tbill_calendar(fixture_html("tbill_calendar_q3fy27.html"))
    assert len(auctions) == 9
    first = [a for a in auctions if a.auction_on == date(2026, 10, 7)]
    assert {(a.tenor_days, a.amount) for a in first} == {(91, 8000.0), (182, 8000.0), (364, 7000.0)}
    assert first[0].issue_on == date(2026, 10, 8)
    assert sum(a.amount for a in auctions) == 69000.0


def test_gsec_calendar_weeks(fixture_html):
    weeks = parse_gsec_calendar(fixture_html("gsec_calendar_h2fy27.html"))
    assert [w.amount for w in weeks] == [33000.0, 36000.0, 36000.0, 35000.0]
    assert weeks[0].week_start == date(2026, 9, 28)
    assert weeks[0].week_end == date(2026, 10, 2)
    assert weeks[1].week_start == date(2026, 10, 5)
    assert weeks[2].week_start == date(2026, 12, 28)
    assert weeks[2].week_end == date(2027, 1, 1)
    assert weeks[0].settles_on == date(2026, 10, 5)


def test_fx_swap(fixture_html):
    swap = parse_fx_swap(fixture_html("fx_swap_2026_05_20.html"))
    assert swap is not None
    assert swap.usd_billion == 5.0
    assert swap.buy_sell
    assert swap.near_leg == date(2026, 5, 29)
    assert swap.far_leg == date(2029, 5, 29)


def test_gsec_week_starting_midweek_settles_on_the_next_monday():
    from indiaopendata.liquidity.parse.calendars import GSecWeek

    week = GSecWeek(date(2026, 4, 1), date(2026, 4, 3), 29000.0)  # Wednesday to Friday
    assert week.settles_on == date(2026, 4, 6)
