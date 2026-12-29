"""Read the first table of CAG's Monthly Key Indicators: Budget Estimate and actual to date, line by line.

python -m indiaopendata.cagstates.mki --data mirror/cag-states

Writes `parsed/mki.jsonl`: one record per state and report, with the report's `fiscal_year`, `month`
("2026-05"), `report` (`monthly`, `march_pre`, `march_sup` or `march`), the source document's address and
`items`: {item: {"be": crore, "actual": crore, "pct": the printed percentage of actual to BE}}.
Items are named below (`ITEMS`); a line the parser does not know is kept under `other` with its
printed description, so nothing on the page is dropped.

The text comes from `text/`, written by the crawler. Figures are in rupees crore; a report printed in
lakh is converted.
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
from pathlib import Path

MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), start=1)}
NUMBER = re.compile(r"^\(?-?[\d,]*\.?\d+\)?$")

# (item, section it must fall in, pattern on the cleaned description). First match wins, in this order.
RULES: list[tuple[str, str, str]] = [
    ("revenue_receipts", "top", r"^revenue( receipts?)?$|^revenue[- ]?receipts?\b"),
    ("own_tax_revenue", "receipts", r"own tax"),
    ("tax_revenue", "receipts", r"^tax\.? reve?n?u?"),
    ("gst", "receipts", r"goods and services? tax|^gst"),
    ("stamps_registration", "receipts", r"stamps"),
    ("land_revenue", "receipts", r"land revenue"),
    ("sales_tax", "receipts", r"sales tax|taxes on sales|vat"),
    ("state_excise", "receipts", r"state excise"),
    ("union_tax_share", "receipts", r"share (of|in) (union|central) tax|union taxes|central taxes"),
    ("other_taxes", "receipts", r"other tax"),
    ("non_tax_revenue", "receipts", r"non-?tax"),
    ("grants", "receipts", r"grants?[- ]?in[- ]?a?i?d?|^grants?\b"),
    ("capital_receipts", "top", r"^capital[- ]?receipts?"),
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
    desc = re.sub(r"\s*[\u00ad\u2010\u2013\u2014-]+\s*", "-", desc)  # soft hyphen, dashes
    desc = re.sub(r"^\s*(sl\.?\s*)?\(?\d{1,2}\)?\.?\s*(?=[a-z(])", "", desc)  # serial number: "1 ", "1.", "(1)"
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
    tokens = [t.rstrip("%") for t in line.split() if t != "%"]
    numbers: list[float] = []
    while tokens and NUMBER.match(tokens[-1]):
        numbers.insert(0, _number(tokens.pop()))
    return " ".join(tokens), numbers


def first_table(text: str) -> str:
    """The lines of the key indicators table: from a little above the first "Revenue Receipts" line that has
    figures near it (cover letters and title pages come first in some reports) to the primary balance line."""
    lines = text.replace("\f", "\n").splitlines()
    start = None
    for i, line in enumerate(lines):
        if re.search(r"revenue\s+receipts?|^\s*\(?1\)?\.?\s*revenue\s*$", line, re.I):
            if any(len(split_line(x)[1]) >= 2 for x in lines[i : i + 8]):
                start = i
                break
    if start is None:
        return ""
    end = len(lines)
    for j in range(start, min(len(lines), start + 140)):
        if re.search(r"primary\s+(deficit|surplus|balance)", lines[j], re.I):
            end = j + 3
            break
    else:
        end = min(len(lines), start + 90)
    return "\n".join(lines[max(0, start - 20) : end])


def state_named(text: str) -> str | None:
    """The state the report says it is for ("Government of Gujarat"), lower case, or None."""
    match = re.search(
        r"government\s+of\s+([a-z][a-z &]+?)(?:\s{2,}|\s+(?:state\s+)?accounts|\s+monthly|\s*$|,)",
        text[:3000],
        re.I | re.M,
    )
    return " ".join(match[1].lower().split()) if match else None


ALIASES = {"orissa": "odisha", "uttaranchal": "uttarakhand", "puducherry": "pondicherry", "nct of delhi": "delhi"}


def same_state(named: str | None, state: str) -> bool:
    if not named:
        return True
    named = ALIASES.get(named, named)
    state = state.lower().split("(")[0].replace(" state", "").strip()
    return named.startswith(state[:6]) or state.startswith(named[:6]) or named in ("india", "the state")


def _known(desc: str) -> bool:
    clean = _clean(desc)
    return bool(clean) and (
        any(re.search(pattern, clean) for _, _, pattern in RULES) or re.match(r"^(total|revenue|capital)\b", clean)
    )


def _rows(table: str) -> list[tuple[str, list[float]]]:
    """(description, figures) per line. Some reports print a line's figures on the line above or below its
    words, or on the second line of a description that wraps; such figures go to the known line."""
    rows = [split_line(line) for line in table.splitlines() if line.strip()]
    words = [bool(re.search(r"[A-Za-z]{3}", d)) for d, _ in rows]
    used = [False] * len(rows)
    out = []
    for i, (desc, numbers) in enumerate(rows):
        if not words[i] or used[i]:
            continue
        if len(numbers) < 2 and _known(desc):
            for j in (i - 1, i + 1):
                if 0 <= j < len(rows) and not words[j] and not used[j] and len(rows[j][1]) >= 2:
                    numbers, used[j] = rows[j][1], True
                    break
            else:
                j = i + 1  # a wrapped description: "Grants-in-aid and" / "contribution   22281.01 ..."
                if j < len(rows) and words[j] and len(rows[j][1]) >= 2 and not _known(rows[j][0]):
                    desc, numbers, used[j] = f"{desc} {rows[j][0]}", rows[j][1], True
        out.append((desc, numbers))
    return out


def parse_items(text: str) -> dict[str, dict[str, float]]:
    """{item: {"be", "actual"}} from the report's first table. Unknown lines go under `other`."""
    table = first_table(text)
    scale = 0.01 if re.search(r"in\s+lakh", table[:1500], re.I) else 1.0
    items: dict[str, dict[str, float]] = {}
    other: dict[str, dict[str, float]] = {}
    section = "top"
    last_sector = ""
    pending: str | None = None
    headed: set[str] = set()
    for desc, numbers in _rows(table):
        clean = _clean(desc)
        if not clean or not re.search(r"[a-z]{3}", clean):
            continue
        if len(numbers) < 2:
            # Older reports print "1 Revenue Receipts" as a heading, its parts, then a "TOTAL" line.
            for name in ("revenue_receipts", "capital_receipts"):
                if re.match(name.split("_")[0] + r"[- ]?receipt", clean) and name not in items:
                    pending, section = name, SECTION_OF[name]
                    headed.add(name)  # its total comes on a TOTAL line, never from a later table
            continue
        be, actual = numbers[0] * scale, numbers[1] * scale
        row = {"be": round(be, 2), "actual": round(actual, 2)}
        if len(numbers) >= 3:
            row["pct"] = numbers[2]  # CAG's own "% of actuals to Budget Estimates", a check on the reading
        if pending and re.match(r"^total\b(?!\s+(receipts|expenditure))", clean):
            items[pending] = row
            pending = None
            continue
        item = None
        if section == "sector" and clean in ("revenue", "capital") and last_sector:
            item = f"{last_sector}_{clean}"
        for name, where, pattern in [] if item else RULES:
            if where in ("top", section) and name not in items and name not in headed and re.search(pattern, clean):
                item = name
                break
        if item is None:
            other.setdefault(clean[:80], row)
            continue
        items[item] = row
        if item in SECTION_OF:
            pending = None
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


