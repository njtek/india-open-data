"""Union Government Accounts at a Glance (Controller General of Accounts), one month at a time.

Figures are ₹ crore for the fiscal year to the end of the month (unaudited, provisional). Each line
keeps the Budget Estimate, the actual to date, and the actual as a share of the Budget Estimate now
and in the same period of the year before. Lines are found by their words, not their position.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from indiaopendata.liquidity.parse.common import amount, soup, table_rows


class NotCgaAccounts(ValueError):
    pass


@dataclass(frozen=True)
class CgaLine:
    budget: float | None
    actual: float | None
    share: float | None  # actual as a share of the Budget Estimate, 0.268 for 26.8%
    share_last_year: float | None


@dataclass(frozen=True)
class CgaAccounts:
    as_on: date  # last day of the month
    lines: dict[str, CgaLine]  # keys from LINES


# Key: words that start the line's label (after its number), lower case.
LINES = {
    "revenue_receipts": "revenue receipts",
    "tax_revenue_net": "tax revenue",
    "non_tax_revenue": "non-tax revenue",
    "total_receipts": "total receipts",
    "revenue_expenditure": "revenue expenditure",
    "interest": "of which interest",
    "capital_expenditure": "capital expenditure",
    "total_expenditure": "total expenditure",
    "fiscal_deficit": "fiscal deficit",
    "revenue_deficit": "revenue deficit",
    "primary_deficit": "primary deficit",
    "market_borrowings": "(a) market borrowings",
    "cash_balance": "(g) cash balance",
    "surplus_cash": "(h) investment",
}
_TITLE = re.compile(r"AS AT THE END OF\s+([A-Z]+)\s+(\d{4})", re.I)
_MONTHS = [
    "JANUARY",
    "FEBRUARY",
    "MARCH",
    "APRIL",
    "MAY",
    "JUNE",
    "JULY",
    "AUGUST",
    "SEPTEMBER",
    "OCTOBER",
    "NOVEMBER",
    "DECEMBER",
]


def _share(text: str) -> float | None:
    cleaned = text.replace("%", "").replace("(", "").replace(")", "").strip()
    value = amount(cleaned)
    return None if value is None else value / 100


def _month_end(month: str, year: str) -> date:
    number = _MONTHS.index(month.upper()) + 1
    first = date(int(year) + (number == 12), number % 12 + 1, 1)
    return first - timedelta(days=1)


def parse_cga_accounts(html: str) -> CgaAccounts:
    page = soup(html)
    title = _TITLE.search(page.get_text(" "))
    if title is None or title.group(1).upper() not in _MONTHS:
        raise NotCgaAccounts("No 'Accounts at a Glance' title")
    lines: dict[str, CgaLine] = {}
    for cells in table_rows(page):
        words = [c for c in cells if c and amount(c) is None and "%" not in c]
        if not words:
            continue
        label = re.sub(r"^\d+\s*", "", words[0]).lower()
        key = next((k for k, start in LINES.items() if label.startswith(start)), None)
        if key is None or key in lines:
            continue
        after = cells[cells.index(words[0]) + 1 :]
        numbers = [amount(c) for c in after if "%" not in c and amount(c) is not None]
        shares = [_share(c) for c in after if "%" in c]
        lines[key] = CgaLine(
            budget=numbers[0] if len(numbers) >= 2 else None,
            actual=numbers[1] if len(numbers) >= 2 else (numbers[0] if numbers else None),
            share=shares[0] if shares else None,
            share_last_year=shares[1] if len(shares) > 1 else None,
        )
    if "fiscal_deficit" not in lines:
        raise NotCgaAccounts("No fiscal deficit line")
    return CgaAccounts(_month_end(title.group(1), title.group(2)), lines)
