from indiaopendata.cagstates.score import errors, revenue_lines, scores


def _rec(state: str, year: str, report: str, rr: tuple[float, float], tax=(80.0, 90.0), share=(30.0, 30.0)) -> dict:
    return {
        "state": state,
        "fiscal_year": year,
        "report": report,
        "url": f"u/{state}/{year}/{report}",
        "items": {
            "revenue_receipts": {"be": rr[0], "actual": rr[1]},
            "tax_revenue": {"be": tax[0], "actual": tax[1]},
            "union_tax_share": {"be": share[0], "actual": share[1]},
            "non_tax_revenue": {"be": 10.0, "actual": 5.0},
            "grants": {"be": 10.0, "actual": 10.0},
        },
    }


def test_revenue_lines() -> None:
    lines = revenue_lines(_rec("A", "2023-24", "march_pre", (100.0, 105.0))["items"])
    assert lines["own_tax"] == (50.0, 60.0)
    assert lines["own_revenue"] == (60.0, 65.0)
    assert lines["central_transfers"] == (40.0, 40.0)


def test_supplementary_report_wins_and_bad_rows_drop() -> None:
    recs = [
        _rec("A", "2023-24", "march_pre", (100.0, 90.0)),
        _rec("A", "2023-24", "march_sup", (100.0, 95.0)),
        _rec("A", "2022-23", "monthly", (100.0, 10.0)),
        _rec("B", "2023-24", "march", (100.0, 1000.0)),  # ten times the budget: a parse error
    ]
    rows = [r for r in errors(recs) if r["line"] == "revenue_receipts"]
    assert [(r["state"], r["report"], r["error_pct"]) for r in rows] == [("A", "march_sup", -5.0)]


def test_scores_rank_by_mean_absolute_error_and_skip_2020_21() -> None:
    recs = [
        _rec("A", "2022-23", "march", (100.0, 90.0)),
        _rec("A", "2023-24", "march", (100.0, 110.0)),
        _rec("A", "2020-21", "march", (100.0, 50.0)),
        _rec("B", "2022-23", "march", (100.0, 97.0)),
        _rec("B", "2023-24", "march", (100.0, 99.0)),
    ]
    rr = [s for s in scores(errors(recs)) if s["line"] == "revenue_receipts"]
    assert [(s["state"], s["rank"], s["years"], s["bias"], s["mae"]) for s in rr] == [
        ("B", 1, 2, -2.0, 2.0),
        ("A", 2, 2, 0.0, 10.0),
    ]
