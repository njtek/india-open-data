import csv
import json
from datetime import date

from indiaopendata.agmarknet import arrivals
from indiaopendata.agmarknet.arrivals import district_sums, last_finished, run, to_read

FILTERS = {
    "data": {
        "cmdt_data": [{"cmdt_id": 23, "cmdt_name": "Onion"}, {"cmdt_id": 24, "cmdt_name": "Onion Green"}],
        "state_data": [{"state_id": 100000, "state_name": "All"}, {"state_id": 20, "state_name": "Maharashtra"}],
    }
}


def fake_get(calls):
    def get(path, params):
        calls.append((path, dict(params)))
        if path == "daily-price-arrival/filters":
            return FILTERS
        if path == "price-trend/district-filter":
            return {"data": [{"district_id": 1, "district_name": "Big"}, {"district_id": 2, "district_name": "Tiny"}]}
        m = f"{params['year']:04d}-{params['month']:02d}"
        ago = f"{params['year'] - 1:04d}-{params['month']:02d}"
        big = params["district"] == 1
        return {
            "rows": [
                {"market": "A", arrivals.key(m): 110.0 if big else 1.0, arrivals.key(ago): 100.0 if big else 1.0},
                {"market": "B", arrivals.key(m): 50.0, arrivals.key(ago): None},
                {"market": "Total", arrivals.key(m): 999.0, arrivals.key(ago): 999.0},
            ]
        }

    return get


def test_last_finished_waits_two_days():
    assert last_finished(date(2026, 12, 30)) == "2026-11"
    assert last_finished(date(2026, 12, 2)) == "2026-10"


def test_district_sums_match_markets_and_skip_total():
    rows = [
        {"market": "A", "arrivals_november_2026": 110, "arrivals_november_2025": 100},
        {"market": "B", "arrivals_november_2026": 50, "arrivals_november_2025": None},
        {"market": "Total", "arrivals_november_2026": 999, "arrivals_november_2025": 999},
    ]
    assert district_sums(rows, "2026-11") == {"now_t": 110.0, "ago_t": 100.0, "all_t": 160.0, "markets": 2}


def test_to_read_rechecks_recent_months(monkeypatch):
    monkeypatch.setattr(arrivals, "FIRST_MONTH", "2026-09")
    d = {"state": 20, "district": 1}
    held = {("Onion", m, "20", "1"): {} for m in ("2026-09", "2026-10", "2026-11")}
    assert [m for m, _ in to_read(held, "Onion", [d], "2026-11")] == ["2026-11", "2026-10"]


def test_run_builds_panel_and_monthly(tmp_path, monkeypatch):
    monkeypatch.setattr(arrivals, "FIRST_MONTH", "2026-10")
    calls = []
    status = run(tmp_path, fake_get(calls), date(2026, 12, 30))
    assert status["ok"] and status["commodities"] == ["Onion"]
    with (tmp_path / "monthly.csv").open() as fh:
        rows = list(csv.DictReader(fh))
    assert [(r["month"], r["yoy_pct"]) for r in rows] == [("2026-10", "10.00"), ("2026-11", "10.00")]
    # The panel keeps the big district; the tiny one is outside 80% of the sample tonnes.
    assert {p["district"] for p in json.loads((tmp_path / "districts.json").read_text())["Onion"]["districts"]} == {1}


def test_run_stops_at_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(arrivals, "FIRST_MONTH", "2026-01")
    ticks = iter(range(0, 10_000, 1))
    status = run(tmp_path, fake_get([]), date(2026, 12, 30), clock=lambda: next(ticks), budget_s=8)
    assert status["reports_left"] > 0 and status["ok"]


def test_http_get_waits_after_too_many_requests(monkeypatch):
    import io
    import urllib.error

    answers = [urllib.error.HTTPError("u", 429, "slow down", {}, io.BytesIO(b"")), io.BytesIO(b'{"rows": []}')]

    def fake_open(request, timeout):
        got = answers.pop(0)
        if isinstance(got, Exception):
            raise got
        return got

    slept = []
    monkeypatch.setattr(arrivals.urllib.request, "urlopen", fake_open)
    get = arrivals.http_get(sleep=slept.append)
    assert get("x", {}) == {"rows": []}
    assert slept == [arrivals.WAIT_429_S, arrivals.PAUSE_S]
