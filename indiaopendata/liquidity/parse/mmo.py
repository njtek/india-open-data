"""Read RBI's daily Money Market Operations release.

The rows this reads, as RBI labels them (₹ crore):

- F. Net liquidity injected (outstanding including today's operations) [injection (+)/absorption (-)]
- E. Net liquidity injected from outstanding operations
- D. Standing Liquidity Facility (SLF) availed from RBI
- G. (i) Cash balances with RBI as on <date>
- G. (ii) Average daily cash reserve requirement for the fortnight ending <date>
- H. Government of India surplus cash balance reckoned for auction as on <date>
- I. Net durable liquidity [surplus (+)/deficit (-)] as on <date>

Rows under "Outstanding Operations" (and today's operations with a tenor above one day) are kept
with their maturity dates, because their unwinding is a known future liquidity flow.

Labels have changed over the years, so matching uses key words, not row letters.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from indiaopendata.liquidity.parse.common import amount, dates_in, first_date, last_amount, table_rows
from indiaopendata.liquidity.parse.release import parse_release

_TITLE_DATE = re.compile(r"money market operations as on (.+)$", re.IGNORECASE)


@dataclass(frozen=True)
class Operation:
    """One RBI liquidity operation with a known maturity. Amount is RBI's own (always positive)."""

    kind: str  # repo, reverse_repo, msf, sdf
    amount: float
    maturity: date
    tenor_days: int | None
    rate: float | None


@dataclass
class MoneyMarketOperations:
    as_on: date
    released_on: date | None
    net_liquidity_injected: float | None = None
    net_from_outstanding: float | None = None
    net_from_today: float | None = None
    slf: float | None = None
    cash_balances: float | None = None
    cash_balances_on: date | None = None
    reserve_requirement: float | None = None
    fortnight_ending: date | None = None
    gcb_surplus_reckoned: float | None = None
    net_durable_liquidity: float | None = None
    durable_as_on: date | None = None
    operations: list[Operation] = field(default_factory=list)

    @property
    def liquidity_surplus(self) -> float | None:
        """Net LAF position with RBI's sign flipped: surplus (+), deficit (-)."""
        return None if self.net_liquidity_injected is None else -self.net_liquidity_injected

    @property
    def excess_reserves(self) -> float | None:
        if self.cash_balances is None or self.reserve_requirement is None:
            return None
        return self.cash_balances - self.reserve_requirement


class NotMoneyMarketOperations(ValueError):
    pass


def parse_mmo(html: str) -> MoneyMarketOperations:
    release = parse_release(html)
    match = _TITLE_DATE.search(release.title)
    as_on = first_date(match.group(1)) if match else None
    if as_on is None or release.body is None:
        raise NotMoneyMarketOperations(f"Not a Money Market Operations release: {release.title!r}")
    record = MoneyMarketOperations(as_on=as_on, released_on=release.released_on)
    section = ""
    op_label = ""
    for cells in map(_fold, table_rows(release.body)):
        label = cells[0].lower()
        joined = " ".join(cells)
        lowered = joined.lower()
        if "today" in label and "operation" in label and "net" not in label:
            section, op_label = "today", ""
            continue
        if "outstanding operation" in label and "net" not in label:
            section, op_label = "outstanding", ""
            continue
        if "net liquidity injected" in lowered:
            value = last_amount(cells)
            if "including today" in lowered:
                record.net_liquidity_injected = value
            elif "outstanding" in lowered:
                record.net_from_outstanding = value
            elif "today" in lowered:
                record.net_from_today = value
            section = ""
            continue
        if "standing liquidity facilit" in lowered:
            record.slf = last_amount(cells)
            continue
        if "cash balances with rbi" in lowered:
            record.cash_balances = last_amount(cells)
            record.cash_balances_on = _first(dates_in(joined))
            continue
        if "cash reserve requirement" in lowered:
            record.reserve_requirement = last_amount(cells)
            record.fortnight_ending = _first(dates_in(joined))
            continue
        if "surplus cash balance" in lowered:
            record.gcb_surplus_reckoned = last_amount(cells)
            continue
        if "net durable liquidity" in lowered:
            record.net_durable_liquidity = last_amount(cells)
            record.durable_as_on = _first(dates_in(joined))
            continue
        if section:
            op_label = _op_kind(label) or op_label
            operation = _operation(op_label, cells, record.as_on, section)
            if operation is not None:
                record.operations.append(operation)
    return record


_MARK = re.compile(r"^(?:[A-Za-z]|[IVX]+|\d{1,2})\.?$")


def _fold(cells: list[str]) -> list[str]:
    """The new site (2027) puts a row's number ("C.", "II", "3") and blank indents in cells of their own:
    join them to the label, as the old site had it ("3. MSF#"), so the label is the first cell again."""
    i = 0
    while i < len(cells) - 1 and (not cells[i] or _MARK.match(cells[i])):
        i += 1
    if i == 0:
        return cells
    if dates_in(cells[i]) or amount(cells[i]) is not None:  # a further row of the operation above
        return ["", *cells[i:]]
    return [" ".join(c for c in cells[: i + 1] if c), *cells[i + 1 :]]


def _op_kind(label: str) -> str | None:
    text = re.sub(r"[^a-z ]", " ", label)
    if "reverse repo" in text or "vrrr" in text.split():
        return "reverse_repo"
    if "msf" in text.split() or "marginal standing" in text:
        return "msf"
    if "sdf" in text.split() or "standing deposit" in text:
        return "sdf"
    if "repo" in text.split() or "vrr" in text.split():
        return "repo"
    return None


def _operation(kind: str, cells: list[str], as_on: date, section: str) -> Operation | None:
    """An operation row: auction date, tenor, maturity date, amount, rate. Overnight operations done
    today are left out: they unwind tomorrow and are not a forecast input."""
    if not kind:
        return None
    found = dates_in(" ".join(cells[1:]))
    if len(found) < 2:
        return None
    maturity = found[-1]
    numbers = [amount(c) for c in cells[1:]]
    numbers = [n for n in numbers if n is not None]
    if len(numbers) < 2:
        return None
    tenor = int(numbers[0]) if numbers[0] == int(numbers[0]) and len(numbers) >= 3 else None
    value, rate = numbers[-2], numbers[-1]
    if value <= 0 or maturity <= as_on:
        return None
    if section == "today" and (maturity - as_on).days <= 3 and (tenor is None or tenor <= 3):
        return None
    return Operation(kind=kind, amount=value, maturity=maturity, tenor_days=tenor, rate=rate)


def _first(values: list[date]) -> date | None:
    return values[0] if values else None
