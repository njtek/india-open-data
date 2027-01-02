"""Read RBI's monthly press release list and the hidden form fields needed to ask for another month."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from urllib.parse import parse_qs, urljoin, urlsplit

from indiaopendata.liquidity.parse.common import cell_text, soup
from indiaopendata.liquidity.sources import ReleaseKind, release_kind, release_slug_id, wss_table_id

_DATE = re.compile(r"^[A-Z][a-z]{2} \d{1,2}, \d{4}$")


@dataclass(frozen=True)
class ListedRelease:
    prid: int
    title: str
    listed_on: date | None
    kind: ReleaseKind | None
    slug: str = ""  # on the new site (from 2027): the release's address, which its text is read by


def parse_press_release_list(html: str, page_url: str) -> list[ListedRelease]:
    """Press releases on a list page, newest first as RBI shows them, each with the date header above it."""
    page = soup(html)
    table = page.find("table", class_="tablebg")
    if table is None:
        return []
    found: list[ListedRelease] = []
    seen: set[int] = set()
    listed_on: date | None = None
    for row in table.find_all("tr"):
        header = row.find("td", class_="tableheader")
        if header is not None:
            text = cell_text(header)
            if _DATE.match(text):
                listed_on = datetime.strptime(text, "%b %d, %Y").date()
            continue
        for link in row.find_all("a", href=True):
            prid = prid_from(urljoin(page_url, link["href"]))
            title = cell_text(link)
            if prid is None or not title or prid in seen:
                continue
            seen.add(prid)
            found.append(ListedRelease(prid, title, listed_on, release_kind(title)))
    return found


def parse_listing_items(text: str) -> tuple[list[ListedRelease], int]:
    """One page of the new site's press release list (its content API's JSON), and how many pages there are."""
    data = json.loads(text)
    found: list[ListedRelease] = []
    for item in data.get("items") or []:
        slug, title = str(item.get("slug") or ""), " ".join(str(item.get("title") or "").split())
        nid = release_slug_id(slug)
        if nid is None or not title:
            continue
        on = str(item.get("date_iso") or "")[:10]
        listed_on = date.fromisoformat(on) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", on) else None
        found.append(ListedRelease(nid, title, listed_on, release_kind(title), slug))
    pages = int((data.get("pagination") or {}).get("total_pages") or 0)
    return found, pages


@dataclass(frozen=True)
class ListedWssTable:
    nid: int
    title: str
    slug: str
    listed_on: date | None


def parse_wss_listing(text: str) -> tuple[list[ListedWssTable], int]:
    """One page of the new site's WSS list (its content API's JSON): the tables, not the issues, and how
    many pages there are."""
    data = json.loads(text)
    found: list[ListedWssTable] = []
    for item in data.get("items") or []:
        slug, title = str(item.get("slug") or ""), " ".join(str(item.get("title") or "").split())
        nid = wss_table_id(slug)
        if nid is None or not title:
            continue
        on = str(item.get("date_iso") or "")[:10]
        listed_on = date.fromisoformat(on) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", on) else None
        found.append(ListedWssTable(nid, title, slug, listed_on))
    pages = int((data.get("pagination") or {}).get("total_pages") or 0)
    return found, pages


def form_fields(html: str) -> dict[str, str]:
    """Hidden ASP.NET form fields, to post back for another year or month."""
    form = soup(html).find("form", id="form1")
    if form is None:
        return {}
    return {
        field["name"]: field.get("value", "")
        for field in form.find_all("input", attrs={"type": "hidden"})
        if field.get("name")
    }


def prid_from(url: str) -> int | None:
    query = {k.lower(): v for k, v in parse_qs(urlsplit(url).query).items()}
    value = query.get("prid", [None])[0]
    return int(value) if value and value.isdigit() else None
