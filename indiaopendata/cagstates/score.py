"""How close each state's Budget Estimate of revenue comes to the year's actual, from CAG's March reports.

python -m indiaopendata.cagstates.score --data mirror/cag-states

Reads `parsed/mki.jsonl` and writes:
- `derived/forecast_errors.csv`: per state, fiscal year and revenue line, the Budget Estimate, the actual
  for the full year and the error, (actual - BE) / BE in percent. Positive means revenue beat the budget.
- `derived/forecast_scores.csv`: per state and revenue line, over the years held: `years`, `bias` (mean
  error), `mae` (mean absolute error), `median_abs`, `spread` (standard deviation of the error), `worst` (largest miss)
  and `rank` (1 = smallest mean absolute error). 2020-21 (the pandemic year) and the years a state was
  split (Andhra Pradesh and Telangana 2014-15, Jammu and Kashmir 2019-20) are left out of the scores.

The full-year actual is taken from the latest year-end report for that year: the supplementary March
report when CAG has issued one, else the preliminary one. These are CAG's monthly figures, before the
audited Finance Accounts.

Revenue lines: `revenue_receipts` (all), `own_tax` (tax revenue less the share of Union taxes),
`non_tax`, `own_revenue` (own tax and non-tax), `union_tax_share`, `grants`, `central_transfers`
(share of Union taxes and grants).
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
from pathlib import Path

LINES = ("revenue_receipts", "own_revenue", "own_tax", "non_tax", "central_transfers", "union_tax_share", "grants")
REPORT_RANK = {"march_sup": 3, "march_pre": 2, "march": 1}
SKIP_YEARS = {"2020-21"}
# Years a state was split mid-year, so its budget covers a different territory from its accounts.
SPLIT_YEARS = {
    ("Andhra Pradesh", "2014-15"),
    ("Telangana", "2014-15"),
    ("Jammu and Kashmir State (Upto 30-Oct-2019)", "2019-20"),
}
PLAUSIBLE = (0.3, 3.0)  # actual / BE outside this is a parse or data error, not a forecast


def consistent(v: dict[str, float]) -> bool:
    """True unless the line's printed percentage of actual to BE disagrees with its two figures (a misread)."""
    if "pct" not in v or v["be"] <= 0:
        return True
    return abs(v["actual"] / v["be"] * 100 - v["pct"]) <= 1.5


def _pair(items: dict[str, dict[str, float]], key: str) -> tuple[float, float] | None:
    v = items.get(key)
    if not isinstance(v, dict) or "be" not in v or not consistent(v):
        return None
    return v["be"], v["actual"]


def _sum(*pairs: tuple[float, float] | None) -> tuple[float, float] | None:
    if any(p is None for p in pairs):
        return None
    return sum(p[0] for p in pairs), sum(p[1] for p in pairs)  # type: ignore[index]


def revenue_lines(items: dict[str, dict[str, float]]) -> dict[str, tuple[float, float]]:
    """The revenue lines scored. Where a report prints no total for revenue receipts, or no own-tax line,
    they are added up from their parts."""
    tax, share = _pair(items, "tax_revenue"), _pair(items, "union_tax_share")
    own_tax = _pair(items, "own_tax_revenue")
    if own_tax is None and tax and share:
        own_tax = (tax[0] - share[0], tax[1] - share[1])
    if tax is None and own_tax and share:
        tax = _sum(own_tax, share)
    non_tax, grants = _pair(items, "non_tax_revenue"), _pair(items, "grants")
    lines = {
        "revenue_receipts": _pair(items, "revenue_receipts") or _sum(tax, non_tax, grants),
        "own_tax": own_tax,
        "non_tax": non_tax,
        "own_revenue": _sum(own_tax, non_tax),
        "union_tax_share": share,
        "grants": grants,
        "central_transfers": _sum(share, grants),
    }
    return {k: v for k, v in lines.items() if v is not None}


def year_end_reports(records: list[dict]) -> dict[tuple[str, str], dict]:
    """{(state, fiscal year): the record of the year's latest year-end report}."""
    best: dict[tuple[str, str], dict] = {}
    for r in records:
        if r["report"] not in REPORT_RANK or not r["fiscal_year"] or r.get("wrong_state"):
            continue
        total = revenue_lines(r["items"]).get("revenue_receipts")
        if total is None:
            continue
        key = (r["state"], r["fiscal_year"])
        rank = (REPORT_RANK[r["report"]], len(r["items"]), total[1])
        if key not in best or rank > best[key]["_rank"]:
            best[key] = {**r, "_rank": rank}
    return best


def errors(records: list[dict]) -> list[dict]:
    out = []
    for (state, year), r in sorted(year_end_reports(records).items()):
        for line, (be, actual) in revenue_lines(r["items"]).items():
            if be <= 0 or not PLAUSIBLE[0] <= actual / be <= PLAUSIBLE[1]:
                continue
            out.append(
                {
                    "state": state,
                    "fiscal_year": year,
                    "line": line,
                    "be": round(be, 2),
                    "actual": round(actual, 2),
                    "error_pct": round((actual - be) / be * 100, 2),
                    "report": r["report"],
                    "url": r["url"],
                }
            )
    return out


def scores(rows: list[dict]) -> list[dict]:
    grouped: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        if row["fiscal_year"] not in SKIP_YEARS and (row["state"], row["fiscal_year"]) not in SPLIT_YEARS:
            grouped.setdefault((row["line"], row["state"]), []).append(row)
    out = []
    for (line, state), group in grouped.items():
        errs = [g["error_pct"] for g in group]
        worst = max(group, key=lambda g: abs(g["error_pct"]))
        out.append(
            {
                "line": line,
                "state": state,
                "years": len(errs),
                "first_year": min(g["fiscal_year"] for g in group),
                "last_year": max(g["fiscal_year"] for g in group),
                "bias": round(statistics.fmean(errs), 2),
                "mae": round(statistics.fmean(abs(e) for e in errs), 2),
                "median_abs": round(statistics.median(abs(e) for e in errs), 2),
                "spread": round(statistics.stdev(errs), 2) if len(errs) > 1 else 0.0,
                "worst": worst["error_pct"],
                "worst_year": worst["fiscal_year"],
            }
        )
    for line in LINES:
        ranked = sorted((s for s in out if s["line"] == line), key=lambda s: s["mae"])
        for i, s in enumerate(ranked, start=1):
            s["rank"] = i
    out.sort(key=lambda s: (LINES.index(s["line"]), s["rank"]))
    return out


def _write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        if not rows:
            return
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def build(data: Path) -> dict[str, object]:
    path = data / "parsed" / "mki.jsonl"
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    err = errors(records)
    sc = scores(err)
    _write_csv(data / "derived" / "forecast_errors.csv", err)
    _write_csv(data / "derived" / "forecast_scores.csv", sc)
    return {"state_years": len({(e["state"], e["fiscal_year"]) for e in err}), "scores": len(sc)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, required=True)
    args = ap.parse_args(argv)
    print(json.dumps(build(args.data)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
