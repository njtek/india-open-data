"""Read RBI's issuance calendars and USD/INR swap announcements.

- T-bill calendar (quarterly): auction date, issue date, notified amounts for 91, 182 and 364 days.
- Dated securities calendar (half-yearly): one row per auction week with the amount for that week.
- USD/INR swap announcement: amount in USD billion, direction, near leg and far leg dates.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date, timedelta

from indiaopendata.liquidity.parse.common import amount, dates_in, table_rows
from indiaopendata.liquidity.parse.release import parse_release

TBILL_TENORS = (91, 182, 364)


@dataclass(frozen=True)
class TBillAuction:
    auction_on: date
    issue_on: date
    tenor_days: int
    amount: float


@dataclass(frozen=True)
class GSecWeek:
    week_start: date
    week_end: date
    amount: float
    # The calendar's security-wise allocation: ("3 Year", 9000.0), ("30 Year SGrB", 3000.0). Empty for
    # calendars read before it was kept.
    parts: tuple[tuple[str, float], ...] = ()

    @property
    def settles_on(self) -> date:
        """Dated securities auctioned on Friday settle the next working day (Monday)."""
        friday = self.week_start + timedelta(days=(4 - self.week_start.weekday()) % 7)
        return friday + timedelta(days=3)


@dataclass(frozen=True)
class FxSwap:
    usd_billion: float
    buy_sell: bool  # True: RBI buys USD now (injects rupees), sells back at the far leg
    announced_on: date | None
    near_leg: date | None
    far_leg: date | None


def parse_tbill_calendar(html: str) -> list[TBillAuction]:
    release = parse_release(html)
    if release.body is None:
        return []
    columns: dict[int, int] = {}
    auctions: list[TBillAuction] = []
    for cells in table_rows(release.body):
        header = {i: _tenor(c) for i, c in enumerate(cells)}
        if sum(v is not None for v in header.values()) >= 2:
            columns = {i: t for i, t in header.items() if t is not None}
            continue
        if not columns or cells[0].lower().startswith("total"):
            continue
        found = dates_in(" ".join(cells))
        if not found:
            continue
        auction_on = found[0]
        issue_on = found[1] if len(found) > 1 else auction_on + timedelta(days=1)
        for index, tenor in columns.items():
            if index < len(cells):
                value = amount(cells[index])
                if value:
                    auctions.append(TBillAuction(auction_on, issue_on, tenor, value))
    return auctions


def _tenor(text: str) -> int | None:
    match = re.search(r"\b(91|182|364)\b", text)
    if match and ("day" in text.lower() or text.strip().isdigit()):
        return int(match.group(1))
    return None


_WEEK = re.compile(r"([A-Z][a-z]+)\s+(\d{1,2})(?:,\s*(\d{4}))?\s*[-–]\s*(?:([A-Z][a-z]+)\s+)?(\d{1,2}),\s*(\d{4})")


def parse_gsec_calendar(html: str) -> list[GSecWeek]:
    release = parse_release(html)
    if release.body is None:
        return []
    weeks: list[GSecWeek] = []
    for cells in table_rows(release.body):
        joined = " ".join(cells)
        match = _WEEK.search(joined)
        if match is None:
            # A week's second and later securities sit in rows of their own, under the week's row.
            if weeks and (more := _parts(joined)) and weeks[-1].parts:
                weeks[-1] = replace(weeks[-1], parts=weeks[-1].parts + more)
            continue
        end_month = match.group(4) or match.group(1)
        end = dates_in(f"{end_month} {match.group(5)}, {match.group(6)}")
        start = dates_in(f"{match.group(1)} {match.group(2)}, {match.group(3) or match.group(6)}")
        if not end or not start:
            continue
        week_start, week_end = start[0], end[0]
        if week_start > week_end:  # "December 28 - January 01, 2027": start is in the year before
            week_start = week_start.replace(year=week_start.year - 1)
        after = joined[match.end() :]
        values = [amount(token) for token in after.split()]
        values = [v for v in values if v is not None]
        if values:  # the amount column comes first
            weeks.append(GSecWeek(week_start, week_end, values[0], _parts(after)))
    return weeks


_PART = re.compile(
    r"(\d{1,2}(?:\s*-\s*\d{1,2})?\s*-?\s*Years?(?:\s+[A-Za-z]{2,5})?)\s+for\s+₹?\s*([\d,]+(?:\.\d+)?)", re.I
)


def _parts(text: str) -> tuple[tuple[str, float], ...]:
    """Security-wise allocation, as in "(i) 3 Year for ₹9,000 crore (ii) 30 Year SGrB for ₹3,000 crore"."""
    found: list[tuple[str, float]] = []
    for m in _PART.finditer(text):
        value = amount(m.group(2))
        if value:
            found.append((" ".join(m.group(1).split()), value))
    return tuple(found)


_USD = re.compile(r"USD\s*([\d.]+)\s*billion", re.IGNORECASE)


def parse_fx_swap(html: str) -> FxSwap | None:
    release = parse_release(html)
    text = f"{release.title} {release.text}"
    usd = _USD.search(text)
    if usd is None:
        return None
    lowered = text.lower()
    buy_sell = "buy/sell" in lowered or "inject" in lowered
    if "sell/buy" in lowered or "absorb" in lowered:
        buy_sell = False
    found = sorted(set(dates_in(release.text)))
    found = [d for d in found if release.released_on is None or d >= release.released_on]
    far = found[-1] if found else None
    near = None
    for marker in ("first leg", "near leg"):
        position = lowered.find(marker)
        if position >= 0:
            near_dates = dates_in(text[position : position + 200])
            if near_dates:
                near = near_dates[0]
                break
    if near is None and len(found) >= 2:
        near = found[-2]
    return FxSwap(float(usd.group(1)), buy_sell, release.released_on, near, far)
