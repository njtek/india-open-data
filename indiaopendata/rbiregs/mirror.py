"""Keep an open mirror of the RBI regulation pages that apply to commercial banks.

    python -m indiaopendata.rbiregs.mirror --out mirror/rbi-regs --back-to 2016 --docs 300

Pages are kept exactly as RBI serves them, in the polite fetcher's cache layout:
`pages/<first 32 hex digits of sha256(url or cache key)>/index.json` plus one file per distinct body.
Each document is fetched once. A Master Direction is fetched again when its date on the list changes,
because RBI amends it in place. `listed.json` keeps the dates seen on each list, and `status.json`
says when the run finished and whether a reader can rely on it (no failed page, no pending re-read).
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from indiaopendata.prune import keep_latest
from indiaopendata.rbiregs.fetch import FetchError, PoliteFetcher
from indiaopendata.rbiregs.http import HttpBackend
from indiaopendata.rbiregs.parse.detail import PreviousVersion, parse_document, parse_previous_versions
from indiaopendata.rbiregs.parse.listing import ListEntry, form_fields, parse_listing
from indiaopendata.rbiregs.parse.tables import CircularRow, parse_circular_tables
from indiaopendata.rbiregs.sources import (
    BASE,
    MASTER_DIRECTION_GROUPS,
    TABLE_SOURCES,
    SourceKind,
    master_direction_group_url,
    source,
)
from indiaopendata.rbiregs.tags import entity_tags, for_commercial_banks
from indiaopendata.status import write_status

NOTIFICATIONS_URL = f"{BASE}/NotificationUser.aspx"
DAY_S = 24 * 3600
# Lists are read again on every daily run, but not twice in one day (the backup run reuses them).
LIST_MAX_AGE_S = 6 * 3600
# Older years' notification lists rarely change: read them once a week.
OLD_YEAR_MAX_AGE_S = 7 * DAY_S
# Pages failing one after another mean RBI is down or turning the crawler away: stop and let the next run try.
MAX_FAILS_IN_A_ROW = 5
DEFAULT_LISTS = ("drafts", "draft_directions_by_entity", "faqs")
# Lists whose rows are kept but whose documents are not fetched. Read weekly: the withdrawn list is 3.5 MB.
LIST_ONLY = ("withdrawn_circulars",)
# A max age below zero makes the fetcher read the page again even when it was read a moment ago.
FETCH_AGAIN = -1.0


class Mirror:
    """The mirror folder: pages (via the fetcher's cache) and the dates seen on each list."""

    def __init__(self, root: Path, fetcher: PoliteFetcher) -> None:
        self.root = root
        self.fetcher = fetcher
        self._listed_path = root / "listed.json"
        raw = json.loads(self._listed_path.read_text(encoding="utf-8")) if self._listed_path.exists() else {}
        self.listed: dict[str, dict[str, list[str]]] = raw
        self.failed: list[str] = []
        self.pending_reread: list[str] = []
        self.list_keys: set[str] = set()

    def has(self, url: str) -> bool:
        return self.fetcher.latest(url) is not None

    def dates(self, kind: SourceKind, url: str) -> list[str]:
        return self.listed.get(kind.value, {}).get(url, [])

    def note_date(self, kind: SourceKind, url: str, when: str) -> None:
        seen = self.listed.setdefault(kind.value, {}).setdefault(url, [])
        if when not in seen:
            seen.append(when)
            seen.sort()

    def save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self._listed_path.write_text(json.dumps(self.listed, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def _when(entry: ListEntry | CircularRow) -> str:
    value = entry.listed_on if isinstance(entry, ListEntry) else entry.issued_on
    return value.isoformat() if value is not None else ""


def row_for_banks(entry: ListEntry | CircularRow) -> bool:
    """Skip a list row filed under, or titled for, other entities only (NBFCs, co-operative banks…)."""
    group = entry.group if isinstance(entry, ListEntry) else entry.section
    return for_commercial_banks(entity_tags(entry.title, "", group), entry.title)


def to_fetch(mirror: Mirror, kind: SourceKind, entries: list) -> list[tuple[object, bool]]:
    """Rows whose page is not mirrored yet, or whose date on this list is new. True marks a re-read."""
    keep = []
    for entry in entries:
        if not entry.url or not row_for_banks(entry):
            continue
        if not mirror.has(entry.url):
            keep.append((entry, False))
        elif mirror.dates(kind, entry.url) and _when(entry) not in mirror.dates(kind, entry.url):
            keep.append((entry, True))
    return keep


def notifications_for_year(fetcher: PoliteFetcher, mirror: Mirror, year: int, max_age_s: float) -> list[ListEntry]:
    """Every notification RBI lists for `year`. One page read plus one form post."""
    if not 1991 <= year <= 2100:
        raise ValueError(f"Bad year: {year}")
    key = f"notifications:{year}:0"
    mirror.list_keys.update({NOTIFICATIONS_URL, key})
    start = fetcher.get(NOTIFICATIONS_URL, max_age_s=LIST_MAX_AGE_S)
    form = form_fields(start.text())
    form.update({"hdnYear": str(year), "hdnMonth": "0", "UsrFontCntr$btn": ""})
    page = fetcher.get(NOTIFICATIONS_URL, max_age_s=max_age_s, form=form, cache_key=key)
    return parse_listing(page.text(), NOTIFICATIONS_URL)


def master_directions(fetcher: PoliteFetcher, mirror: Mirror, group_id: int) -> list[ListEntry]:
    url = master_direction_group_url(group_id)
    mirror.list_keys.add(url)
    return parse_listing(fetcher.get(url, max_age_s=LIST_MAX_AGE_S).text(), url)


def source_list(
    fetcher: PoliteFetcher, mirror: Mirror, kind: SourceKind, max_age_s: float = LIST_MAX_AGE_S
) -> list[ListEntry] | list[CircularRow]:
    url = source(kind).list_url
    mirror.list_keys.add(url)
    html = fetcher.get(url, max_age_s=max_age_s).text()
    return parse_circular_tables(html, url) if kind in TABLE_SOURCES else parse_listing(html, url)


def mirror_documents(fetcher: PoliteFetcher, mirror: Mirror, kind: SourceKind, entries: list, docs: int) -> int:
    """Mirror up to `docs` new or changed documents from one list. Returns how many documents were used."""
    todo = to_fetch(mirror, kind, entries)
    waiting = {entry.url for entry, _ in todo}
    failed_in_a_row = 0
    try:
        for entry, reread in todo[:docs]:
            try:
                _mirror_one(fetcher, mirror, entry.url, reread)
                waiting.discard(entry.url)
                failed_in_a_row = 0
            except FetchError as exc:  # one bad page must not end the run; the next run tries it again
                mirror.failed.append(entry.url)
                failed_in_a_row += 1
                print(f"could not fetch, left for the next run: {entry.url} ({exc.__cause__ or exc})")
                if failed_in_a_row >= MAX_FAILS_IN_A_ROW:
                    raise FetchError(f"stopped after {failed_in_a_row} failed pages in a row; RBI may be down") from exc
    finally:
        rereads_left = [entry.url for entry, reread in todo if reread and entry.url in waiting]
        mirror.pending_reread.extend(rereads_left)
        for entry in entries:  # a date is noted once its page is in, so a missed re-read is tried again
            if entry.url and entry.url not in waiting:
                mirror.note_date(kind, entry.url, _when(entry))
    used = min(len(todo), docs)
    print(f"{kind.value}: {len(entries)} list rows, {len(todo)} to fetch, {used} tried")
    return used


def _mirror_one(fetcher: PoliteFetcher, mirror: Mirror, url: str, reread: bool) -> None:
    snap = fetcher.get(url, max_age_s=FETCH_AGAIN if reread else None)
    doc = parse_document(snap.text(), url)
    if doc is None or not doc.previous_versions_url:
        return
    mirror.list_keys.add(doc.previous_versions_url)
    versions: list[PreviousVersion] = parse_previous_versions(
        fetcher.get(doc.previous_versions_url, max_age_s=FETCH_AGAIN if reread else LIST_MAX_AGE_S).text(), url
    )
    for old in versions:
        if mirror.has(old.url):
            continue  # an earlier version never changes once kept
        try:
            fetcher.get(old.url)
        except FetchError:
            print(f"  could not fetch earlier version {old.updated_on}; left for the next run")


def fill_years(newest: int, oldest: int, docs: int, mirror_year) -> list[int]:
    """Mirror `newest` first, then older years, until `docs` documents are used. Returns the years read."""
    seen, left = [], docs
    for year in range(newest, oldest - 1, -1):
        if left <= 0:
            break
        seen.append(year)
        left -= mirror_year(year, left)
    return seen


def _is_list_key(mirror: Mirror):
    return lambda key: key in mirror.list_keys or key.startswith("notifications:")


def run(
    out: Path,
    back_to: int,
    docs: int,
    lists: list[str],
    groups: list[int],
    fetcher=None,
    list_archive: Path | None = None,
) -> dict:
    fetcher = fetcher or PoliteFetcher(HttpBackend(), out / "pages")
    mirror = Mirror(out, fetcher)
    this_year = datetime.now(UTC).year
    stopped = None
    try:

        def mirror_year(year: int, left: int) -> int:
            age = LIST_MAX_AGE_S if year >= this_year - 1 else OLD_YEAR_MAX_AGE_S
            entries = notifications_for_year(fetcher, mirror, year, age)
            return mirror_documents(fetcher, mirror, SourceKind.NOTIFICATIONS, entries, left)

        fill_years(this_year, back_to, docs, mirror_year)
        for name in lists:
            kind = SourceKind(name)
            mirror_documents(fetcher, mirror, kind, source_list(fetcher, mirror, kind), docs)
        for group in groups:
            mirror_documents(
                fetcher, mirror, SourceKind.MASTER_DIRECTIONS, master_directions(fetcher, mirror, group), docs
            )
        for name in LIST_ONLY:
            for entry in source_list(fetcher, mirror, SourceKind(name), OLD_YEAR_MAX_AGE_S):
                if entry.url:
                    mirror.note_date(SourceKind(name), entry.url, _when(entry))
    except FetchError as exc:
        stopped = str(exc)
        print(f"stopped: {exc}")
    finally:
        mirror.save()
        moved = keep_latest(out / "pages", _is_list_key(mirror), list_archive)
        print(f"moved {moved} old copies of list pages to the archive")
    ok = stopped is None and not mirror.failed and not mirror.pending_reread
    return write_status(
        out,
        ok,
        failed_pages=len(mirror.failed),
        pending_rereads=len(set(mirror.pending_reread)),
        stopped=stopped,
        pages=sum(1 for _ in (out / "pages").glob("*/index.json")),
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("mirror/rbi-regs"))
    parser.add_argument("--back-to", type=int, default=2016, help="oldest year of notifications to mirror")
    parser.add_argument("--docs", type=int, default=300, help="most documents to fetch per list in this run")
    parser.add_argument("--lists", default=",".join(DEFAULT_LISTS), help="other lists whose documents are mirrored")
    parser.add_argument(
        "--groups",
        default=",".join(str(g) for g in MASTER_DIRECTION_GROUPS),
        help="Master Direction groups to mirror: commercial banks and every department whose directions bind them",
    )
    parser.add_argument(
        "--list-archive", type=Path, default=None, help="where old list page copies go (kept in the mirror if unset)"
    )
    args = parser.parse_args(argv)
    lists = [name for name in args.lists.split(",") if name]
    groups = [int(g) for g in args.groups.split(",") if g]
    status = run(args.out, args.back_to, args.docs, lists, groups, list_archive=args.list_archive)
    print(json.dumps(status, indent=1))
    if status.get("stopped"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
