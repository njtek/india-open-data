from pathlib import Path

from indiaopendata.cagstates.listing import State, fiscal_year, parse_documents, parse_states, state_url

HTML = (Path(__file__).parent / "fixtures" / "state-page.html").read_text(encoding="utf-8")


def test_states() -> None:
    assert parse_states(HTML) == [State("64", "Andhra Pradesh"), State("93", "Telangana")]
    assert State("1", "Jammu and Kashmir State (Upto 30-Oct-2019)").slug == "jammu-and-kashmir-state"


def test_state_url() -> None:
    assert state_url("64").endswith("?defuat_state_id=64")
    assert state_url("64", archive=True).endswith("?arch=1&defuat_state_id=64")


def test_fiscal_year() -> None:
    assert fiscal_year(" 2025 - 26") == "2025-26"
    assert fiscal_year("1999 - 00") == "1999-00"
    assert fiscal_year("2025 - 27") is None
    assert fiscal_year("May, 2026") is None


def test_documents() -> None:
    docs = parse_documents(HTML, State("64", "Andhra Pradesh"), archive=False)
    got = [(d.tab, d.fiscal_year, d.label, d.kind) for d in docs]
    assert got == [
        ("aag", "2024-25", "2024 - 25", "pdf"),
        ("finance", "2024-25", "Finance Accounts Vol-I", "pdf"),
        ("mki", "2026-27", "May, 2026", "pdf"),
        ("mki", "2026-27", "May, 2026", "xlsx"),
        ("mki", "2025-26", "March(Pre), 2026", "pdf"),
    ]
    assert all("evil" not in d.url for d in docs)
