import gzip
import json
from datetime import UTC, datetime

from indiaopendata.mospi.nas import CORE, page_name, requests, retry_400, run

NOW = datetime(2027, 1, 1, 6, 0, tzinfo=UTC)


def fake_get(served):
    def get(endpoint, query):
        if endpoint.endswith("FilterByIndicatorId"):
            return {"data": {"year": ["2022-23"]}}
        key = (query["base_year"], query["series"], query["frequency_code"], query["indicator_code"])
        if key not in served:
            raise RuntimeError("MoSPI failed (HTTP 400)")
        return {"data": served[key], "meta_data": {"totalPages": 1}}

    return get


def test_plan_covers_both_bases_and_series():
    plan = requests()
    assert ("2022-23", "Back", "Annually", 5) in plan and ("2011-12", "Current", "Annually", 1) in plan
    assert CORE <= set(plan)
    assert page_name("2022-23", "Current", "Annually", 5) == "nas_2022-23_current_annually_05.json.gz"


def test_run_keeps_old_versions_and_reports_missing_series(tmp_path):
    served = {k: [{"year": "2022-23", "current_price": 1.0}] for k in CORE}
    status = run(tmp_path, fake_get(served), NOW)
    assert status["ok"] and status["read"] == 2 and status["failed"] == len(requests()) - 2
    served = {k: [{"year": "2022-23", "current_price": 2.0}] for k in CORE}
    run(tmp_path, fake_get(served), NOW.replace(hour=7))
    page = tmp_path / "pages" / page_name(*next(iter(CORE)))
    assert json.loads(gzip.decompress(page.read_bytes()))[0]["current_price"] == 2.0
    assert len(list((tmp_path / "versions").iterdir())) == 2


def test_run_fails_without_core_pages(tmp_path):
    assert not run(tmp_path, fake_get({}), NOW)["ok"]


def test_retry_400_serves_the_second_answer():
    calls = []

    def flaky(endpoint, query):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("MoSPI x failed (HTTP 400)")
        return {"ok": True}

    assert retry_400(flaky, pause_s=0)("/e", {}) == {"ok": True} and len(calls) == 2
