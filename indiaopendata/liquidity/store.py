"""Parsed records on disk, as JSON lines under `data/parsed/`.

One file per kind. Records are keyed so a re-read replaces the older copy instead of adding a second.
The app's database (a later step) loads from these files.
"""

from __future__ import annotations

import json
from dataclasses import asdict, fields, is_dataclass
from datetime import date
from pathlib import Path
from typing import Any

from indiaopendata.liquidity.parse.calendars import FxSwap, GSecWeek, TBillAuction
from indiaopendata.liquidity.parse.forwards import ForwardBook
from indiaopendata.liquidity.parse.mmo import MoneyMarketOperations, Operation
from indiaopendata.liquidity.parse.money_map import MoneyTable
from indiaopendata.liquidity.parse.outstanding import OutstandingList, OutstandingSecurity
from indiaopendata.liquidity.parse.wss import RbiBalanceSheet, ReserveMoney


def _encode(value: Any) -> Any:
    if isinstance(value, date):
        return value.isoformat()
    if is_dataclass(value):
        return {k: _encode(v) for k, v in asdict(value).items()}
    if isinstance(value, list):
        return [_encode(v) for v in value]
    if isinstance(value, dict):
        return {k: _encode(v) for k, v in value.items()}
    return value


def _decode(cls: type, data: dict[str, Any]) -> Any:
    values: dict[str, Any] = {}
    for f in fields(cls):
        raw = data.get(f.name)
        if raw is None:
            values[f.name] = None if f.name != "operations" else []
        elif f.name == "operations":
            values[f.name] = [_decode(Operation, op) for op in raw]
        elif isinstance(raw, str) and len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
            values[f.name] = date.fromisoformat(raw)
        else:
            values[f.name] = raw
    return cls(**values)


