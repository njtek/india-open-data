"""Monthly signals for the rupee into the `inr/` dataset, for FXForecaster's USD/INR models.

python -m indiaopendata.inr.pull --data mirror/inr

Files:
- `forward_book.csv`: RBI's net forward position in US dollars (millions), month end, from the IMF's copy of
  RBI's reserves template (IRFCL, the same SDDS template RBI publishes). Short positions are negative.
  `short_1y`, `long_1y` and `net_1y`: forwards and futures maturing within a year (template section II);
  `over_1y`: positions maturing after a year (memorandum section); `net_total`: the two together.
  The IMF series start in 2007 to 2010 and are rewritten whole on each run, since the IMF revises them.
- `fpi_monthly.csv`: net investment by foreign portfolio investors, INR crore, by calendar month, from NSDL's
  calendar-year reports (2002 on). `equity`, `debt` (all debt routes) and `total` (every route, mutual funds
  and AIFs included). The current month is partial: `up_to` gives the last day it covers.
- `raw/`: every distinct answer read: `imf_irfcl` (the IMF's CSV as served) and `nsdl/<year>` (every table cell
  of NSDL's page for that year, every route), one gzipped file per version (see `indiaopendata/raw.py`).
- `status.json`: when the run finished, whether each source worked, and the latest month held.

No key is needed for either source.
"""

from __future__ import annotations

import argparse
import csv
import html
import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path

from indiaopendata.raw import keep, keep_json
from indiaopendata.status import write_status

USER_AGENT = "india-open-data/0.1 (open mirror of public data; +https://github.com/njtek/india-open-data)"
IMF_URL = (
    "https://api.imf.org/external/sdmx/3.0/data/dataflow/IMF.STA/IRFCL/+/"
    "IND.IRFCLDT2_IRFCL1T_SHP_USD+IRFCLDT2_IRFCL1T_IN_LP_USD+IRFCLDT4_IRFCLU96_RMGT1Y_A_USD.*.M"
)
IMF_ACCEPT = "application/vnd.sdmx.data+csv;version=2.0.0"
IMF_SERIES = {
    "IRFCLDT2_IRFCL1T_SHP_USD": "short_1y",
    "IRFCLDT2_IRFCL1T_IN_LP_USD": "long_1y",
    "IRFCLDT4_IRFCLU96_RMGT1Y_A_USD": "over_1y",
}
NSDL_URL = "https://www.fpi.nsdl.co.in/web/Reports/Yearwise.aspx?RptType=6"
NSDL_FIRST_YEAR = 2002
MONTHS = ("January February March April May June July August September October November December").split()

Getter = Callable[[str, dict[str, str], bytes | None], str]


def http_get(url: str, headers: dict[str, str], body: bytes | None = None, tries: int = 3) -> str:
    request = urllib.request.Request(url, data=body, headers={"User-Agent": USER_AGENT, **headers})
    last = ""
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(request, timeout=90) as response:  # noqa: S310 - fixed hosts
                return response.read().decode("utf-8", "replace")
        except (urllib.error.URLError, TimeoutError) as exc:
            last = type(exc).__name__
            if isinstance(exc, urllib.error.HTTPError) and exc.code < 500:
                break
        time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"{urllib.parse.urlparse(url).netloc} failed after retries ({last})")


# ---- forward book (IMF IRFCL)


def parse_imf_csv(text: str) -> dict[str, dict[str, float]]:
    """{month "YYYY-MM": {field: USD millions}} from an SDMX-CSV answer with ids (no labels)."""
    out: dict[str, dict[str, float]] = {}
    for row in csv.DictReader(io.StringIO(text)):
        field = IMF_SERIES.get(row.get("INDICATOR", "").split(":")[0])
        match = re.fullmatch(r"(\d{4})-M(\d{2})", row.get("TIME_PERIOD", "").strip())
        if field is None or match is None:
            continue
        try:
            value = float(row["OBS_VALUE"])
        except (KeyError, ValueError):
            continue
        out.setdefault(f"{match[1]}-{match[2]}", {})[field] = round(value / 1e6, 1)  # USD to USD millions
    return out


def forward_rows(by_month: dict[str, dict[str, float]]) -> list[dict[str, str]]:
    rows = []
    for month in sorted(by_month):
        v = by_month[month]
        if "short_1y" not in v and "long_1y" not in v:
            continue
        net_1y = v.get("short_1y", 0.0) + v.get("long_1y", 0.0)
        row = {"month": month, **{k: _num(v.get(k)) for k in ("short_1y", "long_1y")}, "net_1y": _num(net_1y)}
        row["over_1y"] = _num(v.get("over_1y"))
        row["net_total"] = _num(net_1y + v["over_1y"]) if "over_1y" in v else ""
        rows.append(row)
    return rows


def _num(value: float | None) -> str:
    return "" if value is None else f"{value:.1f}"


# ---- FPI flows (NSDL)


def _cells(row_html: str) -> list[str]:
    cells = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row_html, re.S | re.I)
    return [" ".join(html.unescape(re.sub(r"<[^>]+>", " ", c)).split()) for c in cells]


