import json
from datetime import date

from indiaopendata.agmarknet.pull import commodity_ids, matched_change, months_to_read, read_changes, run

FILTERS = {
    "data": {
        "cmdt_data": [
            {"cmdt_id": 324, "cmdt_name": "Mustard Oil"},
            {"cmdt_id": 48, "cmdt_name": "Sugar"},
            {"cmdt_id": 12, "cmdt_name": "Mustard"},
            {"cmdt_id": 99, "cmdt_name": "Onion"},
        ]
    }
}


def report(month_key_now: str, month_key_before: str, pairs: list[tuple[float, float]]) -> dict:
    return {"rows": [{"state": f"S{i}", month_key_now: a, month_key_before: b} for i, (a, b) in enumerate(pairs)]}


def test_commodity_ids_match_whole_names():
    assert commodity_ids(FILTERS) == {"Mustard Oil": 324, "Sugar": 48}


def test_matched_change_needs_three_states():
    rows = [{"prices_december_2026": 110, "prices_november_2026": 100}] * 2
    assert matched_change(rows, "2026-12") == (None, 2)
    rows.append({"prices_december_2026": 120, "prices_november_2026": 100, "x": "bad"})
    change, states = matched_change(rows, "2026-12")
    assert states == 3 and abs(change - 9.531) < 0.001


def test_months_to_read():
    assert months_to_read({}, "Sugar", "2023-03") == ["2023-01", "2023-02", "2023-03"]
    held = {("2026-10", "Sugar"): {}}
    assert months_to_read(held, "Sugar", "2026-12") == ["2026-11", "2026-12"]


def test_run_backfills_then_rechecks(tmp_path):
    calls = []

    def get(path, params):
        calls.append((path, params.get("commodity"), params.get("month")))
        if path.endswith("filters"):
            return FILTERS
        y, m = params["year"], params["month"]
        names = "january february march april may june july august september october november december".split()
        now = f"prices_{names[m - 1]}_{y}"
        before = f"prices_{names[m - 2]}_{y if m > 1 else y - 1}"
        return report(now, before, [(110, 100), (105, 100), (120, 100)])

    status = run(tmp_path, get, date(2023, 2, 10))
    assert (status["ok"], status["commodities"], status["rows"]) == (True, 2, 4)
    held = read_changes(tmp_path / "changes.csv")
    assert held[("2023-02", "Sugar")]["change_pct"] == "9.531"
    assert held[("2023-02", "Sugar")]["states"] == "3"
    calls.clear()
    run(tmp_path, get, date(2023, 3, 10))
    months = sorted({m for p, _, m in calls if not p.endswith("filters")})
    assert months == [2, 3]
    # Every state-wise report is kept as served, not only the changes computed from it.
    kept = list((tmp_path / "raw" / "price-trend" / "wholesale-prices-monthly").rglob("*.json.gz"))
    assert len(kept) == 4 + 2  # four reports, then the new month; the re-read month is unchanged, so kept once


def test_failure_keeps_the_file(tmp_path):
    run(tmp_path, lambda p, q: FILTERS if p.endswith("filters") else {"rows": []}, date(2023, 1, 10))

    def broken(path, params):
        raise RuntimeError("down")

    status = run(tmp_path, broken, date(2023, 2, 10))
    assert status["ok"] is False and "filters: down" in status["note"]
    assert json.loads((tmp_path / "status.json").read_text())["ok"] is False
