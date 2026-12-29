"""Read CAG's State Accounts Report pages: the state list and, per state, the documents on each tab.

The page groups documents by tab (Accounts at a Glance, Appropriation Accounts, Finance Accounts,
Monthly Key Indicators, FA&AA data) and, inside a tab, by fiscal year heading ("2025 - 26"). Each
document has a label ("March(Pre), 2025") and a PDF link; some Monthly Key Indicators also have an
Excel link ("Click Here"). The page is read as one stream of text and links in document order, so
small changes to its markup do not break it.
"""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import asdict, dataclass

from bs4 import BeautifulSoup, NavigableString, Tag

BASE = "https://cag.gov.in/en/state-accounts-report"
DOC_HOSTS = ("d1jmc0u14z2tmp.cloudfront.net", "cag.gov.in")
TABS = {
    "accounts at a glance": "aag",
    "appropriation accounts": "appropriation",
    "finance accounts": "finance",
    "monthly key indicators": "mki",
    "fa&aa data": "faaa",
}
YEAR = re.compile(r"^\s*(20\d\d)\s*[-–]\s*(\d\d)(\d\d)?\s*$")
SKIP_LABELS = {"download", "click here", "pdf", "excel", "view", ""}


@dataclass(frozen=True)
class State:
    id: str
    name: str

    @property
    def slug(self) -> str:
        return re.sub(r"[^a-z0-9]+", "-", self.name.lower().split("(")[0]).strip("-")


@dataclass(frozen=True)
class Document:
    state_id: str
    state: str
    tab: str  # aag, appropriation, finance, mki, faaa
    fiscal_year: str  # "2025-26", or "" when no heading was found
    label: str  # as the page shows it, e.g. "March(Pre), 2025"
    url: str
    kind: str  # pdf, xlsx, xls, other
    archive: bool

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def state_url(state_id: str, archive: bool = False) -> str:
    query = {"defuat_state_id": state_id}  # CAG's own spelling
    if archive:
        query = {"arch": "1", **query}
    return f"{BASE}?{urllib.parse.urlencode(query)}"


def parse_states(html: str) -> list[State]:
    soup = BeautifulSoup(html, "lxml")
    seen: dict[str, State] = {}
    for a in soup.find_all("a", href=True):
        query = urllib.parse.parse_qs(urllib.parse.urlparse(a["href"]).query)
        ids = query.get("defuat_state_id")
        name = " ".join(a.get_text(" ").split())
        if ids and ids[0].isdigit() and name and ids[0] not in seen:
            seen[ids[0]] = State(ids[0], name)
    return list(seen.values())


def _tab_of(node: Tag, tab_ids: dict[str, str]) -> str | None:
    for parent in node.parents:
        if isinstance(parent, Tag) and parent.get("id") in tab_ids:
            return tab_ids[parent["id"]]
    return None


def _tab_ids(soup: BeautifulSoup) -> dict[str, str]:
    """{"tab-360": "mki"}: the panes the tab buttons point to (href="#tab-360" or data-bs-target)."""
    out: dict[str, str] = {}
    for el in soup.find_all(["a", "button", "li"]):
        target = el.get("href") or el.get("data-bs-target") or el.get("data-target") or el.get("aria-controls") or ""
        name = " ".join(el.get_text(" ").split()).lower()
        if name in TABS and target:
            out[target.lstrip("#")] = TABS[name]
    return out


def _kind(url: str) -> str:
    path = urllib.parse.urlparse(url).path.lower()
    for ext in ("pdf", "xlsx", "xls"):
        if path.endswith("." + ext):
            return ext
    return "other"


def _fiscal_year(text: str) -> str | None:
    match = YEAR.match(text)
    if not match:
        return None
    start = int(match[1])
    end = match[3] or match[2]  # "2025 - 26" or "2025-2026"
    if match[3]:
        end = match[3]
    if int(end) != (start + 1) % 100:
        return None
    return f"{start}-{(start + 1) % 100:02d}"


def parse_documents(html: str, state: State, archive: bool) -> list[Document]:
    soup = BeautifulSoup(html, "lxml")
    tab_ids = _tab_ids(soup)
    main = soup.find("main") or soup.body or soup
    out: list[Document] = []
    seen: set[str] = set()
    year: dict[str, str] = {}
    label: dict[str, str] = {}
    for node in main.descendants:
        if isinstance(node, NavigableString):
            if not isinstance(node.parent, Tag) or node.parent.name in ("script", "style", "a"):
                continue
            text = " ".join(str(node).split())
            tab = _tab_of(node.parent, tab_ids) if tab_ids else None
            fy = _fiscal_year(text)
            key = tab or ""
            if fy:
                year[key] = fy
            elif text.lower() not in SKIP_LABELS and len(text) <= 120:
                label[key] = text
            continue
        if not (isinstance(node, Tag) and node.name == "a" and node.get("href")):
            continue
        url = urllib.parse.urljoin(BASE, node["href"].strip())
        host = urllib.parse.urlparse(url).netloc
        kind = _kind(url)
        if host not in DOC_HOSTS or kind == "other" or url in seen:
            continue
        seen.add(url)
        tab = _tab_of(node, tab_ids) if tab_ids else None
        key = tab or ""
        text = " ".join(node.get_text(" ").split())
        doc_label = label.get(key, "") if text.lower() in SKIP_LABELS else text
        out.append(Document(state.id, state.name, tab or "", year.get(key, ""), doc_label, url, kind, archive))
    return out
