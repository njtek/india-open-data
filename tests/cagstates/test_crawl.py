import json
from pathlib import Path

from indiaopendata.cagstates.crawl import asset_name, crawl, doc_path
from indiaopendata.cagstates.listing import Document, State

HTML = (Path(__file__).parent / "fixtures" / "state-page.html").read_bytes()


def _getter(calls: list[str]):
    def get(url: str) -> bytes:
        calls.append(url)
        if "cag.gov.in" in url:
            return HTML
        return b"not really a pdf"

    return get


def test_crawl_fetches_wanted_tabs_once(tmp_path: Path) -> None:
    calls: list[str] = []
    data, raw = tmp_path / "data", tmp_path / "raw"
    summary = crawl(data, raw, _getter(calls), tabs={"mki"}, only_states={"64"})
    assert summary["states"] == 1 and summary["failure_count"] == 0
    rows = [json.loads(line) for line in (data / "documents.jsonl").read_text().splitlines()]
    held = [r for r in rows if r.get("path")]
    assert {r["tab"] for r in held} == {"mki"} and len(held) == 3
    assert {r["tab"] for r in rows if not r.get("path")} == {"aag", "finance"}  # listed, not fetched
    march = next(r for r in held if r["label"].startswith("March"))
    assert (raw / march["path"]).read_bytes() == b"not really a pdf"
    assert march["asset"] == "mki_andhra-pradesh_2025-26.zip"
    first_docs = [c for c in calls if "cloudfront" in c]
    assert first_docs[0].endswith("MKI Mar P 2026.pdf")  # year-end reports first

    calls.clear()
    crawl(data, tmp_path / "raw2", _getter(calls), tabs={"mki"}, only_states={"64"})
    assert not [c for c in calls if "cloudfront" in c]  # nothing fetched twice


def test_doc_path_is_unique_and_safe() -> None:
    doc = Document(
        "64", "Andhra Pradesh", "mki", "2018-19", "March(Sup), 2019", "https://x/a/MKI_MAR(Suppl).pdf", "pdf", True
    )
    path = doc_path(doc, State("64", "Andhra Pradesh"))
    assert path.parts[:3] == ("andhra-pradesh", "mki", "2018-19")
    assert path.name.endswith("-MKI_MAR_Suppl_.pdf") and len(path.name.split("-")[0]) == 8
    assert asset_name(path) == "mki_andhra-pradesh_2018-19.zip"


def test_old_plain_text_is_gzipped(tmp_path: Path) -> None:
    import gzip

    data = tmp_path / "data"
    (data / "text" / "a").mkdir(parents=True)
    (data / "text" / "a" / "x.txt").write_text("hello", encoding="utf-8")
    (data / "documents.jsonl").write_text(
        json.dumps(
            {
                "url": "https://x/old.pdf",
                "state": "A",
                "tab": "mki",
                "fiscal_year": "",
                "label": "",
                "text": "text/a/x.txt",
            }
        )
        + "\n"
    )
    crawl(data, tmp_path / "raw", _getter([]), tabs=set(), only_states={"64"})
    row = next(json.loads(line) for line in (data / "documents.jsonl").read_text().splitlines() if "old.pdf" in line)
    assert row["text"] == "text/a/x.txt.gz"
    assert gzip.decompress((data / row["text"]).read_bytes()) == b"hello"


def test_scores_are_not_published(tmp_path: Path) -> None:
    data = tmp_path / "data"
    (data / "derived").mkdir(parents=True)
    (data / "derived" / "forecast_scores.csv").write_text("x")
    crawl(data, tmp_path / "raw", _getter([]), tabs=set(), only_states={"64"})
    assert not (data / "derived").exists()
