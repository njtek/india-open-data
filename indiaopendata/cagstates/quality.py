"""Quality of each state's revenue and spending, from the actuals in CAG's year-end (March) reports.

python -m indiaopendata.cagstates.quality --data mirror/cag-states

Reads `parsed/mki.jsonl` and writes:
- `derived/quality_by_year.csv`: per state and fiscal year, each measure below (blank where the report does
  not print the lines it needs). Most need the line items CAG prints from 2018-19 on.
- `derived/quality_scores.csv`: per state, each measure's mean over `FIRST_YEAR` onward, its percentile among
  states (100 = best), and two scores, `revenue_score` and `spending_score`, the weighted mean of their
  measures' percentiles, with `revenue_rank` and `spending_rank` (1 = best). Own revenue share carries half
  the revenue score; the other measures count equally. A state needs all but one measure of a score.

Revenue measures (share of revenue receipts unless said):
- `own_revenue_share` (own tax and non-tax), higher is better.
- `grant_share` (grants from the Centre), lower is better.
- `own_tax_growth`, yearly compound growth of own tax over the years held, higher is better.
- `tax_spread`, 1 minus the Herfindahl index of own tax across GST, stamps and registration, land revenue,
  sales tax, state excise and other taxes: how evenly own tax comes from its sources, higher is better.
Spending measures:
- `capex_share`, capital spending as a share of total spending, higher is better.
- `committed_share`, salaries, pension and interest as a share of revenue receipts, lower is better.
- `interest_share`, interest as a share of revenue receipts, lower is better.
- `subsidy_share`, subsidies as a share of revenue spending, lower is better.
- `capex_to_deficit`, capital spending over the fiscal deficit (how much borrowing pays for assets),
  capped at 2, higher is better. The deficit is worked out from the spending and receipt lines, since
  reports print it with either sign. Blank in a year with no deficit.
- `capex_delivery`, capital spending actual over its Budget Estimate, higher is better.

Small and special-category states rely on grants by design, so their revenue score reflects how their
finances are built as much as their own effort.
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
from pathlib import Path

from indiaopendata.cagstates.score import _pair, revenue_lines, year_end_reports

FIRST_YEAR = "2018-19"
TAX_PARTS = ("gst", "stamps_registration", "land_revenue", "sales_tax", "state_excise", "other_taxes")
REVENUE = {"own_revenue_share": 1, "grant_share": -1, "own_tax_growth": 1, "tax_spread": 1}
# Own revenue share carries half the revenue score; every other measure counts equally within its score.
WEIGHTS = {"own_revenue_share": 3.0}
SPENDING = {
    "capex_share": 1,
    "committed_share": -1,
    "interest_share": -1,
    "subsidy_share": -1,
    "capex_to_deficit": 1,
    "capex_delivery": 1,
}


def _ratio(a: float | None, b: float | None) -> float | None:
    return None if a is None or not b or b <= 0 else a / b


def _actual(items: dict, key: str) -> float | None:
    pair = _pair(items, key)
    return None if pair is None else pair[1]


def _reported(items: dict, key: str) -> float | None:
    """The actual, or None when the report prints the line as nil both budgeted and spent (not reported)."""
    pair = _pair(items, key)
    return None if pair is None or pair == (0.0, 0.0) else pair[1]


def year_measures(items: dict) -> dict[str, float | None]:
    lines = revenue_lines(items)
    rr = lines.get("revenue_receipts", (None, None))[1]
    own_tax = lines.get("own_tax", (None, None))[1]
    own = lines.get("own_revenue", (None, None))[1]
    grants = lines.get("grants", (None, None))[1]
    parts = [_actual(items, k) for k in TAX_PARTS]
    spread = None
    if own_tax and own_tax > 0 and all(p is not None and p >= 0 for p in parts):
        total = sum(parts)  # type: ignore[arg-type]
        if abs(total - own_tax) <= 0.1 * own_tax:  # the parts must add up to own tax
            spread = 1 - sum((p / total) ** 2 for p in parts)  # type: ignore[operator]
    capex, rev_exp = _actual(items, "capital_expenditure"), _actual(items, "revenue_expenditure")
    total_exp = _actual(items, "total_expenditure")
    if total_exp is None and capex is not None and rev_exp is not None:
        total_exp = capex + rev_exp
    salaries, pension, interest = (_actual(items, k) for k in ("salaries", "pension", "interest"))
    committed = None if None in (salaries, pension, interest) else salaries + pension + interest  # type: ignore[operator]
    deficit = fiscal_deficit(items, rr, total_exp)
    capex_pair = _pair(items, "capital_expenditure")
    to_deficit = None
    if capex is not None and deficit is not None and deficit > 0:
        to_deficit = min(capex / deficit, 2.0)
    delivery = _ratio(capex_pair[1], capex_pair[0]) if capex_pair else None
    if delivery is not None and not 0.2 <= delivery <= 2.0:
        delivery = None  # a misread, not a delivery rate
    return {
        "own_revenue_share": _ratio(own, rr),
        "grant_share": _ratio(grants, rr),
        "tax_spread": spread,
        "capex_share": _ratio(capex, total_exp),
        "committed_share": _ratio(committed, rr),
        "interest_share": _ratio(interest, rr),
        "subsidy_share": _ratio(_reported(items, "subsidy"), rev_exp),
        "capex_to_deficit": to_deficit,
        "capex_delivery": delivery,
        "_own_tax": own_tax,
    }


def fiscal_deficit(items: dict, rr: float | None, total_exp: float | None) -> float | None:
    """Spending and net lending less revenue and non-debt capital receipts, from the lines themselves:
    reports print the deficit with either sign."""
    if rr is None or total_exp is None:
        return None
    loans = _actual(items, "loans_advances") or 0.0
    non_debt = (_actual(items, "loan_recoveries") or 0.0) + (_actual(items, "other_capital_receipts") or 0.0)
    return total_exp + loans - rr - non_debt


def by_year(records: list[dict]) -> list[dict]:
    out = []
    for (state, year), r in sorted(year_end_reports(records).items()):
        out.append({"state": state, "fiscal_year": year, "report": r["report"], **year_measures(r["items"])})
    return out


def _growth(rows: list[dict]) -> float | None:
    held = [(int(r["fiscal_year"][:4]), r["_own_tax"]) for r in rows if r["_own_tax"] and r["_own_tax"] > 0]
    if len(held) < 3:
        return None
    (y0, v0), (y1, v1) = held[0], held[-1]
    return (v1 / v0) ** (1 / (y1 - y0)) - 1 if y1 > y0 else None


def _percentiles(values: dict[str, float], direction: int) -> dict[str, float]:
    """0 to 100 across states, 100 = best. Ties share the mean rank."""
    states = sorted(values, key=lambda s: direction * values[s])
    if len(states) == 1:
        return {states[0]: 100.0}
    out = {}
    for s in states:
        same = [i for i, t in enumerate(states) if values[t] == values[s]]
        out[s] = round(statistics.fmean(same) / (len(states) - 1) * 100, 1)
    return out


def scores(years: list[dict], first_year: str = FIRST_YEAR) -> list[dict]:
    window: dict[str, list[dict]] = {}
    for row in years:
        if row["fiscal_year"] >= first_year:
            window.setdefault(row["state"], []).append(row)
    means: dict[str, dict[str, float]] = {}
    for state, rows in window.items():
        m: dict[str, float] = {}
        for key in (*REVENUE, *SPENDING):
            if key == "own_tax_growth":
                g = _growth(rows)
                if g is not None:
                    m[key] = g
                continue
            vals = [r[key] for r in rows if r.get(key) is not None]
            if len(vals) >= 2:
                m[key] = statistics.fmean(vals)
        means[state] = m
    pct: dict[str, dict[str, float]] = {s: {} for s in means}
    for key, direction in {**REVENUE, **SPENDING}.items():
        held = {s: m[key] for s, m in means.items() if key in m}
        for s, p in _percentiles(held, direction).items():
            pct[s][key] = p
    out = []
    for state, m in means.items():
        row: dict[str, object] = {"state": state, "years": len(window[state])}
        for key in (*REVENUE, *SPENDING):
            row[key] = round(m[key], 4) if key in m else ""
            row[f"{key}_pct"] = pct[state].get(key, "")
        for name, group in (("revenue", REVENUE), ("spending", SPENDING)):
            got = [k for k in group if k in pct[state]]
            weight = sum(WEIGHTS.get(k, 1.0) for k in got)
            score = sum(pct[state][k] * WEIGHTS.get(k, 1.0) for k in got) / weight if got else 0.0
            row[f"{name}_score"] = round(score, 1) if len(got) >= len(group) - 1 else ""
            row[f"{name}_measures"] = len(got)
        out.append(row)
    for name in ("revenue", "spending"):
        ranked = sorted((r for r in out if r[f"{name}_score"] != ""), key=lambda r: -r[f"{name}_score"])  # type: ignore[operator]
        for i, r in enumerate(ranked, start=1):
            r[f"{name}_rank"] = i
        for r in out:
            r.setdefault(f"{name}_rank", "")
    out.sort(key=lambda r: (r["revenue_rank"] == "", r["revenue_rank"]))
    return out


def _write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = [k for k in rows[0] if not k.startswith("_")] if rows else []
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {k: (round(v, 4) if isinstance(v, float) else ("" if v is None else v)) for k, v in row.items()}
            )


def build(data: Path) -> dict[str, object]:
    path = data / "parsed" / "mki.jsonl"
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    years = by_year(records)
    sc = scores(years)
    _write_csv(data / "derived" / "quality_by_year.csv", years)
    _write_csv(data / "derived" / "quality_scores.csv", sc)
    return {"state_years": len(years), "states_scored": sum(1 for r in sc if r["revenue_score"] != "")}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, required=True)
    args = ap.parse_args(argv)
    print(json.dumps(build(args.data)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
