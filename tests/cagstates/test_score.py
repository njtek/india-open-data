from indiaopendata.cagstates.score import errors, revenue_lines, scores


def _rec(state: str, year: str, report: str, rr: tuple[float, float]) -> dict:
    def part(share: float) -> dict:
        return {"be": rr[0] * share, "actual": rr[1] * share}

    return {
        "state": state,
        "fiscal_year": year,
        "report": report,
        "url": f"u/{state}/{year}/{report}",
        "items": {
            "revenue_receipts": {"be": rr[0], "actual": rr[1]},
            "tax_revenue": part(0.8),
            "union_tax_share": part(0.3),
            "non_tax_revenue": part(0.1),
            "grants": part(0.1),
        },
    }


def test_revenue_lines() -> None:
    lines = revenue_lines(_rec("A", "2023-24", "march_pre", (100.0, 200.0))["items"])
    assert lines["own_tax"] == (50.0, 100.0)
    assert lines["own_revenue"] == (60.0, 120.0)
    assert lines["central_transfers"] == (40.0, 80.0)


def test_supplementary_report_wins_and_bad_rows_drop() -> None:
    recs = [
        _rec("A", "2023-24", "march_pre", (100.0, 90.0)),
        _rec("A", "2023-24", "march_sup", (100.0, 95.0)),
        _rec("A", "2022-23", "monthly", (100.0, 10.0)),
        _rec("B", "2023-24", "march", (100.0, 1000.0)),  # ten times the budget: a parse error
    ]
    rows = [r for r in errors(recs) if r["line"] == "revenue_receipts"]
    assert [(r["state"], r["report"], r["error_pct"]) for r in rows] == [("A", "march_sup", -5.0)]


def test_scores_rank_by_mean_absolute_error_and_skip_odd_years() -> None:
    recs = [
        _rec("A", "2022-23", "march", (100.0, 90.0)),
        _rec("A", "2023-24", "march", (100.0, 110.0)),
        _rec("A", "2020-21", "march", (100.0, 50.0)),
        _rec("B", "2022-23", "march", (100.0, 97.0)),
        _rec("B", "2023-24", "march", (100.0, 99.0)),
        _rec("Telangana", "2014-15", "march", (100.0, 50.0)),
    ]
    rr = [s for s in scores(errors(recs)) if s["line"] == "revenue_receipts"]
    assert [(s["state"], s["rank"], s["years"], s["bias"], s["mae"]) for s in rr] == [
        ("B", 1, 2, -2.0, 2.0),
        ("A", 2, 2, 0.0, 10.0),
    ]


def test_misread_lines_are_dropped_and_totals_rebuilt_from_parts() -> None:
    rec = _rec("A", "2023-24", "march", (100.0, 105.0))
    rec["items"]["grants"] = {"be": 10.0, "actual": 1.0, "pct": 100.0}  # figures disagree with CAG's own %
    assert "grants" not in revenue_lines(rec["items"])
    rec = _rec("A", "2023-24", "march", (100.0, 105.0))
    rec["items"]["revenue_receipts"] = {"be": 50.0, "actual": 20.0, "pct": 90.0}  # misread total
    assert revenue_lines(rec["items"])["revenue_receipts"] == (100.0, 105.0)  # added up from its parts
