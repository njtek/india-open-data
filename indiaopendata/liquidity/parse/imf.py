"""RBI's net forward book from the IMF's copy of RBI's reserves template (IRFCL).

RBI sends the IMF the same monthly template it used to post on its own site (the SDDS template), and the
IMF serves it through its data API. So the forward book no longer hangs on RBI's website, which changed
on January 1, 2027. Section II item 2 of the template gives forwards and futures by residual maturity,
short and long positions apart; the memorandum gives those with more than a year to run. The IMF's
values are US dollars; they are kept in US$ million, the unit of RBI's own tables.
"""

from __future__ import annotations

import csv
import io
from calendar import monthrange
from collections import defaultdict
from datetime import date

from indiaopendata.liquidity.parse.forwards import ForwardBook

# IMF indicator: the bucket it adds to. Short (SHP) and long (LP) positions add up to the net.
SERIES = {
    "IRFCLDT2_IRFCL1_SUTM_SHP_USD": "up_to_1m",
    "IRFCLDT2_IRFCL1_SUTM_IN_LP_USD": "up_to_1m",
    "IRFCLDT2_IRFCL1_SM1MUT3M_SHP_USD": "m1_to_3m",
    "IRFCLDT2_IRFCL1_SM1MUT3M_LP_USD": "m1_to_3m",
    "IRFCLDT2_IRFCL1_SM3MUTY_SHP_USD": "m3_to_1y",
    "IRFCLDT2_IRFCL1_SM3MUTY_IN_LP_USD": "m3_to_1y",
    "IRFCLDT4_IRFCLU96_RMGT1Y_A_USD": "over_1y",
}
SHORT = {k for k in SERIES if k.endswith("_SHP_USD")}
BUCKETS = ("up_to_1m", "m1_to_3m", "m3_to_1y")


class NotImfData(ValueError):
    pass


def _month_end(period: str) -> date:
    year, month = period.replace("-M", "-").split("-")[:2]
    y, m = int(year), int(month)
    return date(y, m, monthrange(y, m)[1])


def parse_imf_forwards(text: str) -> list[ForwardBook]:
    """Month-end net forward books, oldest first. A month needs the short position of all three buckets
    up to a year; a missing long position counts as none. `released_on` is left for the crawl to set."""
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or "INDICATOR" not in reader.fieldnames or "OBS_VALUE" not in reader.fieldnames:
        raise NotImfData("not the IMF's SDMX CSV")
    sums: dict[date, dict[str, float]] = defaultdict(dict)
    shorts: dict[date, set[str]] = defaultdict(set)
    for row in reader:
        indicator = (row.get("INDICATOR") or "").split(":")[0]
        field = SERIES.get(indicator)
        value = (row.get("OBS_VALUE") or "").strip()
        if field is None or not value or row.get("COUNTRY", "IND") != "IND":
            continue
        month = _month_end(row["TIME_PERIOD"])
        sums[month][field] = sums[month].get(field, 0.0) + float(value) / 1e6
        if indicator in SHORT:
            shorts[month].add(field)
    books = []
    for month in sorted(sums):
        if not set(BUCKETS) <= shorts[month]:
            continue
        v = sums[month]
        books.append(
            ForwardBook(
                month, None, *(round(v[b], 1) for b in BUCKETS), round(v["over_1y"], 1) if "over_1y" in v else None
            )
        )
    return books
