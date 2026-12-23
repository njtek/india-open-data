import json
from datetime import date

from indiaopendata.fx.pull import read_rates, run


def test_first_run_then_only_new_days(tmp_path):
    asked = []

    def get(start):
        asked.append(start)
        if len(asked) == 1:
            return {"rates": {"2026-12-21": {"INR": 92.38, "EUR": 0.93397}}}
        return {"rates": {"2026-12-21": {"INR": 92.4, "EUR": 0.93397}, "2026-12-22": {"INR": 92.8}}}

    run(tmp_path, get, date(2026, 12, 22))
    status = run(tmp_path, get, date(2026, 12, 23))
    assert asked == [date(2026, 11, 22), date(2026, 12, 16)]
    assert (status["ok"], status["days"], status["days_added"], status["latest_date"]) == (True, 2, 1, "2026-12-22")
    assert read_rates(tmp_path / "usd_daily.csv") == {
        "2026-12-21": {"EUR": "0.93397", "INR": "92.4"},
        "2026-12-22": {"INR": "92.8"},
    }


def test_failure_keeps_the_file(tmp_path):
    run(tmp_path, lambda start: {"rates": {"2026-12-21": {"INR": 92.38}}}, date(2026, 12, 22))
    before = (tmp_path / "usd_daily.csv").read_bytes()

    def broken(start):
        raise RuntimeError("down")

    status = run(tmp_path, broken, date(2026, 12, 23))
    assert (status["ok"], status["latest_date"], status["note"]) == (False, "2026-12-21", "down")
    assert (tmp_path / "usd_daily.csv").read_bytes() == before
    assert json.loads((tmp_path / "status.json").read_text())["ok"] is False
