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
    assert items["revenue_receipts"] == {"be": 234140.14, "actual": 25937.48, "pct": 11.08}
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
    assert parse_items(text)["revenue_receipts"] == {"be": 10000.0, "actual": 2500.0, "pct": 25.0}


def test_labels() -> None:
    assert report_kind("March(Pre), 2025") == "march_pre"
    assert report_kind("March(Sup), 2024") == "march_sup"
    assert report_kind("March, 2014") == "march"
    assert report_kind("May, 2026") == "monthly"
    assert month_of("March(Pre), 2025", "2024-25") == "2025-03"
    assert month_of("September, 2009", "2009-10") == "2009-09"


def test_figures_printed_above_their_words_and_totals_after_parts() -> None:
    text = (
        "Budget Actuals\n"
        "                     135418.67   122393.30   90.38   98.84\n"
        " 1   Revenue Receipts\n"
        "  a) Tax Revenue      102464.02    94633.28   92.36   98.27\n"
        "2   Capital Receipts\n"
        "   (a) Recovery of Loans   221.76   142.24   64.14\n"
        "   TOTAL                 18779.63  17077.78  90.94\n"
        "Revenue Receipts in another table   10.00   5.00   50.00\n"
        "Primary deficit   -1.00  -2.00  200.00\n"
    )
    items = parse_items(text)
    assert items["revenue_receipts"]["be"] == 135418.67
    headed = "1 Revenue Receipts\n (a) Tax Revenue  80.00 90.00 112.50\n TOTAL 100.00 105.00 105.00\n"
    assert parse_items(headed + "Revenue receipts (net)  10.00 5.00 50.00\n")["revenue_receipts"]["be"] == 100.0
    assert items["tax_revenue"]["actual"] == 94633.28
    assert items["capital_receipts"] == {"be": 18779.63, "actual": 17077.78, "pct": 90.94}


def test_wrapped_descriptions_keep_their_figures() -> None:
    text = (
        "1  Revenue Receipts        189887.54  227953.36  120.05\n"
        "a) Tax Revenue\n"
        "   (i+ii+iii+iv+v+vi+vii)  146781.00  176890.00  120.51\n"
        "   State's share of union taxes   20003.85  24752.99  123.74\n"
        "c) Grants-in-aid and\n"
        "   contribution            22281.01   36867.49  165.47\n"
        "2  Capital Receipts        61653.67   43497.17   70.55\n"
    )
    items = parse_items(text)
    assert items["tax_revenue"]["be"] == 146781.0
    assert items["grants"]["actual"] == 36867.49
    assert items["union_tax_share"]["be"] == 20003.85