class Store:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _path(self, name: str) -> Path:
        return self.root / "parsed" / f"{name}.jsonl"

    def _read(self, name: str) -> list[dict[str, Any]]:
        path = self._path(name)
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _write(self, name: str, rows: list[dict[str, Any]]) -> None:
        path = self._path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8")
        tmp.replace(path)

    def _upsert(self, name: str, key: str, new: list[dict[str, Any]]) -> int:
        rows = {r[key]: r for r in self._read(name)}
        before = len(rows)
        for row in new:
            rows[row[key]] = row
        self._write(name, [rows[k] for k in sorted(rows)])
        return len(rows) - before

    # Money Market Operations, one per "as on" date.
    def save_mmo(self, records: list[tuple[int, MoneyMarketOperations]]) -> int:
        rows = [{**_encode(r), "prid": prid} for prid, r in records]
        return self._upsert("mmo", "as_on", rows)

    def mmo(self) -> list[MoneyMarketOperations]:
        return [_decode(MoneyMarketOperations, row) for row in self._read("mmo")]

    # Calendars and swaps, keyed by the press release they came from.
    def save_release_items(self, name: str, prid: int, released_on: date | None, items: list[Any]) -> int:
        row = {"prid": prid, "released_on": _encode(released_on), "items": _encode(items)}
        return self._upsert(name, "prid", [row])

    def tbill_auctions(self) -> list[TBillAuction]:
        return _latest_items(self._read("tbill_calendar"), TBillAuction, ("auction_on", "tenor_days"))

    def gsec_weeks(self) -> list[GSecWeek]:
        return _latest_items(self._read("gsec_calendar"), GSecWeek, ("week_start",))

    def fx_swaps(self) -> list[FxSwap]:
        return [_decode(FxSwap, item) for row in self._read("fx_swap") for item in row["items"]]

    # CGA's Union Government Accounts at a Glance, one per month.
    def save_cga(self, record: Any) -> int:
        return self._upsert("cga_accounts", "as_on", [_encode(record)])

    def cga_months(self) -> set[str]:
        return {row["as_on"] for row in self._read("cga_accounts")}

    # Weekly Statistical Supplement tables and RBI's forward book, one row per date.
    def save_dated(self, name: str, record: Any, page_id: int) -> int:
        return self._upsert(name, "as_on", [{**_encode(record), "page_id": page_id}])

    def rbi_balance_sheets(self) -> list[RbiBalanceSheet]:
        return [_decode(RbiBalanceSheet, row) for row in self._read("wss_rbi_balance")]

    def reserve_money(self) -> list[ReserveMoney]:
        return [_decode(ReserveMoney, row) for row in self._read("wss_reserve_money")]

    # The full money tables of the WSS, for LiquidityLens's Money map page: one file per table, one row per date.
    def save_money_table(self, found: MoneyTable, page_id: int) -> None:
        """Keep the first page RBI printed for a date. It prints each fortnight's table again a week later,
        and has once put an old date on a newer table (June 12, 2026), which must not replace the real one."""
        name = f"money_{found.table}"
        kept = next((r for r in self._read(name) if r["as_on"] == found.as_on.isoformat()), None)
        if kept is None or page_id <= kept["page_id"]:
            self._upsert(name, "as_on", [{**_encode(found), "page_id": page_id}])

    def money_tables(self, table: str) -> list[MoneyTable]:
        return [_decode(MoneyTable, row) for row in self._read(f"money_{table}")]

    def forward_books(self) -> list[ForwardBook]:
        return [_decode(ForwardBook, row) for row in self._read("forward_book")]

    def save_outstanding(self, found: OutstandingList) -> int:
        return self._upsert("gsec_outstanding", "as_on", [_encode(found)])

    def outstanding_lists(self) -> list[OutstandingList]:
        """Every monthly list of Government securities outstanding kept, oldest first."""
        lists = [
            OutstandingList(
                date.fromisoformat(row["as_on"]),
                [_decode(OutstandingSecurity, s) for s in row["securities"]],
                row.get("total"),
            )
            for row in self._read("gsec_outstanding")
        ]
        return sorted(lists, key=lambda found: found.as_on)

    # RBI's reserves template (SDDS): the same net forward buckets as the Bulletin's forward book, out
    # about four weeks sooner. One row per month end; `page` is the template's page name.
    def save_template_book(self, book: ForwardBook, page: str) -> int:
        return self._upsert("sdds_forward_book", "as_on", [{**_encode(book), "page": page}])

    def template_books(self) -> list[ForwardBook]:
        return [_decode(ForwardBook, row) for row in self._read("sdds_forward_book")]

    def template_pages(self) -> set[str]:
        """Pages of templates kept in full. One kept without its over 1 year bucket is read again."""
        return {str(r["page"]) for r in self._read("sdds_forward_book") if r.get("over_1y") is not None}

    # The IMF's copy of the template (IRFCL): the same buckets, read from the IMF's data API. One row per
    # month end; `released_on_estimated` marks a date that no RBI page gave (see crawl_imf_forward_book).
    def save_imf_books(self, books: list[tuple[ForwardBook, bool]]) -> int:
        rows = [{**_encode(b), "source": "IMF IRFCL", "released_on_estimated": est} for b, est in books]
        return self._upsert("imf_forward_book", "as_on", rows)

    def imf_books(self) -> list[ForwardBook]:
        return [_decode(ForwardBook, row) for row in self._read("imf_forward_book")]

    def imf_rows(self) -> list[dict[str, Any]]:
        return self._read("imf_forward_book")

    def forward_book_pages(self) -> dict[int, date]:
        """Bulletin page id of each forward book kept, with its 'as on' date."""
        return {int(r["page_id"]): date.fromisoformat(r["as_on"]) for r in self._read("forward_book")}

    # Which WSS pages have been read, and what each held.
    def wss_pages(self) -> dict[int, str]:
        return {int(r["page_id"]): r["kind"] for r in self._read("wss_seen")}

    def wss_slugs(self) -> dict[int, str]:
        """New-site WSS tables: node id to address, so a kept copy can be read again."""
        return {int(r["page_id"]): r["slug"] for r in self._read("wss_seen") if r.get("slug")}

    def mark_wss_pages(self, pages: dict[int, str], slugs: dict[int, str] | None = None) -> None:
        rows = [
            {"page_id": k, "kind": v} | ({"slug": slugs[k]} if slugs and k in slugs else {}) for k, v in pages.items()
        ]
        self._upsert("wss_seen", "page_id", rows)

    # Which Bulletin pages have been probed for the forward book, and whether each held it.
    def bulletin_pages(self) -> dict[int, str]:
        return {int(r["page_id"]): r["kind"] for r in self._read("bulletin_seen")}

    def mark_bulletin_pages(self, pages: dict[int, str]) -> None:
        self._upsert("bulletin_seen", "page_id", [{"page_id": k, "kind": v} for k, v in pages.items()])

    # Which press releases have been read, so a run does not fetch them again.
    def seen_prids(self) -> set[int]:
        return {int(r["prid"]) for r in self._read("seen")}

    def seen_rows(self) -> list[dict[str, Any]]:
        return self._read("seen")

    def mark_seen(self, prid: int, kind: str, title: str, ok: bool, slug: str = "") -> None:
        row = {"prid": prid, "kind": kind, "title": title, "ok": ok} | ({"slug": slug} if slug else {})
        self._upsert("seen", "prid", [row])


def _latest_items(rows: list[dict[str, Any]], cls: type, key: tuple[str, ...]) -> list[Any]:
    """Items from every release; where two releases cover the same slot, the later release wins."""
    chosen: dict[tuple[Any, ...], Any] = {}
    for row in sorted(rows, key=lambda r: (r.get("released_on") or "", r["prid"])):
        for item in row["items"]:
            record = _decode(cls, item)
            chosen[tuple(getattr(record, k) for k in key)] = record
    return [chosen[k] for k in sorted(chosen)]