def fiscal_year_of(month: str) -> str:
    """ "2026-03" -> "2025-26": the report's own year, since CAG sometimes files a report under the wrong year."""
    if not month:
        return ""
    year, mon = int(month[:4]), int(month[5:])
    start = year if mon >= 4 else year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def read_text(path: Path) -> str:
    if path.suffix == ".gz":
        return gzip.decompress(path.read_bytes()).decode("utf-8")
    return path.read_text(encoding="utf-8")


def build(data: Path) -> dict[str, object]:
    docs = [json.loads(line) for line in (data / "documents.jsonl").read_text(encoding="utf-8").splitlines() if line]
    out = []
    empty = wrong_state = 0
    for doc in docs:
        if doc.get("tab") != "mki" or not doc.get("text"):
            continue
        text = read_text(data / doc["text"])
        items = parse_items(text)
        named = state_named(text)
        if not same_state(named, doc["state"]):
            wrong_state += 1
        elif "revenue_receipts" not in items and "total_receipts" not in items:
            empty += 1
        month = month_of(doc["label"], doc["fiscal_year"])
        out.append(
            {
                "state": doc["state"],
                "state_id": doc["state_id"],
                "fiscal_year": fiscal_year_of(month) or doc["fiscal_year"],
                "listed_fiscal_year": doc["fiscal_year"],
                "label": doc["label"],
                "month": month,
                "report": report_kind(doc["label"]),
                "url": doc["url"],
                "text": doc["text"],
                "items": items,
                "state_in_text": named or "",
                "wrong_state": not same_state(named, doc["state"]),
            }
        )
    out.sort(key=lambda r: (r["state"], r["month"], r["report"], r["url"]))
    (data / "parsed").mkdir(parents=True, exist_ok=True)
    lines = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in out)
    (data / "parsed" / "mki.jsonl").write_text(lines, encoding="utf-8")
    return {"reports": len(out), "reports_without_receipts": empty, "reports_for_another_state": wrong_state}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, required=True)
    args = ap.parse_args(argv)
    summary = build(args.data)
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
