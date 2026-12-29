"""Read the first table of CAG's Monthly Key Indicators: Budget Estimate and actual to date, line by line.

python -m indiaopendata.cagstates.mki --data mirror/cag-states

Writes `parsed/mki.jsonl`: one record per state and report, with the report's `fiscal_year`, `month`
("2026-05"), `report` (`monthly`, `march_pre`, `march_sup` or `march`), the source document's address and
`items`: {item: {"be": crore, "actual": crore}}. Items are named below (`ITEMS`); a line the parser does not
know is kept under `other` with its printed description, so nothing on the page is dropped.

The text comes from `text/`, written by the crawler. Figures are in rupees crore; a report printed in
lakh is converted.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), start=1)}
NUMBER = re.compile(r"^\(?-?[\d,]*\.?\d+\)?$")

# (item, section it must fall in, pattern on the cleaned description). First match wins, in this order.
RULES: list[tuple[str, str, str]] = [
    ("revenue_receipts", "top", r"^revenue receipts"),
    ("tax_revenue", "receipts", r"^tax revenue"),
    ("gst", "receipts", r"goods and services? tax|^gst"),
    ("stamps_registration", "receipts", r"stamps"),
    ("land_revenue", "receipts", r"land revenue"),
    ("sales_tax", "receipts", r"sales tax|taxes on sales|vat"),
    ("state_excise", "receipts", r"state excise"),
    ("union_tax_share", "receipts", r"share of union tax|union taxes"),
    ("other_taxes", "receipts", r"other tax"),
    ("non_tax_revenue", "receipts", r"non[- ]?tax"),
    ("grants", "receipts", r"grants?[- ]in[- ]aid|^grants"),
    ("capital_receipts", "top", r"^capital receipts"),
    ("loan_recoveries", "capital", r"recover"),
    ("other_capital_receipts", "capital", r"^other receipts"),
    ("borrowings", "capital", r"borrowing"),
    ("total_receipts", "top", r"^total receipts"),
    ("revenue_expenditure", "top", r"^revenue expenditure"),
    ("rev_exp_other", "revexp", r"expenditure on revenue account|^revenue account"),
    ("interest", "revexp", r"interest"),
    ("salaries", "revexp", r"salar"),
    ("pension", "revexp", r"pension"),
    ("subsidy", "revexp", r"subsid"),
    ("capital_expenditure", "top", r"^capital expenditure"),
    ("capex_capital_account", "capexp", r"capital account"),
    ("capex_salaries", "capexp", r"salar"),
    ("sector_expenditure", "top", r"^sector ?wise"),
    ("general_sector", "sector", r"^general"),
    ("social_sector", "sector", r"^social"),
    ("economic_sector", "sector", r"^economic"),
    ("sector_grants", "sector", r"grants?"),
    ("total_expenditure", "top", r"^total expenditure"),
    ("loans_advances", "top", r"^loans and advances"),
    ("revenue_balance", "top", r"^revenue (surplus|deficit)"),
    ("fiscal_balance", "top", r"^fiscal (surplus|deficit)"),
    ("primary_balance", "top", r"^primary (deficit|surplus)"),
]
SECTION_OF = {
    "revenue_receipts": "receipts",
    "capital_receipts": "capital",
    "total_receipts": "top",
    "revenue_expenditure": "revexp",
    "capital_expenditure": "capexp",
    "sector_expenditure": "sector",
    "total_expenditure": "top",
}
ITEMS = [rule[0] for rule in RULES]


def _clean(desc: str) -> str:
    desc = desc.lower().replace("’", "'")
    desc = re.sub(r"^\s*(sl\.?\s*)?\(?\d{1,2}\)?\.?\s+", "", desc)  # serial number
    desc = re.sub(r"^\s*\(?([a-h]|i{1,3}|iv|vi{0,3}|ix|x)\)\s*", "", desc)  # a) i) (ii)
    desc = re.sub(r"^\s*\(([a-h]|i{1,3}|iv|vi{0,3})\)\s*", "", desc)
    return " ".join(desc.split())


def _number(cell: str) -> float:
    cell = cell.replace(",", "")
    negative = cell.startswith("(") and cell.endswith(")")
    value = float(cell.strip("()"))
    return -value if negative else value


def split_line(line: str) -> tuple[str, list[float]]:
    """("description", [numbers at the end]) for one printed line."""
    tokens = line.split()
    numbers: list[float] = []
    while len(tokens) > 1 and NUMBER.match(tokens[-1]):
        numbers.insert(0, _number(tokens.pop()))
    return " ".join(tokens), numbers


def first_table(text: str) -> str:
    """The text up to the end of the first table (the line about the primary deficit), or the first page."""
    page = text.split("\f")[0]
    match = re.search(r"primary\s+(deficit|surplus)[^\n]*\n", text, re.I)
    if match and match.end() > len(page):
        return text[: match.end() + 200]
    return page


def parse_items(text: str) -> dict[str, dict[str, float]]:
    """{item: {"be", "actual"}} from the report's first table. Unknown lines go under `other`."""
    table = first_table(text)
    scale = 0.01 if re.search(r"in\s+lakh", table[:1500], re.I) else 1.0
    items: dict[str, dict[str, float]] = {}
    other: dict[str, dict[str, float]] = {}
    section = "top"
    last_sector = ""
    for raw in table.splitlines():
        desc, numbers = split_line(raw)
        clean = _clean(desc)
        if len(numbers) < 2 or not clean or not re.search(r"[a-z]{3}", clean):
            continue
        be, actual = numbers[0] * scale, numbers[1] * scale
        item = None
        if section == "sector" and clean in ("revenue", "capital") and last_sector:
            item = f"{last_sector}_{clean}"
        for name, where, pattern in [] if item else RULES:
            if where in ("top", section) and name not in items and re.search(pattern, clean):
                item = name
                break
        if item is None:
            other.setdefault(clean[:80], {"be": round(be, 2), "actual": round(actual, 2)})
            continue
        items[item] = {"be": round(be, 2), "actual": round(actual, 2)}
        section = SECTION_OF.get(item, section)
        if item.endswith("_sector") and item != "sector_expenditure":
            last_sector = item.removesuffix("_sector")
    if other:
        items["other"] = other  # type: ignore[assignment]
    return items


