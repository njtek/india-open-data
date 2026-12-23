"""Read NSE's RSS feeds, market capitalisation file and filing attachments. Fetched content is untrusted data."""

from __future__ import annotations

import csv
import io
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, timedelta

from pypdf import PdfReader

ARCHIVES = "https://nsearchives.nseindia.com/"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) india-open-data/0.1"  # NSE drops agents that carry a URL
MAX_BYTES = 8_000_000
MAX_OFFER_BYTES = 40_000_000  # prospectuses are large
MAX_PAGES = 6
MAX_CHARS = 8000
# Foreign promoters, foreign institutions, NRIs, foreign nationals and foreign companies.
FOREIGN_MEMBERS = {
    "ForeignMember",
    "InstitutionsForeignMember",
    "NonResidentIndiansMember",
    "ForeignNationalsMember",
    "ForeignCompaniesMember",
}
_PERCENT_TAG = "ShareholdingAsAPercentageOfTotalNumberOfShares"
_XBRL_NOISE = {"identifier", "instant", "startDate", "endDate", "explicitMember", "measure"}


class Client:
    """One polite request at a time, with retries. A 404 is returned as None."""

    def __init__(self, interval_s: float = 1.5, tries: int = 3, timeout_s: float = 40.0):
        self.interval_s, self.tries, self.timeout_s = interval_s, tries, timeout_s

    def get(self, url: str, max_bytes: int = MAX_BYTES) -> bytes | None:
        url = safe_url(url)
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        last = ""
        for attempt in range(self.tries):
            time.sleep(self.interval_s * (attempt * 4 + 1))
            try:
                with urllib.request.urlopen(request, timeout=self.timeout_s) as response:  # noqa: S310 - host checked
                    body = response.read(max_bytes + 1)
                return body if len(body) <= max_bytes else None
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    return None
                last = f"HTTP {exc.code}"
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                last = type(exc).__name__
        raise RuntimeError(f"NSE request failed ({last})")


def safe_url(url: str) -> str:
    """NSE's archive host only. Feeds also link to the .in domain, which serves the same files."""
    url = url.strip().replace("https://nsearchives.nseindia.in/", ARCHIVES)
    if not url.startswith(ARCHIVES):
        raise ValueError("not an NSE archive address")
    return url


def rss_items(body: bytes) -> list[dict[str, str]]:
    root = ET.fromstring(body)
    fields = ("title", "link", "description", "pubDate")
    return [{f: (item.findtext(f) or "").strip() for f in fields} for item in root.iter("item")]


def name_key(name: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", name.upper().replace("LIMITED", "LTD"))


def market_caps(client: Client, today: date) -> tuple[dict[str, dict], str]:
    """Symbol to market cap (Rs crore), shares and close, from the newest daily PR file."""
    for back in range(11):
        day = today - timedelta(days=back)
        body = client.get(f"{ARCHIVES}archives/equities/bhavcopy/pr/PR{day:%d%m%y}.zip")
        if body and body.startswith(b"PK"):
            return parse_mcap(body), day.isoformat()
    raise RuntimeError("no market capitalisation file in the last 10 days")


def parse_mcap(body: bytes) -> dict[str, dict]:
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        name = next(n for n in archive.namelist() if n.lower().startswith("mcap"))
        text = archive.read(name).decode("latin-1")
    out = {}
    reader = csv.reader(io.StringIO(text))
    header = [h.strip() for h in next(reader)]
    for row in reader:
        rec = dict(zip(header, (c.strip() for c in row), strict=False))
        try:
            out[rec["Symbol"]] = {
                "name": rec["Security Name"],
                "mcap_cr": round(float(rec["Market Cap(Rs.)"]) / 1e7, 1),
                "shares": int(float(rec["Issue Size"])),
                "close": float(rec["Close Price/Paid up value(Rs.)"]),
            }
        except (KeyError, ValueError):
            continue
    return out


def symbol_names(body: bytes) -> dict[str, str]:
    """Company name key to symbol, from EQUITY_L.csv."""
    rows = csv.DictReader(io.StringIO(body.decode("latin-1")))
    return {name_key(r["NAME OF COMPANY"]): r["SYMBOL"].strip() for r in rows}


def xbrl_fields(body: bytes) -> dict[str, str]:
    fields: dict[str, str] = {}
    for element in ET.fromstring(body).iter():
        tag = element.tag.split("}")[-1]
        if tag not in _XBRL_NOISE and element.text and element.text.strip():
            fields.setdefault(tag, element.text.strip()[:500])
    return fields


def foreign_percent(body: bytes) -> float | None:
    """Foreign holders' share of all shares, in percent, from a shareholding pattern XBRL file."""
    root = ET.fromstring(body)
    members = {}
    for context in root.iter("{http://www.xbrl.org/2003/instance}context"):
        found = [m.text.split(":")[-1] for m in context.iter() if m.tag.endswith("explicitMember") and m.text]
        if len(found) == 1:
            members[context.get("id")] = found[0]
    shares = {}
    for element in root:
        if element.tag.split("}")[-1] == _PERCENT_TAG and element.get("contextRef") in members:
            shares[members[element.get("contextRef")]] = float(element.text or 0)
    if "ShareholdingPatternMember" not in shares:
        return None
    return round(100 * sum(v for k, v in shares.items() if k in FOREIGN_MEMBERS), 2)


def pdf_text(body: bytes) -> str:
    if not body.startswith(b"%PDF"):
        return ""
    try:
        pages = PdfReader(io.BytesIO(body)).pages
        text = "\n".join(pages[i].extract_text() or "" for i in range(min(len(pages), MAX_PAGES)))
    except Exception:  # a broken PDF must not stop the run
        return ""
    return re.sub(r"[ \t]+", " ", text).strip()[:MAX_CHARS]
