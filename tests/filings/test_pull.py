import io
import zipfile
from datetime import date

import pytest

from indiaopendata.filings import nse, pull, vault

MCAP = (
    "Trade Date,Symbol,Series,Security Name,Category,Last Trade Date,Face Value(Rs.),Issue Size,"
    "Close Price/Paid up value(Rs.),Market Cap(Rs.)  \n"
    "22 DEC 2026,BIG,EQ,BIG LTD ,Listed,22 DEC 2026,1.00,100000000,100.00,10000000000.00\n"
    "22 DEC 2026,TINY,EQ,TINY LTD ,Listed,22 DEC 2026,1.00,100,100.00,10000.00\n"
)


def pr_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("mcap22122026.csv", MCAP)
    return buffer.getvalue()


def rss(*items: tuple[str, str, str]) -> bytes:
    body = "".join(
        f"<item><title>{t}</title><link>{link}</link><description>{d}</description>"
        f"<pubDate>23-Dec-2026 10:00:00</pubDate></item>"
        for t, link, d in items
    )
    return f"<rss><channel>{body}</channel></rss>".encode()


class Fake:
    def __init__(self):
        xml = nse.ARCHIVES + "corporate/a.xml"
        self.pages = {
            "PR221226.zip": pr_zip(),
            "EQUITY_L.csv": b"SYMBOL,NAME OF COMPANY\nBIG,Big Limited\nTINY,Tiny Limited\n",
            "Corporate_action.xml": rss(("Big Limited - Ex-Date: 24-Dec-2026", "x", "PURPOSE:DIVIDEND - RS 5")),
            "Offer_Documents.xml": rss(),
            "Online_announcements.xml": rss(
                ("Big Limited", xml, "SUBJECT: Acquisition"),
                ("Tiny Limited", xml, "SUBJECT: Acquisition"),
                ("Big Limited", xml, "SUBJECT: Trading Window"),
            ),
            "Shareholding_Pattern.xml": rss(),
            "a.xml": b"<r><NameOfAcquirer>Big Limited</NameOfAcquirer></r>",
        }

    def get(self, url, max_bytes=0):
        return self.pages.get(url.rsplit("/", 1)[-1])


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv(vault.KEY_ENV, "k" * 40)


def test_keeps_large_companies_encrypted_and_only_once(tmp_path):
    for _ in range(2):
        status = pull.run(tmp_path, Fake(), date(2026, 12, 23))
    assert status["ok"] and status["added"] == 0
    path = tmp_path / "2026-12.jsonl.gz.enc"
    assert b"Big" not in path.read_bytes()
    rows = vault.load(path, [])
    assert sorted(r["feed"] for r in rows) == ["announcement", "corporate_action"]
    assert "Big" not in (tmp_path / "status.json").read_text()


def test_wrong_key_does_not_overwrite(tmp_path, monkeypatch):
    pull.run(tmp_path, Fake(), date(2026, 12, 23))
    before = (tmp_path / "2026-12.jsonl.gz.enc").read_bytes()
    monkeypatch.setenv(vault.KEY_ENV, "w" * 40)
    assert not pull.run(tmp_path, Fake(), date(2026, 12, 23))["ok"]
    assert (tmp_path / "2026-12.jsonl.gz.enc").read_bytes() == before


def test_missing_key_refuses(monkeypatch):
    monkeypatch.delenv(vault.KEY_ENV)
    with pytest.raises(SystemExit):
        vault.require_key()


def test_foreign_percent():
    ctx = "".join(
        f'<xbrli:context id="{m}"><d:explicitMember xmlns:d="d">in:{m}</d:explicitMember></xbrli:context>'
        for m in ("ShareholdingPatternMember", "ForeignMember", "InstitutionsForeignMember", "PublicShareholdingMember")
    )
    values = {"ShareholdingPatternMember": 1, "ForeignMember": 0.5, "InstitutionsForeignMember": 0.2}
    facts = "".join(f'<{nse._PERCENT_TAG} contextRef="{k}">{v}</{nse._PERCENT_TAG}>' for k, v in values.items())
    body = f'<x xmlns:xbrli="http://www.xbrl.org/2003/instance">{ctx}{facts}</x>'.encode()
    assert nse.foreign_percent(body) == 70.0


def test_only_nse_archive_addresses():
    assert nse.safe_url("https://nsearchives.nseindia.in/a.pdf") == nse.ARCHIVES + "a.pdf"
    with pytest.raises(ValueError):
        nse.safe_url("http://127.0.0.1/a.pdf")
