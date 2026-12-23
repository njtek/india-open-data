"""RBI's monthly Template on International Reserves and Foreign Currency Liquidity (IMF SDDS).

Section II.2 gives RBI's short (-) and long (+) positions in forwards and futures against the rupee,
forward legs of currency swaps included, maturing up to 1 month, 1 to 3 months and 3 months to 1
year, US$ million, at the month end. Memo item IV.1(f) gives derivatives with more than a year to
run, the Bulletin's "over 1 year" bucket. RBI publishes it about a month after the month ends, some
four weeks before the same figures appear in the Bulletin's forward book (table 4A). The year's
release calendar page links each month's template.
"""

from __future__ import annotations

import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date

from indiaopendata.liquidity.parse.common import cell_text, first_date, last_amount, soup, table_rows
from indiaopendata.liquidity.parse.forwards import ForwardBook

_PAGE = re.compile(r"[?&]pg=(IMF\d{6,8}\.html)\b", re.IGNORECASE)
_MONTH = re.compile(
    r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{4})\b"
)
_MONTHS = ("january february march april may june july august september october november december").split()
_OVER_1Y = re.compile(r"^\(f\)\s*derivatives\b.*greater than one year", re.IGNORECASE)
_BUCKETS = (r"^up\s*to\s*1\s*month", r"more\s*than\s*1\s*and\s*up\s*to\s*3\s*months", r"more\s*than\s*3\s*months")


class NotReservesTemplate(ValueError):
    pass


@dataclass(frozen=True)
class TemplateRelease:
    """One month's template on the release calendar: its month end, release date and page name."""

    as_on: date
    released_on: date
    page: str  # e.g. "IMF30112026.html"


def parse_release_calendar(html: str) -> list[TemplateRelease]:
    """Months on the calendar page whose template is out (the release date is a link), oldest first."""
    found: dict[date, TemplateRelease] = {}
    for row in soup(html).find_all("tr"):
        cells = row.find_all("td", recursive=False)
        if len(cells) != 2:
            continue
        link = cells[1].find("a", href=True)
        match = _PAGE.search(link["href"]) if link else None
        as_on, released_on = first_date(cell_text(cells[0])), first_date(cell_text(cells[1]))
        if match and as_on and released_on and released_on >= as_on:
            found[as_on] = TemplateRelease(as_on, released_on, match.group(1))
    return [found[d] for d in sorted(found)]


def _month_end(text: str) -> date | None:
    match = _MONTH.search(text)
    if not match:
        return None
    year, month = int(match.group(2)), _MONTHS.index(match.group(1).lower()) + 1
    return date(year, month, monthrange(year, month)[1])


def parse_reserves_template(html: str, released_on: date) -> ForwardBook:
    """RBI's net forward position by maturity from one month's template, as a forward book. Net = short
    positions plus long positions, as in the Bulletin's table. "Over 1 year" is memo item 1(f), already
    net; None when the template does not show it."""
    rows = table_rows(soup(html))
    as_on = next((d for cells in rows[:5] if (d := _month_end(" ".join(cells)))), None)
    if as_on is None:
        raise NotReservesTemplate("no reference month")
    start = next(
        (i for i, c in enumerate(rows) if re.search(r"aggregate short and long positions", " ".join(c), re.I)), None
    )
    if start is None:
        raise NotReservesTemplate("no forward positions section")
    sides: list[list[float | None]] = []
    for cells in rows[start + 1 :]:
        label = " ".join(cells[:1]).strip().lower()
        if re.match(r"^\d+\.", label):  # the next numbered item ends the section
            break
        if re.match(r"^\((a|b)\)", label):
            sides.append([None, None, None])
            continue
        if not sides:
            continue
        for i, pattern in enumerate(_BUCKETS):
            if re.search(pattern, label):
                sides[-1][i] = last_amount(cells[1:])
    if len(sides) != 2 or any(v is None for side in sides for v in side):
        raise NotReservesTemplate("forward positions incomplete")
    nets = [round(short + long, 2) for short, long in zip(sides[0], sides[1], strict=True)]  # type: ignore[operator]
    over_1y = next((last_amount(c[1:]) for c in rows[start:] if _OVER_1Y.search(" ".join(c[:1]))), None)
    return ForwardBook(as_on, released_on, nets[0], nets[1], nets[2], over_1y)
