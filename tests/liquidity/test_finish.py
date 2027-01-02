import json

from indiaopendata.liquidity.finish import finish, is_list_key
from indiaopendata.liquidity.sources import PRESS_RELEASES_URL


def test_list_pages_are_the_press_release_lists():
    assert is_list_key(PRESS_RELEASES_URL)
    assert is_list_key("press-releases:2026-12")
    assert is_list_key("https://services.rbi.org.in/content/api/v1/listing/items?page=1&year=2027&month=1")
    assert not is_list_key("https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=1")


def test_status_counts_parsed_records(tmp_path):
    (tmp_path / "parsed").mkdir()
    (tmp_path / "parsed" / "mmo.jsonl").write_text('{"a": 1}\n{"a": 2}\n')
    status = finish(tmp_path, crawl_ok=True)
    assert status["ok"] is True and status["records"] == {"mmo": 2}
    assert json.loads((tmp_path / "status.json").read_text())["records"] == {"mmo": 2}


def test_no_records_is_never_ok(tmp_path):
    assert finish(tmp_path, crawl_ok=True)["ok"] is False


def test_refusals_unread_releases_and_stale_data_are_problems(tmp_path):
    import json
    from datetime import date

    from indiaopendata.liquidity.finish import check

    parsed = tmp_path / "parsed"
    parsed.mkdir()
    (parsed / "mmo.jsonl").write_text(json.dumps({"as_on": "2026-12-31"}) + "\n", encoding="utf-8")
    (parsed / "tbill_calendar.jsonl").write_text(json.dumps({"released_on": "2027-01-01"}) + "\n", encoding="utf-8")
    counts = {"wss_rejected": 2, "mmo_unparsed": 1, "cga_unparsed": 5, "mmo_ok": 3}
    (tmp_path / "crawl_counts.json").write_text(json.dumps(counts), encoding="utf-8")
    status = finish(tmp_path, crawl_ok=True, today=date(2027, 1, 10))
    assert status["ok"] is True  # readers still copy the data
    problems = status["problems"]
    assert "RBI refused 2 request(s) (wss_rejected)" in problems
    assert "1 mmo release(s) could not be read" in problems
    assert not any("cga" in p for p in problems)
    assert "Money Market Operations: newest figure is for 2026-12-31, 10 days ago" in problems
    assert "RBI balance sheet (WSS): no figures" in problems
    assert not any(p.startswith("T-bill") for p in problems)
    assert check(tmp_path) == 1


def test_a_healthy_run_passes_the_check(tmp_path):
    import json
    from datetime import date

    from indiaopendata.liquidity.finish import FRESHNESS, check

    parsed = tmp_path / "parsed"
    parsed.mkdir()
    for files, field, _ in FRESHNESS.values():
        (parsed / f"{files[0]}.jsonl").write_text(json.dumps({field: "2027-01-09"}) + "\n", encoding="utf-8")
    assert finish(tmp_path, crawl_ok=True, today=date(2027, 1, 10))["problems"] == []
    assert check(tmp_path) == 0
