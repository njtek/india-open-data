"""Read RBI's State Government Securities (SDL) releases: the quarterly calendar, the weekly auction notice
and the weekly auction result.

- Calendar (quarterly): each auction date, its settlement date where given, and each State's or UT's
  tentative amount, with the maturity bucket where given. Until 2025-26 the table is in the release; from
  2026-27 it is in two PDF annexes (States on the Benchmark Issuance Strategy, with maturity buckets, and
  the rest), read by `parse_calendar_pdf`.
- Notice (two or three days ahead): each State's amount, greenshoe, and tenor or re-issued loan.
- Result (auction day): amount notified and accepted for each loan. A new loan's maturity is its settlement
  date (the next working day) plus its tenor; a re-issued loan matures on its first issue date's day and
  month in the year its name gives ("7.95% Delhi SGS 2035, issued on December 02, 2026").
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from io import BytesIO, StringIO

from indiaopendata.liquidity.parse.common import amount, dates_in, table_rows
from indiaopendata.liquidity.parse.release import parse_release

# RBI's own names, as its tables spell them. Longer names first, so "Jammu and Kashmir" wins over parts.
STATES = (
    "Andaman and Nicobar Islands",
    "Andhra Pradesh",
    "Arunachal Pradesh",
    "Assam",
    "Bihar",
    "Chhattisgarh",
    "Delhi",
    "Goa",
    "Gujarat",
    "Haryana",
    "Himachal Pradesh",
    "Jammu and Kashmir",
    "Jharkhand",
    "Karnataka",
    "Kerala",
    "Keralam",
    "Madhya Pradesh",
    "Maharashtra",
    "Manipur",
    "Meghalaya",
    "Mizoram",
    "Nagaland",
    "Odisha",
    "Puducherry",
    "Punjab",
    "Rajasthan",
    "Sikkim",
    "Tamil Nadu",
    "Telangana",
    "Tripura",
    "Uttar Pradesh",
    "Uttarakhand",
    "West Bengal",
)


@dataclass(frozen=True)
class SdlPlanned:
    """One State's tentative borrowing on one auction date of the quarterly calendar."""

    auction_on: date
    settles_on: date | None
    state: str
    amount: float  # ₹ crore
    bucket: str | None = None  # maturity bucket in years, such as "06-10" (BIS annex only)


@dataclass(frozen=True)
class SdlOffered:
    """One loan in a weekly auction notice."""

    auction_on: date
    state: str
    amount: float  # ₹ crore notified
    greenshoe: float | None
    tenor_years: int | None  # a new loan
    security: str | None  # a re-issued loan, as RBI names it ("7.95% Delhi SGS 2035")
    first_issued_on: date | None


@dataclass(frozen=True)
class SdlIssued:
    """One loan in a weekly auction result."""

    auction_on: date
    state: str
    notified: float  # ₹ crore
    accepted: float  # ₹ crore; 0 when the State took nothing
    cutoff: str  # yield (%), or price/yield for a re-issue, as RBI writes it
    tenor_years: int | None
    security: str | None
    first_issued_on: date | None
    matures_on: date | None
    coupon: float | None  # the re-issued loan's coupon, or a new loan's cut-off yield (its coupon)


# Other spellings in RBI's tables, such as its list of State Government Securities outstanding.
ALIASES = {
    "tamilnadu": "Tamil Nadu",
    "jammu and kashmir ut": "Jammu and Kashmir",
    "nct of delhi": "Delhi",
    "orissa": "Odisha",
}


def state_name(text: str) -> str | None:
    """RBI's State or UT name in a cell ("Goa*", "Madhya Pradesh#", "TAMILNADU"), or None."""
    cleaned = " ".join(re.sub(r"[^A-Za-z ]", " ", text).split()).lower()
    if cleaned in ALIASES:
        return ALIASES[cleaned]
    for name in STATES:
        if cleaned == name.lower():
            return "Kerala" if name == "Keralam" else name
    return None


