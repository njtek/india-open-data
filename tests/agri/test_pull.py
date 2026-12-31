import json
from datetime import date

from indiaopendata.agri import pull
from indiaopendata.agri.pull import monthly_soil, parse_fred, run

FRED = "observation_date,POILBREUSDM,EXINUS\n2026-10-01,70.5,88.1\n2026-11-01,72.0,.\n"


def soil_payload(months):
    times, a, b = [], [], []
    for m in months:
        for h in range(2):
            times.append(f"{m}-01T0{h}:00")
            a.append(0.2 + h * 0.1)
            b.append(0.3)
    return {"hourly": {"time": times, "soil_moisture_0_to_7cm": a, "soil_moisture_7_to_28cm": b}}


def test_monthly_soil_reads_daily_means():
    payload = {
        "daily": {
            "time": ["2026-10-01", "2026-10-02", "2026-11-01"],
            "soil_moisture_0_to_7cm_mean": [0.2, 0.4, 0.1],
            "soil_moisture_7_to_28cm_mean": [0.3, None, 0.5],
        }
    }
    got = monthly_soil(payload)
    assert got == {"2026-10": (0.2, 0.3), "2026-11": (0.1, 0.5)}


def test_monthly_soil_means_and_skips_gaps():
    payload = soil_payload(["2026-10"])
    payload["hourly"]["soil_moisture_0_to_7cm"].append(None)
    payload["hourly"]["soil_moisture_7_to_28cm"].append(0.9)
    payload["hourly"]["time"].append("2026-10-02T00:00")
    got = monthly_soil(payload)
    assert set(got) == {"2026-10"}
    assert abs(got["2026-10"][0] - 0.25) < 1e-9 and abs(got["2026-10"][1] - 0.3) < 1e-9


def test_parse_fred_drops_missing_rate():
    assert parse_fred(FRED) == [{"month": "2026-10", "brent_usd": "70.50", "usd_inr": "88.1000", "brent_inr": "6211"}]


def test_run_keeps_parts_apart(tmp_path, monkeypatch):
    monkeypatch.setattr(pull, "RABI_POINTS", {"punjab": (30.9, 75.85)})
    asked = []

    def fetch(url):
        asked.append(url)
        if "open-meteo" in url:
            return json.dumps(soil_payload(["2026-11", "2026-12"])).encode()
        raise RuntimeError("down")  # FRED

    status = run(tmp_path, fetch, date(2026, 12, 28))
    assert status["ok"] is False  # crude failed
    assert status["soil_moisture"]["ok"] and "reservoirs" not in status
    assert status["crude"]["note"] == "down"
    soil_calls = [u for u in asked if "open-meteo" in u]
    assert "start_date=2000-01-01" in soil_calls[0] and len(soil_calls) == 1  # one request per state

    # Next run: only the last months of soil.
    asked.clear()
    run(tmp_path, fetch, date(2026, 12, 29))
    assert all("start_date=2026" in u for u in asked if "open-meteo" in u)


def test_new_point_reads_its_whole_history(tmp_path, monkeypatch):
    monkeypatch.setattr(pull, "RABI_POINTS", {"punjab": (30.9, 75.85)})
    fetch = lambda url: (  # noqa: E731
        json.dumps(soil_payload(["2026-11"])).encode() if "open-meteo" in url else FRED.encode()
    )
    run(tmp_path, fetch, date(2026, 12, 28))
    monkeypatch.setattr(pull, "RABI_POINTS", {"punjab": (30.9, 75.85), "telangana": (17.6, 79.0)})
    asked = []

    def fetch2(url):
        asked.append(url)
        return fetch(url)

    run(tmp_path, fetch2, date(2026, 12, 29))
    soil = [u for u in asked if "open-meteo" in u]
    assert "start_date=2026" in soil[0] and "start_date=2000-01-01" in soil[1]


def test_rows_from_another_model_are_read_again(tmp_path, monkeypatch):
    monkeypatch.setattr(pull, "RABI_POINTS", {"punjab": (30.9, 75.85)})
    (tmp_path / "soil_moisture.csv").write_text("month,state,sm_0_7cm,sm_7_28cm\n2026-11,punjab,0.2,0.3\n")
    asked = []

    def fetch(url):
        asked.append(url)
        return json.dumps(soil_payload(["2026-11"])).encode() if "open-meteo" in url else FRED.encode()

    run(tmp_path, fetch, date(2026, 12, 29))
    soil = [u for u in asked if "open-meteo" in u]
    assert "start_date=2000-01-01" in soil[0] and "models=era5_land" in soil[0]
    assert "era5_land" in (tmp_path / "soil_moisture.csv").read_text()


def test_monsoon_read_once_and_key_kept_out(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_GOV_API_KEY", "secret-key")
    body = json.dumps(
        {
            "records": [
                {"year": 1902, "jun": 1, "jul": 2, "aug": 3, "sep": 4, "jun_sep": 10},
                {"year": 1901, "jun": 1, "jul": 2, "aug": 3, "sep": 4, "jun_sep": 9},
            ]
        }
    ).encode()
    asked = []

    def fetch(url):
        asked.append(url)
        return body

    out = pull.pull_monsoon(tmp_path, fetch)
    assert out["ok"] and out["years"] == 2 and out["latest_year"] == "1902"
    assert "secret-key" not in (tmp_path / "monsoon_jjas.csv").read_text()
    assert pull.pull_monsoon(tmp_path, fetch)["note"] == "kept" and len(asked) == 1

    def boom(url):
        raise RuntimeError(url)

    out = pull.pull_monsoon(tmp_path / "new", boom)
    assert not out["ok"] and "secret-key" not in out["note"]


def test_parse_oni():
    rows = pull.parse_oni(" SEAS  YR   TOTAL   ANOM\n  DJF 1950  25.01  -1.32\n  SON 2026  29.40   2.73\n")
    assert rows[-1] == {"season": "SON", "year": "2026", "total": "29.40", "anom": "2.73"}
