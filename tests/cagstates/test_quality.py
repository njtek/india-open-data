import pytest

from indiaopendata.cagstates.quality import fiscal_deficit, scores, year_measures


def _items(rr: float, own_share: float, capex: float, interest: float) -> dict:
    def line(v: float) -> dict:
        return {"be": v, "actual": v}

    own = rr * own_share
    return {
        "revenue_receipts": line(rr),
        "tax_revenue": line(own + 10),
        "union_tax_share": line(10.0),
        "non_tax_revenue": line(0.0),
        "grants": line(rr - own - 10),
        "gst": line(own / 2),
        "sales_tax": line(own / 2),
        "stamps_registration": line(0.0),
        "land_revenue": line(0.0),
        "state_excise": line(0.0),
        "other_taxes": line(0.0),
        "revenue_expenditure": line(rr),
        "capital_expenditure": line(capex),
        "interest": line(interest),
        "salaries": line(10.0),
        "pension": line(5.0),
        "subsidy": {"be": 0.0, "actual": 0.0},
    }


def test_year_measures() -> None:
    m = year_measures(_items(100.0, 0.6, 25.0, 10.0))
    assert m["own_revenue_share"] == pytest.approx(0.6)
    assert m["grant_share"] == pytest.approx(0.3)
    assert m["tax_spread"] == pytest.approx(0.5)  # two equal sources
    assert m["capex_share"] == pytest.approx(0.2)  # 25 of 125
    assert m["committed_share"] == pytest.approx(0.25)
    assert m["capex_to_deficit"] == pytest.approx(1.0)  # deficit 125 - 100 = 25
    assert m["subsidy_share"] is None  # printed as nil: not reported


def test_fiscal_deficit_from_lines() -> None:
    items = {"loans_advances": {"be": 5.0, "actual": 5.0}, "loan_recoveries": {"be": 1.0, "actual": 1.0}}
    assert fiscal_deficit(items, 100.0, 120.0) == 24.0


def test_own_revenue_weighs_most() -> None:
    years = []
    for y in ("2018-19", "2019-20", "2021-22"):
        years.append({"state": "A", "fiscal_year": y, **year_measures(_items(100.0, 0.8, 10.0, 20.0))})
        years.append({"state": "B", "fiscal_year": y, **year_measures(_items(100.0, 0.4, 30.0, 5.0))})
    out = {r["state"]: r for r in scores(years)}
    assert out["A"]["revenue_rank"] == 1 and out["B"]["spending_rank"] == 1
    assert out["A"]["own_revenue_share_pct"] == 100.0