def _states_in(text: str) -> list[str]:
    """Every State or UT name in `text`, in order (cells that wrap: "Jammu and Kashmir Keralam")."""
    cleaned = " ".join(re.sub(r"[^A-Za-z ]", " ", text).split()).lower()
    found: list[tuple[int, str]] = []
    taken: list[tuple[int, int]] = []
    for name in STATES:
        for m in re.finditer(rf"\b{re.escape(name.lower())}\b", cleaned):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            taken.append((m.start(), m.end()))
            found.append((m.start(), "Kerala" if name == "Keralam" else name))
    return [name for _, name in sorted(found)]


_REISSUE = re.compile(
    r"re-?\s?issue\s+of\s+(?P<coupon>\d{1,2}(?:\.\d+)?)\s*%\s*(?P<name>.+?)\s+(?:SGS|SDL|SGrB)\s*(?:\((?P<kind>[^)]*)\)\s*)?"
    r"(?P<year>\d{4})",
    re.IGNORECASE,
)


def _security(text: str) -> tuple[str | None, float | None, int | None, date | None]:
    """A re-issued loan's name, coupon, maturity year and first issue date, from "Re-issue of 7.95% Delhi SGS
    2035, issued on December 02, 2026"."""
    m = _REISSUE.search(text)
    if m is None:
        return None, None, None, None
    issued = dates_in(text[m.end() :])
    name = " ".join(m.group(0)[m.group(0).lower().index("of") + 2 :].split())
    return name, float(m.group("coupon")), int(m.group("year")), issued[0] if issued else None


def _tenor(text: str) -> int | None:
    m = re.fullmatch(r"\s*(\d{1,2})\s*(?:years?|yrs?)?\s*", text, re.IGNORECASE)
    return int(m.group(1)) if m else None


