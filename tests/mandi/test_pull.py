import csv
import json

from indiaopendata.mandi import pull


def rec(market, commodity, day, modal):
    return {
        "state": "Maharashtra",
        "district": "Nashik",
        "market": market,
        "commodity": commodity,
        "variety": "Red",
        "grade": "FAQ",
        "arrival_date": day,
        "min_price": "1000",
        "max_price": "3000",
        "modal_price": str(modal),
    }


def fake_get(pages):
    calls = []

    def get(params):
        calls.append(params)
        i = int(params["offset"]) // pull.PAGE
        return {"total": sum(len(p) for p in pages), "records": pages[i] if i < len(pages) else []}

    return get, calls


def test_iso_date():
    assert pull.iso_date("05/12/2026") == "2026-12-05"
    assert pull.iso_date("2026-12-05") == "2026-12-05"
    assert pull.iso_date("bad") is None


def test_fetch_all_pages_until_total(monkeypatch):
    monkeypatch.setattr(pull, "PAGE", 2)
    pages = [
        [rec("A", "Onion", "20/12/2026", 2000), rec("B", "Onion", "20/12/2026", 2400)],
        [rec("C", "Tomato", "20/12/2026", 1500)],
    ]
    get, calls = fake_get(pages)
    rows, total = pull.fetch_all(get, pause_s=0)
    assert total == 3 and len(rows) == 3 and len(calls) == 2
    assert rows[0]["arrival_date"] == "2026-12-20"


def test_run_merges_days_and_builds_commodity_daily(tmp_path):
    day1 = [rec("A", "Onion", "19/12/2026", 2000), rec("B", "Onion", "19/12/2026", 3000)]
    status = pull.run(tmp_path, fake_get([day1])[0])
    assert status["ok"] and status["rows_added_by_date"] == {"2026-12-19": 2}
    # Next day: a revised copy of market A on the 19th and a new day.
    day2 = [rec("A", "Onion", "19/12/2026", 2200), rec("A", "Onion", "20/12/2026", 2500)]
    status = pull.run(tmp_path, fake_get([day2])[0])
    assert status["rows_added_by_date"] == {"2026-12-19": 0, "2026-12-20": 1}
    rows = list(csv.DictReader((tmp_path / "commodity_daily.csv").open()))
    assert rows[0] == {
        "arrival_date": "2026-12-19",
        "commodity": "Onion",
        "markets": "2",
        "median_modal": "2600.00",
        "mean_modal": "2600.00",
    }
    assert rows[1]["arrival_date"] == "2026-12-20"
    assert json.loads((tmp_path / "status.json").read_text())["commodity_days"] == 2


def test_failure_keeps_old_data(tmp_path):
    pull.run(tmp_path, fake_get([[rec("A", "Onion", "19/12/2026", 2000)]])[0])

    def broken(params):
        raise RuntimeError("HTTP 502")

    status = pull.run(tmp_path, broken)
    assert not status["ok"] and "502" in status["note"]
    assert (tmp_path / "raw" / "2026" / "2026-12-19.csv.gz").exists()
    assert status["commodity_days"] == 1


def test_no_key_never_calls(tmp_path, monkeypatch):
    monkeypatch.delenv("DATA_GOV_API_KEY", raising=False)
    pull.main(["--data", str(tmp_path)])
    assert json.loads((tmp_path / "status.json").read_text())["ok"] is False


def test_a_revised_row_keeps_its_earlier_copy(tmp_path):
    pull.run(tmp_path, fake_get([[rec("A", "Onion", "19/12/2026", 2000), rec("B", "Onion", "19/12/2026", 3000)]])[0])
    pull.run(tmp_path, fake_get([[rec("A", "Onion", "19/12/2026", 2200), rec("B", "Onion", "19/12/2026", 3000)]])[0])
    revised = pull.read_day(tmp_path / "revised" / "2026" / "2026-12-19.csv.gz")
    assert [(r["market"], r["modal_price"]) for r in revised] == [("A", "2000")]
    assert revised[0]["replaced_at"]
    kept = pull.read_day(tmp_path / "raw" / "2026" / "2026-12-19.csv.gz")
    assert {(r["market"], r["modal_price"]) for r in kept} == {("A", "2200"), ("B", "3000")}