def report_kind(label: str) -> str:
    low = label.lower().replace(" ", "")
    if not low.startswith("march"):
        return "monthly"
    if "sup" in low:
        return "march_sup"
    if "pre" in low or "prl" in low:
        return "march_pre"
    return "march"


def month_of(label: str, fiscal_year: str) -> str:
    """ "March(Pre), 2025" -> "2025-03"; falls back on the fiscal year when the label has no year."""
    match = re.match(r"\s*([A-Za-z]{3})", label)
    year = re.search(r"(20\d\d|19\d\d)", label)
    if not match or match[1].lower() not in MONTHS:
        return ""
    month = MONTHS[match[1].lower()]
    if year:
        return f"{year[1]}-{month:02d}"
    if fiscal_year:
        start = int(fiscal_year[:4])
        return f"{start + (1 if month <= 3 else 0)}-{month:02d}"
    return ""


def build(data: Path) -> dict[str, object]:
    docs = [json.loads(line) for line in (data / "documents.jsonl").read_text(encoding="utf-8").splitlines() if line]
    out = []
    empty = 0
    for doc in docs:
        if doc.get("tab") != "mki" or not doc.get("text"):
            continue
        text = (data / doc["text"]).read_text(encoding="utf-8")
        items = parse_items(text)
        if "revenue_receipts" not in items and "total_receipts" not in items:
            empty += 1
        out.append(
            {
                "state": doc["state"],
                "state_id": doc["state_id"],
                "fiscal_year": doc["fiscal_year"],
                "label": doc["label"],
                "month": month_of(doc["label"], doc["fiscal_year"]),
                "report": report_kind(doc["label"]),
                "url": doc["url"],
                "text": doc["text"],
                "items": items,
            }
        )
    out.sort(key=lambda r: (r["state"], r["month"], r["report"], r["url"]))
    (data / "parsed").mkdir(parents=True, exist_ok=True)
    lines = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in out)
    (data / "parsed" / "mki.jsonl").write_text(lines, encoding="utf-8")
    return {"reports": len(out), "reports_without_receipts": empty}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, required=True)
    args = ap.parse_args(argv)
    summary = build(args.data)
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
