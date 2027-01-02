"""Read one press release page: its date, title and body."""

from __future__ import annotations

import html as html_lib
import json
from dataclasses import dataclass
from datetime import date

from bs4 import Tag

from indiaopendata.liquidity.parse.common import cell_text, first_date, soup


@dataclass(frozen=True)
class Release:
    title: str
    released_on: date | None
    body: Tag | None
    text: str


def parse_release(html: str) -> Release:
    page = soup(html)
    # RBI's older pages wrap a release in table.tablebg, newer ones in table.brd-ptable1.
    table = page.find("table", class_=["tablebg", "brd-ptable1"])
    if table is None:
        header = page.find("td", class_="tableheader")
        table = header.find_parent("table") if header is not None else None
    if table is None:
        return Release("", None, None, "")
    title, released_on = "", None
    for header in table.find_all("td", class_="tableheader"):
        text = cell_text(header)
        if text.lower().startswith("date") and released_on is None:
            released_on = first_date(text)
        elif text and header.find("b") is not None and not title:
            title = text
    body = table.find("tr", class_="tablecontent1")
    text = cell_text(body) if body is not None else ""
    return Release(title, released_on, body, text)


def release_from_api(text: str) -> str:
    """A new-site press release (its content API's JSON) laid out as an old-site release page, so the same
    parsers read both: the title in bold and the date in header cells, the text in the content row."""
    data = json.loads(text)
    sections = data.get("sections") or []
    hero = next((s.get("data") or {} for s in sections if s.get("widget") == "press_release_hero"), {})
    content = next((s.get("data") or {} for s in sections if s.get("widget") == "press_release_content"), {})
    title = html_lib.escape(" ".join(str(hero.get("title") or data.get("title") or "").split()))
    on = str(hero.get("date_iso") or "")[:10]
    when = date.fromisoformat(on).strftime("%B %d, %Y") if len(on) == 10 else ""
    return (
        '<table class="tablebg"><tr><td class="tableheader"><b>' + title + "</b></td></tr>"
        '<tr><td class="tableheader">Date : ' + when + "</td></tr>"
        '<tr class="tablecontent1"><td>' + str(content.get("body") or "") + "</td></tr></table>"
    )


def release_text(text: str) -> str:
    """A kept release as HTML to parse: old-site pages as they are, new-site API answers laid out alike."""
    return release_from_api(text) if text.lstrip().startswith("{") else text


def wss_table_text(text: str) -> str:
    """A kept WSS table: an old-site page as it is, or a new-site API answer laid out like one, with the
    table's title above it, which the WSS parsers look for."""
    if not text.lstrip().startswith("{"):
        return text
    data = json.loads(text)
    sections = data.get("sections") or []
    body = next((s.get("data") or {} for s in sections if s.get("widget") == "wss_content"), {}).get("body") or ""
    title = html_lib.escape(" ".join(str(data.get("title") or "").split()))
    return (
        '<html><body><table><tr><td class="tableheader"><b>'
        + title
        + "</b></td></tr></table>"
        + str(body)
        + "</body></html>"
    )


def static_page_text(text: str) -> str:
    """A kept data page: an old-site page as it is, or a new-site API answer (a static page) laid out like
    one: its title in bold, then each section's content."""
    if not text.lstrip().startswith("{"):
        return text
    data = json.loads(text)
    title = html_lib.escape(" ".join(str(data.get("title") or "").split()))
    parts = [str((s.get("data") or {}).get("content") or "") for s in data.get("sections") or []]
    return (
        '<html><body><table><tr><td class="tableheader"><b>'
        + title
        + "</b></td></tr></table>"
        + "".join(parts)
        + "</body></html>"
    )
