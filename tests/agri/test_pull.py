import json
from datetime import date

from indiaopendata.agri import pull
from indiaopendata.agri.pull import NotFound, monthly_soil, parse_bulletin, parse_fred, run

BULLETIN = """Table-01
Northern Region
Sub Total 11 19.836 8.808 4.588 6.250 44.40 23.13 31.51 40.93
Sub Total 27 21.759 8.566 7.194 8.736 39.37 33.06 40.15 -1.95
Sub Total 53 38.094 19.552 16.097 13.858 51.33 42.26 36.38 41.09
Sub Total 28 48.588 24.098 20.782 18.479 49.60 42.77 38.03 30.41
Sub Total 47 55.288 17.457 18.848 14.377 31.57 34.09 26.00 21.42
COUNTRY AS WHOLE 166 183.565 78.481 67.509 61.700 42.75 36.78 33.61 27.20
"""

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


def test_parse_bulletin_regions_and_all_india():
    b = parse_bulletin(BULLETIN, date(2026, 4, 16), 91)
    regions = {r["region"]: r for r in b.rows}
    assert list(regions) == ["northern", "eastern", "western", "central", "southern", "all_india"]
    assert regions["all_india"]["storage_bcm"] == "78.481" and regions["all_india"]["normal_bcm"] == "61.700"
    assert parse_bulletin("nothing here", date(2026, 4, 16), 91) is None


def test_parse_fred_drops_missing_rate():
    assert parse_fred(FRED) == [{"month": "2026-10", "brent_usd": "70.50", "usd_inr": "88.1000", "brent_inr": "6211"}]


def test_run_walks_bulletin_numbers_and_keeps_parts_apart(tmp_path, monkeypatch):
    monkeypatch.setattr(pull, "RABI_POINTS", {"punjab": (30.9, 75.85)})
    monkeypatch.setattr(pull, "CWC_SEED", (date(2026, 12, 16), 120))
    asked = []

    def fetch(url):
        asked.append(url)
        if "open-meteo" in url:
            return json.dumps(soil_payload(["2026-11", "2026-12"])).encode()
        if "fred" in url:
            raise RuntimeError("down")
        if url.endswith("bulletin-17-12-2026-122.pdf") or url.endswith("bulletin-24-12-2026-123.pdf"):
            return url.encode()
        raise NotFound(url)

    status = run(tmp_path, fetch, lambda blob: BULLETIN, date(2026, 12, 28))
    assert status["ok"] is False  # crude failed
    assert status["soil_moisture"]["ok"] and status["reservoirs"]["ok"]
    assert status["reservoirs"]["bulletins_added"] == 2 and status["reservoirs"]["latest_date"] == "2026-12-24"
    assert status["crude"]["note"] == "down"
    # Soil history starts in 2000 on the first run, one request per year.
    soil_calls = [u for u in asked if "open-meteo" in u]
    assert "start_date=2000-01-01" in soil_calls[0] and len(soil_calls) == 1  # one request per state
    lines = (tmp_path / "reservoirs.csv").read_text().splitlines()
    assert len(lines) == 1 + 12 and lines[-1].startswith("2026-12-24,123,all_india,166")

    # Next run: only the last months of soil, bulletins from the last one kept.
    asked.clear()
    run(tmp_path, fetch, lambda blob: BULLETIN, date(2026, 12, 29))
    assert all("start_date=2026-09-01" in u or "start_date=2026" in u for u in asked if "open-meteo" in u)
    assert not any("bulletin-17-12" in u for u in asked)