def parse_nsdl_year(text: str, year: int) -> dict[str, dict[str, str]]:
    """{month "YYYY-MM": {"equity", "debt", "total" (INR crore), "up_to"}} from one calendar-year report.

    The table's month rows can be nested oddly, so the cells are read as one stream: each month name starts a
    row of numbers. The detailed header row says which of the first group's columns are debt (General Limit,
    VRR, FAR); older years have just Equity, Debt and Total.
    """
    cells = _cells(text)
    starts = [i for i, c in enumerate(cells[:-1]) if c == "Equity" and cells[i + 1].startswith("Debt")]
    detailed = [i for i in starts if cells[i + 1].startswith("Debt-")]  # the row that splits debt by route
    header = cells[(detailed or starts or [0])[0] :][:20]
    first_group = []
    for label in header:
        if label == "Equity" and first_group:
            break
        first_group.append(label)
    debt_idx = [i for i, label in enumerate(first_group) if label.startswith("Debt")] or [1]
    title = re.search(r"Calendar Year\s*-\s*(\d{4})", text)
    if title and int(title[1]) != year:
        raise RuntimeError(f"NSDL showed {title[1]} when {year} was asked for")
    up_to = re.search(r"up\s*to\s+(\d{1,2})[- ]([A-Za-z]{3})[- ](\d{4})", html.unescape(text))
    out: dict[str, dict[str, str]] = {}
    i = 0
    names = [c.rstrip("* ").strip() for c in cells]  # the current month reads "December **"
    while i < len(cells):
        if names[i] in MONTHS:
            nums = []
            j = i + 1
            while j < len(cells) and re.fullmatch(r"-?[\d,]+(\.\d+)?", cells[j]):
                nums.append(float(cells[j].replace(",", "")))
                j += 1
            if len(nums) >= 3:
                month = f"{year}-{MONTHS.index(names[i]) + 1:02d}"
                out[month] = {
                    "equity": f"{nums[0]:.0f}",
                    "debt": f"{sum(nums[k] for k in debt_idx if k < len(nums) - 1):.0f}",
                    "total": f"{nums[-1]:.0f}",
                    "up_to": "",
                }
            i = j
        else:
            i += 1
    if out and up_to and int(up_to[3]) == year:
        out[max(out)]["up_to"] = datetime.strptime(" ".join(up_to.groups()), "%d %b %Y").date().isoformat()
    return out


def fetch_nsdl_years(
    get: Getter, years: list[int], pause_s: float = 2.0, raw: Path | None = None
) -> dict[str, dict[str, str]]:
    """Reads the current year's page, then posts the year picker back for each other year. With `raw`, every
    table cell of each year's page (all routes, not just the three kept in the CSV) is kept there."""
    page = get(NSDL_URL, {}, None)
    hidden = dict(re.findall(r'<input type="hidden" name="([^"]+)" id="[^"]*" value="([^"]*)"', page))
    shown = re.search(r"Calendar Year\s*-\s*(\d{4})", page)
    out: dict[str, dict[str, str]] = {}
    for year in years:
        if shown and int(shown[1]) == year:
            text = page
        else:
            time.sleep(pause_s)
            body = urllib.parse.urlencode({**hidden, "ddl": str(year), "__EVENTTARGET": "ddl"}).encode()
            text = get(NSDL_URL, {"Content-Type": "application/x-www-form-urlencoded"}, body)
        rows = parse_nsdl_year(text, year)
        if raw is not None and rows:
            keep_json(raw, f"nsdl/{year}", {"year": year, "cells": _cells(text)})
        if not rows:
            raise RuntimeError(f"NSDL page for {year} had no month rows")
        out.update(rows)
    return out


# ---- files and run


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def write_csv(path: Path, rows: list[dict[str, str]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


FORWARD_FIELDS = ["month", "short_1y", "long_1y", "net_1y", "over_1y", "net_total"]
FPI_FIELDS = ["month", "equity", "debt", "total", "up_to"]


def run(data: Path, get: Getter, today: date, pause_s: float = 2.0) -> dict:
    notes, latest = {}, {}
    try:
        text = get(IMF_URL, {"Accept": IMF_ACCEPT}, None)
        keep(data / "raw", "imf_irfcl", text.encode("utf-8"), "csv")  # the IMF revises; each version is kept
        rows = forward_rows(parse_imf_csv(text))
        if not rows:
            raise RuntimeError("IMF returned no forward book rows")
        write_csv(data / "forward_book.csv", rows, FORWARD_FIELDS)
        latest["forward_book"] = rows[-1]["month"]
    except Exception as exc:  # network, refusal or format: record it and keep what is held
        notes["forward_book"] = str(exc) or type(exc).__name__
    try:
        kept = {r["month"]: r for r in read_csv(data / "fpi_monthly.csv")}
        first = NSDL_FIRST_YEAR if not kept else today.year - 1  # later runs read this year and last
        fresh = fetch_nsdl_years(get, list(range(first, today.year + 1)), pause_s, data / "raw")
        kept.update({m: {"month": m, **v} for m, v in fresh.items()})
        rows = [kept[m] for m in sorted(kept)]
        write_csv(data / "fpi_monthly.csv", rows, FPI_FIELDS)
        latest["fpi"] = rows[-1]["month"]
    except Exception as exc:  # noqa: BLE001
        notes["fpi"] = str(exc) or type(exc).__name__
    return write_status(
        data,
        not notes,
        sources={"forward_book": "IMF IRFCL (RBI reserves template)", "fpi": "NSDL FPI calendar-year reports"},
        latest_month=latest,
        note="; ".join(f"{k}: {v}" for k, v in notes.items()),
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("mirror/inr"))
    args = parser.parse_args(argv)
    status = run(args.data, http_get, datetime.now(UTC).date())
    print(json.dumps(status, indent=1))
    if not status["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
