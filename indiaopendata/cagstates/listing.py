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

from bs4 import BeautifulSoup, Tag

BASE = "https://cag.gov.in/en/state-accounts-report"
DOC_HOSTS = ("d1jmc0u14z2tmp.cloudfront.net", "cag.gov.in")
TABS = {
    "accounts at a glance": "aag",
    "appropriation accounts": "appropriation",
    "finance accounts": "finance",
    "monthly key indicators": "mki",
    "fa&aa data": "faaa",
}
YEAR = re.compile(r"^\s*((?:19|20)\d\d)\s*[-–]\s*(\d\d)(\d\d)?\s*$")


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


def fiscal_year(text: str) -> str | None:
    """ "2025 - 26" -> "2025-26"; None when the text is not a fiscal year heading."""
    match = YEAR.match(text)
    if not match or int(match[3] or match[2]) != (int(match[1]) + 1) % 100:
        return None
    return f"{match[1]}-{(int(match[1]) + 1) % 100:02d}"


def _text(el: Tag) -> str:
    return " ".join(el.get_text(" ").split())


def parse_documents(html: str, state: State, archive: bool) -> list[Document]:
    """Every PDF or Excel link on one state page, with its tab, fiscal year heading and label.

    A year group opens with a `div.accTrigger` ("2025 - 26"); each `li` under it is one document: its first
    `h5` is the label, its links the files. Accounts at a Glance has no groups: its label is the year.
    """
    soup = BeautifulSoup(html, "lxml")
    out: list[Document] = []
    seen: set[str] = set()
    for pane_id, tab in _tab_ids(soup).items():
        pane = soup.find(id=pane_id)
        if pane is None:
            continue
        year = ""
        for el in pane.find_all(["div", "li"]):
            if el.name == "div" and "accTrigger" in (el.get("class") or []):
                year = fiscal_year(_text(el)) or ""
                continue
            if el.name != "li":
                continue
            heading = el.find("h5")
            label = _text(heading) if heading else ""
            for a in el.find_all("a", href=True):
                url = urllib.parse.urljoin(BASE, a["href"].strip())
                kind = _kind(url)
                if urllib.parse.urlparse(url).netloc not in DOC_HOSTS or kind == "other" or url in seen:
                    continue
                seen.add(url)
                fy = year or fiscal_year(label) or ""
                out.append(Document(state.id, state.name, tab, fy, label, url, kind, archive))
    return out
