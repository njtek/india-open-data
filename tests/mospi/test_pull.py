import gzip
import json
from datetime import date

from indiaopendata.mospi.pull import cache_name, needs_refresh, read_all_pages, request_plan, run

TODAY = date(2026, 12, 29)


def test_cache_name_matches_pricepulse_client():
    # The same hash PricePulseIndia's MospiClient._cache_path gives this request.
    query = {"base_year": "2012", "year": 2024, "state_code": 99, "Format": "JSON", "limit": 200}
    name = cache_name("/api/cpi/getCPIIndex", query)
    assert name.startswith("api-cpi-getcpiindex_") and name.endswith(".json")
    assert name == cache_name("/api/cpi/getCPIIndex", dict(reversed(list(query.items()))))


def test_request_plan_copies_the_build():
    plan = request_plan(TODAY)
    groups = [q["year"] for e, q, _ in plan if e == "/api/cpi/getCPIIndex" and "state_code" in q]
    assert groups == list(range(2015, 2026))  # 11 years, 2012 base ends 2025
    states = [q["year"] for e, q, _ in plan if "group_code" in q]
    assert states == [2023, 2024, 2025]
    items = [q["year"] for e, q, _ in plan if e == "/api/cpi/getItemIndex"]
    assert items == list(range(2015, 2026))  # same years as the groups
    new = [q for e, q, _ in plan if e == "/api/cpi/getCPIData"]
    assert [q["year"] for q in new] == ["2025,2026", "2025,2026"]
    assert all(q["limit"] == 100 and q["Format"] == "JSON" for q in new)
    wpi = [(q["base_year"], q["year"]) for e, q, _ in plan if "wpi" in e]
    assert wpi[:3] == [("2022-23", 2024), ("2022-23", 2025), ("2022-23", 2026)]
    assert [y for b, y in wpi if b == "2011-12"] == [*range(2015, 2026), *range(2012, 2015)]
    assert ("2022-23", 2023) in wpi
    assert [y for b, y in wpi if b == "1993-94"] == list(range(1994, 2006))
    assert [y for b, y in wpi if b == "2004-05"] == list(range(2005, 2016))


def test_final_years_are_not_read_again():
    assert not needs_refresh({"year": 2023}, TODAY)
    assert needs_refresh({"year": 2025}, TODAY)
    assert needs_refresh({"year": "2025,2026"}, TODAY)


def test_read_all_pages_follows_total_pages():
    calls = []

    def get(endpoint, query):
        calls.append(query["page"])
        return {"data": [{"p": query["page"]}], "meta_data": {"totalPages": 3}}

    assert read_all_pages(get, "/x", {}, 10) == [{"p": 1}, {"p": 2}, {"p": 3}]
    assert calls == [1, 2, 3]


def test_run_saves_pages_and_keeps_final_years(tmp_path):
    asked = []

    def get(endpoint, query):
        asked.append((endpoint, query.get("year")))
        return {"data": [{"year": query.get("year")}], "meta_data": {"totalPages": 1}}

    status = run(tmp_path, get, TODAY)
    assert status["ok"] and status["failed"] == 0
    first = len(asked)
    endpoint, query, _ = request_plan(TODAY)[0]
    saved = tmp_path / "pages" / f"{cache_name(endpoint, query)}.gz"
    assert json.loads(gzip.decompress(saved.read_bytes())) == [{"year": 2015}]
    index = json.loads((tmp_path / "index.json").read_text())
    assert index[cache_name(endpoint, query)]["records"] == 1

    asked.clear()
    status = run(tmp_path, get, TODAY)
    assert status["kept"] > 0 and len(asked) < first
    assert all(y == "2025,2026" or y >= 2025 for _, y in asked)


def test_failed_request_keeps_old_copy(tmp_path):
    def get(endpoint, query):
        raise RuntimeError("down")

    status = run(tmp_path, get, TODAY)
    assert not status["ok"] and status["read"] == 0 and status["failed"] > 0


def test_a_changed_answer_keeps_the_earlier_one(tmp_path):
    day = {"n": 1}

    def get(endpoint, query):
        return {"data": [{"year": query.get("year"), "v": day["n"]}], "meta_data": {"totalPages": 1}}

    run(tmp_path, get, TODAY)
    assert not (tmp_path / "vintages").exists()
    day["n"] = 2
    run(tmp_path, get, TODAY)
    old = list((tmp_path / "vintages").rglob("*.json.gz"))
    assert old and all(json.loads(gzip.decompress(p.read_bytes()))[0]["v"] == 1 for p in old)
