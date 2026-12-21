"""Government operations that move the Centre's cash at RBI: G-sec buybacks, switches and RBI's
surplus transfer. Each notice keeps its date, title, text and the rupee amounts named in it, so the
amounts can be read without fetching the page again.

A buyback pays holders from the Centre's cash (cash out on settlement). A switch swaps one security
for another and moves little cash, but changes when redemptions fall due. RBI's surplus transfer
pays the Centre (cash in). Announcements and results are both kept: the result gives the accepted
amount, the announcement the settlement date.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from indiaopendata.liquidity.parse.common import dates_in
from indiaopendata.liquidity.parse.release import parse_release

MAX_TEXT = 6000
_CRORE = re.compile(r"(?:₹|Rs\.?|INR)\s*([\d,]+(?:\.\d+)?)\s*(lakh\s+)?crore", re.I)


@dataclass(frozen=True)
class GovNotice:
    title: str
    released_on: date | None
    result: bool  # a result of an auction, not its announcement
    amounts_crore: list[float]  # every rupee amount in the text, in the order written
    dates: list[date]  # every date in the text after the release date, in the order written
    text: str


def parse_notice(html: str) -> GovNotice | None:
    release = parse_release(html)
    if not release.title:
        return None
    amounts = []
    for match in _CRORE.finditer(release.text):
        value = float(match.group(1).replace(",", ""))
        amounts.append(value * 100000 if match.group(2) else value)
    found = [d for d in dates_in(release.text) if release.released_on is None or d >= release.released_on]
    return GovNotice(
        title=release.title,
        released_on=release.released_on,
        result="result" in release.title.lower(),
        amounts_crore=amounts,
        dates=found,
        text=release.text[:MAX_TEXT],
    )
