"""Read RBI's "Market Borrowings by the Government of India and State Governments – Dated Securities"
(Weekly Statistical Supplement, Table 14), saved as CSV: for each week of each fiscal year, the gross and net
amount raised so far in the year by the Centre and by the States, ₹ crore.

RBI's note: net is gross less repayments of securities maturing in the year, which include buybacks of
securities due in that year but not buybacks of those due later. So repaid so far is gross less net.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import date, datetime
from io import StringIO

from indiaopendata.liquidity.parse.common import amount, dates_in


class NotMarketBorrowings(ValueError):
    """The text is not RBI's market borrowings table."""


@dataclass(frozen=True)
class BorrowingWeek:
    as_on: date
    fy: str  # "2026-27"
    gsec_gross: float | None
    gsec_net: float | None
    sdl_gross: float | None
    sdl_net: float | None


_FY = re.compile(r"^(\d{4})-(\d{2})$")


def _week(text: str) -> date | None:
    """A week's date: "25-Dec-26" as RBI writes it, or any full date."""
    for form in ("%d-%b-%y", "%d-%b-%Y"):
        try:
            return datetime.strptime(text, form).date()
        except ValueError:
            continue
    found = dates_in(text)
    return found[0] if found else None


def parse_market_borrowings(text: str) -> list[BorrowingWeek]:
    """Every week in the table, newest first as RBI lists it. A blank cell stays None."""
    rows = [[c.strip() for c in r] for r in csv.reader(StringIO(text.lstrip("\ufeff")))]
    title = " ".join(" ".join(r) for r in rows[:8]).lower()
    if "market borrowings" not in title or "state governments" not in title:
        raise NotMarketBorrowings("not RBI's market borrowings table")
    weeks: list[BorrowingWeek] = []
    fy: str | None = None
    for cells in rows:
        cells = cells + [""] * (5 - len(cells))
        if _FY.match(cells[0]) and not any(cells[1:5]):
            fy = cells[0]
            continue
        on = _week(cells[0]) if fy else None
        if on is None:
            continue
        values = [amount(c) for c in cells[1:5]]
        if all(v is None for v in values):
            continue
        weeks.append(BorrowingWeek(on, fy, *values))
    if not weeks:
        raise NotMarketBorrowings("no weeks in the table")
    return weeks