def next_working_day(day: date) -> date:
    """The next weekday (bank holidays are not known here)."""
    day += timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def _add_years(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # February 29
        return day.replace(year=day.year + years, day=28)


def _matures(first_issued_on: date | None, year: int | None) -> date | None:
    if first_issued_on is None or year is None:
        return None
    try:
        return first_issued_on.replace(year=year)
    except ValueError:
        return first_issued_on.replace(year=year, day=28)


def _loan_rows(html: str) -> tuple[date | None, list[tuple[str, list[str]]]]:
    """The release's date and each loan row: its State (carried down from the row above, for States with
    more than one loan) and the row's cells after the State's."""
    release = parse_release(html)
    if release.body is None:
        return release.released_on, []
    loans: list[tuple[str, list[str]]] = []
    state: str | None = None
    for cells in table_rows(release.body):
        named = next(((i, s) for i, c in enumerate(cells[:3]) if (s := state_name(c))), None)
        if named is not None:
            state, rest = named[1], cells[named[0] + 1 :]
        elif state is not None and len(cells) >= 3 and amount(cells[0]) is not None:
            rest = cells
        else:
            continue
        if cells[0].lower().startswith("total"):
            continue
        loans.append((state, rest))
    return release.released_on, loans


def parse_sdl_result(html: str, auction_on: date | None = None) -> list[SdlIssued]:
    """A weekly auction result. `auction_on` is the auction date where the caller knows it (the result is put
    out on the auction day, so the release date is used otherwise)."""
    released_on, loans = _loan_rows(html)
    on = auction_on or released_on
    if on is None:
        return []
    settles_on = next_working_day(on)
    found: list[SdlIssued] = []
    for state, rest in loans:
        if len(rest) < 4:
            continue
        notified, accepted, cutoff, last = amount(rest[0]), amount(rest[1]), rest[2], " ".join(rest[3:])
        if notified is None:
            continue
        security, coupon, year, first = _security(last)
        tenor = None if security else _tenor(last)
        if security is None and tenor is None:
            continue
        if security is None:
            matures = _add_years(settles_on, tenor) if tenor else None
            yields = re.findall(r"\d+\.\d+", cutoff)
            coupon = float(yields[-1]) if yields and accepted else None
        else:
            matures = _matures(first, year)
        found.append(SdlIssued(on, state, notified, accepted or 0.0, cutoff, tenor, security, first, matures, coupon))
    return found


def parse_sdl_notice(html: str) -> list[SdlOffered]:
    """A weekly auction notice: the loans on offer and the auction date the notice gives."""
    release = parse_release(html)
    _, loans = _loan_rows(html)
    text = release.text
    m = re.search(r"auction will be conducted .{0,200}?on\s+(.{6,40}?\d{4})", text, re.IGNORECASE | re.DOTALL)
    found_dates = dates_in(m.group(1)) if m else []
    if not found_dates:
        return []
    on = found_dates[0]
    offered: list[SdlOffered] = []
    for state, rest in loans:
        if len(rest) < 3 or amount(rest[0]) is None:
            continue
        # With a greenshoe column: amount, greenshoe, tenor, type. Without (some weeks): amount, tenor, type.
        greenshoe = amount(rest[1]) if len(rest) >= 4 else None
        last = rest[2] if len(rest) >= 4 else rest[1]
        security, _, _, first = _security(last)
        tenor = None if security else _tenor(last)
        if security is None and tenor is None:
            continue
        offered.append(SdlOffered(on, state, amount(rest[0]) or 0.0, greenshoe, tenor, security, first))
    return offered


def calendar_quarter_total(html: str) -> float | None:
    """The quarter's expected total borrowing, from the release text ("expected to be ₹4,85,243 crore")."""
    text = parse_release(html).text
    m = re.search(r"expected to be\s*₹?\s*([\d,]+(?:\.\d+)?)\s*crore", text, re.IGNORECASE)
    return amount(m.group(1)) if m else None


def parse_calendar_html(html: str) -> list[SdlPlanned]:
    """A calendar whose table is in the release: rows start with an auction date, then the State rows."""
    release = parse_release(html)
    if release.body is None:
        return []
    planned: list[SdlPlanned] = []
    on: date | None = None
    for cells in table_rows(release.body):
        for cell in cells:
            found = dates_in(cell)
            if found and "(" in cell or (found and len(cells) >= 3):
                on = found[0]
                break
        if on is None or cells[0].lower().startswith("total"):
            continue
        if len(cells) >= 2 and (value := amount(cells[-1])) is not None and (state := state_name(cells[-2])):
            planned.append(SdlPlanned(on, None, state, value))
    return planned


_BUCKET = re.compile(r"^\s*(>\s*\d{1,2}|\d{1,2}\s*-\s*\d{1,2})\s*$")


def parse_calendar_pdf(body: bytes) -> list[SdlPlanned]:
    """A calendar annex (PDF): one table over several pages, with columns Auction Date, Settlement Date,
    Gross Amount, State/UT, [Maturity Bucket,] Amount. A cell left blank carries the one above."""
    import pdfplumber  # only the calendar needs it

    planned: list[SdlPlanned] = []
    on: date | None = None
    settles: date | None = None
    state: str | None = None
    columns: dict[str, int] = {}
    with pdfplumber.open(BytesIO(body)) as pdf:
        for page in pdf.pages:
            for table in page.extract_tables():
                for raw in table:
                    cells = [" ".join(str(c or "").split()) for c in raw]
                    lowered = [c.lower() for c in cells]
                    if any(c.startswith("auction date") for c in lowered):
                        columns = _annex_columns(lowered)
                        continue
                    if not columns or len(cells) <= max(columns.values()):
                        continue
                    if any(c.startswith("total") for c in lowered):
                        continue
                    found = _annex_date(cells[columns["auction"]])
                    if found is not None:
                        on, state = found, None
                        settles = _annex_date(cells[columns["settlement"]]) if "settlement" in columns else None
                    named = _states_in(cells[columns["state"]])
                    if named:
                        state = named[0]
                    value = amount(cells[columns["amount"]])
                    if on is None or state is None or value is None:
                        continue
                    bucket = None
                    if "bucket" in columns and _BUCKET.match(cells[columns["bucket"]]):
                        bucket = cells[columns["bucket"]].replace(" ", "")
                    planned.append(SdlPlanned(on, settles, state, value, bucket))
    return planned


def _annex_columns(header: list[str]) -> dict[str, int]:
    columns: dict[str, int] = {}
    for i, cell in enumerate(header):
        if cell.startswith("auction"):
            columns["auction"] = i
        elif cell.startswith("settlement"):
            columns["settlement"] = i
        elif cell.startswith("gross"):
            columns["gross"] = i
        elif cell.startswith("state"):
            columns["state"] = i
        elif "bucket" in cell or cell.startswith("maturity"):
            columns["bucket"] = i
        elif cell.startswith("amount"):
            columns["amount"] = i
    return columns if {"auction", "state", "amount"} <= columns.keys() else {}


_SHORT_DATE = re.compile(r"\b(\d{1,2})-([A-Za-z]{3})-(\d{2})\b")


def _annex_date(text: str) -> date | None:
    """ "January 05, 2027 (Tuesday)" or "05-Jan-27 (Tuesday)"."""
    found = dates_in(text)
    if found:
        return found[0]
    m = _SHORT_DATE.search(text)
    if m is None:
        return None
    full = dates_in(f"{m.group(1)}-{m.group(2)}-20{m.group(3)}")
    return full[0] if full else None


@dataclass(frozen=True)
class SdlLoan:
    """One loan in RBI's list of State Government Securities outstanding."""

    isin: str
    state: str
    security: str  # RBI's name, such as "7.14% ANDHRA SDL 2027"
    issued_on: date
    matures_on: date
    amount: float  # ₹ crore outstanding (stripped included)


@dataclass(frozen=True)
class SdlOutstanding:
    as_on: date
    loans: list[SdlLoan]
    total: float | None  # the list's own total, to check the rows against


class NotSdlOutstanding(ValueError):
    pass


_ISIN = re.compile(r"^IN[0-9A-Z]{10}$")


def _list_date(text: str) -> date | None:
    text = text.strip()
    for layout in ("%d-%b-%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, layout).date()
        except ValueError:
            continue
    found = dates_in(text)
    return found[0] if found else None


def parse_sdl_outstanding(text: str) -> SdlOutstanding:
    """RBI's "List of State Government Securities outstanding as on <date>", saved as CSV: Sr. No., ISIN,
    State Government, Nomenclature, Date of issue, Date of maturity, Outstanding Stock (₹ crore)."""
    rows = list(csv.reader(StringIO(text.lstrip("\ufeff"))))
    title = " ".join(" ".join(r) for r in rows[:3])
    m = re.search(r"outstanding\s+as\s+on\s+(.{6,30}?\d{4})", title, re.IGNORECASE)
    if m is None or "state government" not in title.lower() or not dates_in(m.group(1)):
        raise NotSdlOutstanding("not the list of State Government Securities outstanding")
    as_on = dates_in(m.group(1))[0]
    loans: list[SdlLoan] = []
    total: float | None = None
    for row in rows:
        cells = [c.strip() for c in row]
        if any(c.lower() == "total" for c in cells):
            total = next((v for c in reversed(cells) if (v := amount(c)) is not None), None)
            continue
        if len(cells) < 7 or not _ISIN.match(cells[1]):
            continue
        state = state_name(cells[2]) or " ".join(cells[2].split()).title()
        issued, matures, value = _list_date(cells[4]), _list_date(cells[5]), amount(cells[6])
        if issued is None or matures is None or value is None:
            continue
        loans.append(SdlLoan(cells[1], state, " ".join(cells[3].split()), issued, matures, value))
    if not loans:
        raise NotSdlOutstanding("no loans in the list")
    return SdlOutstanding(as_on, loans, total)
