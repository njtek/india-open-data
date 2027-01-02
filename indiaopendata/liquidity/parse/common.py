"""Small helpers shared by the release parsers: numbers, dates and table rows."""

from __future__ import annotations

import re
from datetime import date, datetime

from bs4 import BeautifulSoup, Tag

_NUMBER = re.compile(r"^[-+−–]?\(?\d[\d,]*(\.\d+)?\)?$")
_MONTH_DATE = re.compile(
    r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})\b", re.IGNORECASE
)
_DAY_MONTH_DATE = re.compile(
    r"\b(\d{1,2})[\s-]+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[\s,-]+(\d{4})\b", re.IGNORECASE
)
_SLASH_DATE = re.compile(r"\b(\d{1,2})([/-])(\d{1,2})\2(\d{4})\b")  # 18/09/2025, or 18-09-2025 on the new site


def amount(text: str) -> float | None:
    """₹ crore figure in Indian digit grouping ("8,70,238.01"); None for "-", blanks and words."""
    cleaned = " ".join(text.split()).replace(" ", "")
    if not cleaned or not _NUMBER.match(cleaned):
        return None
    negative = cleaned[0] in "-−–" or cleaned.startswith("(")
    digits = cleaned.strip("-+−–()").replace(",", "")
    value = float(digits)
    return -value if negative else value


def dates_in(text: str) -> list[date]:
    """Every date written in `text`, in order: "September 18, 2025", "18-Sep-2025", "18/09/2025" or "18-09-2025"."""
    found: list[tuple[int, date]] = []
    for m in _MONTH_DATE.finditer(text):
        found.append((m.start(), _make(m.group(3), m.group(1), m.group(2))))
    for m in _DAY_MONTH_DATE.finditer(text):
        found.append((m.start(), _make(m.group(3), m.group(2), m.group(1))))
    for m in _SLASH_DATE.finditer(text):
        try:
            found.append((m.start(), date(int(m.group(4)), int(m.group(3)), int(m.group(1)))))
        except ValueError:
            continue
    return [d for _, d in sorted(found, key=lambda pair: pair[0])]


def first_date(text: str) -> date | None:
    found = dates_in(text)
    return found[0] if found else None


def _make(year: str, month: str, day: str) -> date:
    return datetime.strptime(f"{int(day)} {month[:3].title()} {year}", "%d %b %Y").date()


def soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "lxml")


def cell_text(cell: Tag) -> str:
    return " ".join(cell.get_text(" ", strip=True).split())


def table_rows(root: Tag | BeautifulSoup) -> list[list[str]]:
    """Text of each innermost table row, cell by cell. Rows that hold other tables are skipped."""
    rows: list[list[str]] = []
    for row in root.find_all("tr"):
        if row.find("table") is not None:
            continue
        cells = [cell_text(c) for c in row.find_all(["td", "th"], recursive=False)]
        if any(cells):
            rows.append(cells)
    return rows


def last_amount(cells: list[str]) -> float | None:
    for text in reversed(cells):
        value = amount(text)
        if value is not None:
            return value
    return None
