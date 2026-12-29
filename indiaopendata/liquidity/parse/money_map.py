"""Every line of three weekly RBI tables, for LiquidityLens's Money map page.

- "Reserve Bank of India - Liabilities and Assets" (weekly): what RBI owns and owes.
- "Reserve Money: Components and Sources" (weekly; from 2026, the 15th and the month end).
- "Money Stock: Components and Sources" (fortnightly).

`wss.py` reads the few figures LiquidityLens's forecast needs from the first two. This module reads the full tables
into their own files, so the forecast's inputs stay as they are. Each record also has the figures a year
earlier, which RBI prints beside the latest ones: as a column in the first table, and as the
year-on-year change in the other two. They take the history one year further back. The other two tables
also print the change over the year before that, which gives the level two years earlier, and the last
March 31, after RBI's revisions, which marks where each fiscal year starts.

From December 2023 to June 2025 the money stock table gave its main figures without the July 2023 merger of
a non-bank lender (HDFC) into a bank, and the figures with it in brackets on the next row. From July 2025 the
main figures include it. The levels here always include it, so they do not jump when RBI changed over;
`growth` is from the main figures, which compare like with like.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from indiaopendata.liquidity.parse.common import amount, soup, table_rows
from indiaopendata.liquidity.parse.wss import NotWssTable, header_dates

BALANCE = "balance_sheet"
RESERVE = "reserve_money"
STOCK = "money_stock"

# Field: how its row starts, spaces squeezed and in lower case. Rows are read in order, because
# "4.1 central government" and "2.1 central government" sit in the two halves of one table.
ROWS: dict[str, dict[str, str]] = {
    BALANCE: {
        "notes": r"1\.1 notes in circulation",
        "dep_centre": r"2\.1 central government",
        "dep_states": r"2\.3 state governments",
        "dep_banks": r"2\.4 scheduled commercial banks",
        "dep_coop": r"2\.5 scheduled state co-operative banks",
        "dep_other_banks": r"2\.6 other banks",
        "dep_others": r"2\.7 others",
        "other_liabilities": r"3 other liabilities",
        "total": r"total liabilities ?/ ?assets",
        "foreign_currency": r"1 foreign currency assets",
        "gold": r"2 gold",
        "securities": r"3 rupee securities",
        "loans_centre": r"4\.1 central government",
        "loans_states": r"4\.2 state governments",
        "loans_banks": r"4\.4 scheduled commercial banks",
        "loans_others": r"4\.8 others",
    },
    RESERVE: {
        "reserve_money": r"reserve money",
        "currency": r"1\.1 currency in circulation",
        "bank_deposits": r"1\.2 bankers.? deposits",
        "other_deposits": r"1\.3 .?other.? deposits",
        "credit_government": r"2\.1 net rbi credit to government",
        "credit_banks": r"2\.2 rbi credit to banks",
        "foreign_assets": r"2\.3 net foreign exchange assets",
        "coins": r"2\.4 government.?s currency liabilities",
        "other_net": r"2\.5 net non-monetary liabilities",
    },
    STOCK: {
        "m3": r"m3",
        "currency_public": r"1\.1 currency with the public",
        "demand_deposits": r"1\.2 demand deposits",
        "time_deposits": r"1\.3 time deposits",
        "government_credit": r"2\.1 net bank credit to government",
        "government_credit_banks": r"2\.1\.2 other banks",
        "commercial_credit": r"2\.2 bank credit to commercial sector",
        "foreign_assets_banking": r"2\.3 net foreign exchange assets",
        "other_net_banking": r"2\.5 banking sector.?s net non-monetary",
    },
}
_PARTS = ("currency", "bank_deposits", "other_deposits")
_TITLES = (
    (BALANCE, re.compile(r"liabilities and assets", re.I), re.compile(r"notes issued", re.I)),
    (STOCK, re.compile(r"money stock ?: ?components and sources", re.I), re.compile(r"\bM3\b")),
    (RESERVE, re.compile(r"reserve money ?: ?components and sources", re.I), re.compile(r"\breserve money\b", re.I)),
)
_WIDTH = {BALANCE: 6, RESERVE: 13, STOCK: 13}  # cells in a full row, the label included
_LATEST = {BALANCE: 3, RESERVE: 2, STOCK: 2}  # cell with the latest figure
_YEAR_AGO = 1  # balance sheet: cell with the year-ago figure
_YEAR_END = 1  # the other two: cell with the figure on the last March 31
_YEAR_CHANGE = 11  # the other two: cell with the change over the year
_YEAR_CHANGE_BEFORE = 9  # the other two: cell with the change over the year before that one


@dataclass(frozen=True)
class MoneyTable:
    table: str
    as_on: date
    levels: dict[str, float] = field(default_factory=dict)  # ₹ crore
    year_ago: dict[str, float] = field(default_factory=dict)  # ₹ crore, a year before
    year_ago_on: date | None = None  # only the balance sheet gives the day
    year_end: dict[str, float] = field(default_factory=dict)  # ₹ crore on the last March 31
    year_end_on: date | None = None  # not in the balance sheet
    two_years_ago: dict[str, float] = field(default_factory=dict)  # ₹ crore; not in the balance sheet
    growth: dict[str, float] = field(default_factory=dict)  # % over the year; not in the balance sheet


def parse_money_table(html: str) -> MoneyTable:
    """The table on a WSS page. Raises NotWssTable when it is not one of the three, or a line is missing."""
    page = soup(html)
    text = " ".join(page.get_text(" ", strip=True).split())
    hits = [(name, first, list(title.finditer(text))) for name, title, first in _TITLES]
    table, first, found = next((hit for hit in hits if hit[2]), ("", None, []))
    if first is None:
        raise NotWssTable("not one of the three money tables")
    rest = text[found[-1].end() :]
    end = first.search(rest)
    dates = header_dates(rest[: end.start()] if end else rest)
    column = 2 if table == BALANCE else 1
    if len(dates) <= column:
        raise NotWssTable("column dates not found")
    levels: dict[str, float] = {}
    year_ago: dict[str, float] = {}
    year_end: dict[str, float] = {}
    two_years_ago: dict[str, float] = {}
    growth: dict[str, float] = {}
    last = None  # the row just read, which a row in brackets corrects
    wanted = list(ROWS[table].items())
    for cells in table_rows(page):
        label = cells[0].lower()
        if last and not label and len(cells) == _WIDTH[table] and cells[_LATEST[table]].startswith("("):
            _with_merger(cells, last, table, levels, year_ago, year_end)
            continue
        last = None
        hit = next((name for name, start in wanted if name not in levels and re.match(start, label)), None)
        if hit is None or len(cells) != _WIDTH[table]:
            continue
        latest = _figure(cells[_LATEST[table]])
        if latest is None:
            continue
        levels[hit] = latest
        last = hit
        if table == BALANCE:
            before = _figure(cells[_YEAR_AGO])
        else:
            change = amount(cells[_YEAR_CHANGE])
            before = None if change is None else latest - change
            change_before = amount(cells[_YEAR_CHANGE_BEFORE])
            if before is not None and change_before is not None:
                two_years_ago[hit] = before - change_before
            if before:
                growth[hit] = 100 * (latest / before - 1)
            closing = _figure(cells[_YEAR_END])
            if closing is not None:
                year_end[hit] = closing
        if before is not None:
            year_ago[hit] = before
    if table == RESERVE:  # RBI once left the headline row empty (May 9, 2025): it is the sum of its parts
        for found_levels in (levels, year_ago, year_end, two_years_ago):
            if "reserve_money" not in found_levels and all(name in found_levels for name in _PARTS):
                found_levels["reserve_money"] = sum(found_levels[name] for name in _PARTS)
    missing = [name for name in ROWS[table] if name not in levels]
    if missing:
        raise NotWssTable(f"{table} {dates[column]}: no figure for {', '.join(missing)}")
    if table == BALANCE:
        return MoneyTable(table, dates[column], levels, year_ago, dates[0])
    return MoneyTable(table, dates[column], levels, year_ago, None, year_end, dates[0], two_years_ago, growth)


def _with_merger(
    cells: list[str],
    name: str,
    table: str,
    levels: dict[str, float],
    year_ago: dict[str, float],
    year_end: dict[str, float],
) -> None:
    """Take the figures in brackets. An empty one means the merger changes nothing in that column."""
    latest, change, closing = (amount(cells[i].strip("()")) for i in (_LATEST[table], _YEAR_CHANGE, _YEAR_END))
    if latest is None:
        return
    levels[name] = latest
    if change is not None:
        year_ago[name] = latest - change
    if closing is not None:
        year_end[name] = closing


def _figure(text: str) -> float | None:
    """A level: "-" is RBI's nil."""
    return 0.0 if text.strip() in {"-", "–", "—"} else amount(text)
