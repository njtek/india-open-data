"""NSE filings that may move foreign currency, into the encrypted `filings/` dataset.

FILINGS_KEY=... python -m indiaopendata.filings.pull --data mirror/filings

Only companies with a market cap above Rs 500 crore are kept, plus IPO offer documents.
Logs and status.json carry counts only, never company names.

Files:
- `YYYY-MM.jsonl.gz.enc`: one record per filing, by the month it was published.
- `holdings.json.gz.enc`: foreign shareholding by symbol, from shareholding pattern filings as they arrive.
- `status.json`: when the run finished, whether it worked, the files held and counts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from indiaopendata.filings import nse, vault
from indiaopendata.status import write_status

MIN_MCAP_CR = 500
RSS = nse.ARCHIVES + "content/RSS/"
NAMES_URL = nse.ARCHIVES + "content/equities/EQUITY_L.csv"
SKIP = re.compile(r"declaration of nav|trading window|interest and principal|newspaper|TDS", re.I)
WANTED = re.compile(
    r"dividend|record date|open offer|takeover|buy.?back|qualified institution|\bQIP\b|fund rais|issu|allot"
    r"|acqui|disposal|sale|offer for sale|bond|borrow|loan|foreign|overseas|invest",
    re.I,
)
# Subjects too vague to judge by: read them, then keep only those whose text has a foreign currency cue.
VAGUE = re.compile(r"general updates|press release|updates|outcome of board meeting", re.I)
FX_CUE = re.compile(r"US\$|\bUSD\b|\bEUR\b|\bJPY\b|\bGBP\b|€|foreign currency|external commercial|overseas", re.I)
IPO_DOC = re.compile(r"\b(RHP|PROSP)\b")


def record_id(item: dict) -> str:
    return hashlib.sha256(f"{item['link']}|{item['title']}|{item['description']}".encode()).hexdigest()[:24]


def published(value: str) -> str:
    for fmt in ("%d-%b-%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%d-%b-%Y"):
        try:
            return datetime.strptime(value, fmt).isoformat()
        except ValueError:
            continue
    return ""


def wanted(feed: str, item: dict) -> bool:
    text = item["description"]
    if feed == "corporate_action":
        return bool(re.search(r"dividend|buy.?back", text, re.I))
    if feed == "offer_document":
        return bool(IPO_DOC.search(text))
    return not SKIP.search(text) and bool(WANTED.search(text) or VAGUE.search(text))


class Run:
    def __init__(self, data: Path, client: nse.Client, today: date, limit: int):
        self.data, self.client, self.today, self.limit = data, client, today, limit
        self.counts = {"added": 0, "attachments": 0, "failed": 0, "deferred": 0, "holdings": 0}
        self.months: dict[str, dict[str, dict]] = {}

    def month(self, key: str) -> dict[str, dict]:
        if key not in self.months:
            rows = vault.load(self.data / f"{key}.jsonl.gz.enc", [])
            self.months[key] = {r["id"]: r for r in rows}
        return self.months[key]

    def company(self, item: dict) -> dict | None:
        """Symbol and market figures, or None when the company is not a listed one above the limit."""
        name = item["title"].split(" - Ex-Date")[0].strip()
        symbol = self.names.get(nse.name_key(name))
        cap = self.caps.get(symbol or "")
        if not cap or cap["mcap_cr"] <= MIN_MCAP_CR:
            return None
        return {"company": name, "symbol": symbol, **{k: cap[k] for k in ("mcap_cr", "shares", "close")}}

    def attachment(self, link: str, max_bytes: int = nse.MAX_BYTES) -> dict | None:
        """The filing's fields or text; None when the run has read its limit."""
        kind = link.rsplit(".", 1)[-1].lower()
        if kind not in ("xml", "pdf"):
            return {}
        if self.counts["attachments"] >= self.limit:
            return None
        self.counts["attachments"] += 1
        body = self.client.get(link, max_bytes) or b""
        if kind == "pdf":
            return {"text": nse.pdf_text(body)}
        return {"fields": nse.xbrl_fields(body)} if body else {}

    def add(self, feed: str, item: dict) -> None:
        if feed == "offer_document":
            info = {"company": item["title"], "symbol": None}
        else:
            info = self.company(item)
        if not info or not item["title"] or not wanted(feed, item):
            return
        when = published(item["pubDate"]) or self.today.isoformat()
        rows = self.month(when[:7])
        key = record_id(item)
        if key in rows:
            return
        extra = (
            {}
            if feed == "corporate_action"
            else self.attachment(item["link"], nse.MAX_OFFER_BYTES if feed == "offer_document" else nse.MAX_BYTES)
        )
        if extra is None:
            self.counts["deferred"] += 1
            return
        vague = not WANTED.search(item["description"]) and feed == "announcement"
        if vague and not FX_CUE.search(extra.get("text", "") + json.dumps(extra.get("fields", {}))):
            extra = {"skipped": True}  # remembered so it is not fetched again
        rows[key] = {
            "id": key,
            "feed": feed,
            "published": when,
            "description": item["description"],
            "link": item["link"],
            **info,
            **extra,
        }
        self.counts["added"] += 1

    def shareholding(self, items: list[dict], holdings: dict) -> None:
        for item in items:
            info = self.company(item)
            if not info or not item["link"].endswith(".xml"):
                continue
            if holdings.get(info["symbol"], {}).get("link") == item["link"]:
                continue
            body = self.client.get(item["link"])
            percent = nse.foreign_percent(body) if body else None
            if percent is not None:
                holdings[info["symbol"]] = {"foreign_pct": percent, "link": item["link"], "filed": item["pubDate"]}
                self.counts["holdings"] += 1

    def feed(self, name: str) -> list[dict]:
        body = self.client.get(f"{RSS}{name}.xml")
        if not body:
            raise RuntimeError(f"{name} feed not found")
        return nse.rss_items(body)

    def go(self) -> str:
        self.caps, mcap_date = nse.market_caps(self.client, self.today)
        self.names = nse.symbol_names(self.client.get(NAMES_URL) or b"")
        if not self.names:
            raise RuntimeError("no company names")
        holdings_path = self.data / "holdings.json.gz.enc"
        holdings = vault.load(holdings_path, {})
        for feed, name in (
            ("corporate_action", "Corporate_action"),
            ("offer_document", "Offer_Documents"),
            ("announcement", "Online_announcements"),
        ):
            for item in self.feed(name):
                try:
                    self.add(feed, item)
                except (RuntimeError, ValueError, ET.ParseError):
                    self.counts["failed"] += 1
        try:
            self.shareholding(self.feed("Shareholding_Pattern"), holdings)
        except (RuntimeError, ValueError, ET.ParseError):
            self.counts["failed"] += 1
        for key, rows in self.months.items():
            vault.save(
                self.data / f"{key}.jsonl.gz.enc", sorted(rows.values(), key=lambda r: (r["published"], r["id"]))
            )
        vault.save(holdings_path, holdings)
        return mcap_date


def run(data: Path, client: nse.Client, today: date, limit: int = 600) -> dict:
    job = Run(data, client, today, limit)
    ok, note, mcap_date = True, "", None
    try:
        mcap_date = job.go()
    except Exception as exc:  # network, format or key: record the kind only, the log is public
        ok, note = False, type(exc).__name__ + (f": {exc}" if isinstance(exc, RuntimeError) else "")
    files = sorted(p.name for p in data.glob("*.enc")) if data.exists() else []
    return write_status(data, ok, source="NSE", note=note, mcap_date=mcap_date, files=files, **job.counts)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("mirror/filings"))
    parser.add_argument("--max-attachments", type=int, default=600)
    args = parser.parse_args(argv)
    vault.require_key()
    today = (datetime.now(UTC) + timedelta(hours=5, minutes=30)).date()
    status = run(args.data, nse.Client(), today, args.max_attachments)
    print(json.dumps(status, indent=1))
    if not status["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
