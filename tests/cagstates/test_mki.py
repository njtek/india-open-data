from pathlib import Path

from indiaopendata.cagstates.mki import month_of, parse_items, report_kind, split_line

TEXT = (Path(__file__).parent / "fixtures" / "ap-mki-2026-05.txt").read_text(encoding="utf-8")


def test_split_line() -> None:
    assert split_line("  9  Revenue Surplus/Deficit[1-4]     -22002.50 -14676.46  66.70  53.29") == (
        "9 Revenue Surplus/Deficit[1-4]",
        [-22002.5, -14676.46, 66.7, 53.29],
    )
    assert split_line("Net Public Debt 1,234.50 (12.00)") == ("Net Public Debt", [1234.5, -12.0])


def test_items() -> None:
    items = parse_items(TEXT)
    assert items["revenue_receipts"] == {"be": 234140.14, "actual": 25937.48}
    assert items["tax_revenue"]["be"] == 190207.94
    assert items["union_tax_share"]["be"] == 46759.15
    assert items["non_tax_revenue"]["actual"] == 982.56
    assert items["grants"]["be"] == 32458.22
    assert items["salaries"]["be"] == 62500.83  # revenue account, not the capital line
    assert items["capex_salaries"]["be"] == 866.89
    assert items["social_capital"]["actual"] == 3022.53
    assert items["fiscal_balance"]["be"] == -75868.08
    assert items["primary_balance"]["actual"] == -14198.12
    assert "sector_grants" in items and "grants" in items


def test_lakh_reports_become_crore() -> None:
    text = "(Rs in lakh)\n1 REVENUE RECEIPTS   1000000.00  250000.00  25.00\n"
    assert parse_items(text)["revenue_receipts"] == {"be": 10000.0, "actual": 2500.0}


def test_labels() -> None:
    assert report_kind("March(Pre), 2025") == "march_pre"
    assert report_kind("March(Sup), 2024") == "march_sup"
    assert report_kind("March, 2014") == "march"
    assert report_kind("May, 2026") == "monthly"
    assert month_of("March(Pre), 2025", "2024-25") == "2025-03"
    assert month_of("September, 2009", "2009-10") == "2009-09"
