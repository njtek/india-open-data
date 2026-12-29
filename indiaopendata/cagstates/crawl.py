"""Mirror CAG's State Accounts Report documents into the `cag-states/` dataset.

python -m indiaopendata.cagstates.crawl --data mirror/cag-states [--tabs mki,aag] [--states 64,93] [--max-docs N]

Files:
- `pages/<state>.html`, `pages/<state>-archive.html`, `pages/states.html`: the list pages, newest copy only.
- `documents.jsonl`: every document the pages list, one per line, with `path`, `sha256` and `bytes` once held.
- `raw/<state>/<tab>/<fiscal year>/<file>`: the documents, byte for byte. A link is fetched once: CAG
  gives a corrected file a new address, so a new address is a new file and old ones are kept.
- `status.json`: when the run finished, how many documents are listed and held, and any failures.

Finance Accounts and Appropriation Accounts are listed but not fetched by default: they run to tens of
megabytes a state a year. Pass `--tabs` to fetch them.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from indiaopendata.cagstates.listing import BASE, DOC_HOSTS, Document, State, parse_documents, parse_states, state_url
from indiaopendata.status import write_status

USER_AGENT = "india-open-data/0.1 (open mirror of public data; one request every few seconds; +https://github.com/njtek/india-open-data)"
PAUSE_S = 2.5
MAX_BYTES = 60_000_000

Getter = Callable[[str], bytes]


class Polite:
    def __init__(self, pause_s: float = PAUSE_S) -> None:
        self.pause_s = pause_s
        self.last = 0.0

    def __call__(self, url: str) -> bytes:
        host = urllib.parse.urlparse(url).netloc
        if host not in DOC_HOSTS:
            raise ValueError(f"refusing to fetch from {host}")
        last_error = ""
        for attempt in range(3):
            wait = self.last + self.pause_s - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self.last = time.monotonic()
            try:
                request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(request, timeout=120) as response:  # noqa: S310 - hosts checked above
                    body = response.read(MAX_BYTES + 1)
                if len(body) > MAX_BYTES:
                    raise RuntimeError("file too large")
                return body
            except (urllib.error.URLError, TimeoutError) as exc:
                last_error = f"{type(exc).__name__}: {getattr(exc, 'code', '') or getattr(exc, 'reason', '')}"
                if isinstance(exc, urllib.error.HTTPError) and exc.code < 500 and exc.code != 429:
                    break
            time.sleep(10 * (attempt + 1))
        raise RuntimeError(f"{host} failed ({last_error})")


def _read_manifest(path: Path) -> dict[str, dict[str, object]]:
    if not path.exists():
        return {}
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return {str(r["url"]): r for r in rows}


def _write_manifest(path: Path, rows: dict[str, dict[str, object]]) -> None:
    ordered = sorted(rows.values(), key=lambda r: (r["state"], r["tab"], r["fiscal_year"], r["label"], r["url"]))
    text = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in ordered)
    path.write_text(text, encoding="utf-8")


def doc_path(doc: Document, state: State) -> Path:
    name = Path(urllib.parse.urlparse(doc.url).path).name
    return Path("raw") / state.slug / (doc.tab or "other") / (doc.fiscal_year or "undated") / name


def crawl(
    data: Path,
    get: Getter,
    tabs: set[str],
    only_states: set[str] | None = None,
    max_docs: int | None = None,
) -> dict[str, object]:
    pages = data / "pages"
    pages.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []
    states_html = get(BASE).decode("utf-8", "replace")
    (pages / "states.html").write_text(states_html, encoding="utf-8")
    states = parse_states(states_html)
    if not states:
        raise RuntimeError("no states found on the State Accounts Report page")
    if only_states:
        states = [s for s in states if s.id in only_states]
    manifest_path = data / "documents.jsonl"
    manifest = _read_manifest(manifest_path)
    listed: list[tuple[Document, State]] = []
    for state in states:
        for archive in (False, True):
            url = state_url(state.id, archive)
            try:
                html = get(url).decode("utf-8", "replace")
            except RuntimeError as exc:
                failures.append(f"{state.name}{' archive' if archive else ''}: {exc}")
                continue
            name = state.slug + ("-archive" if archive else "")
            (pages / f"{name}.html").write_text(html, encoding="utf-8")
            docs = parse_documents(html, state, archive)
            if not docs and not archive:
                failures.append(f"{state.name}: no documents found")
            listed += [(d, state) for d in docs]
    fetched = 0
    for doc, state in listed:
        row = manifest.get(doc.url) or {}
        row.update(doc.to_dict())
        row.setdefault("first_listed", datetime.now(UTC).date().isoformat())
        manifest[doc.url] = row
        if doc.tab not in tabs or row.get("path") or (max_docs is not None and fetched >= max_docs):
            continue
        try:
            body = get(doc.url)
        except RuntimeError as exc:
            failures.append(f"{doc.url}: {exc}")
            continue
        fetched += 1
        rel = doc_path(doc, state)
        (data / rel).parent.mkdir(parents=True, exist_ok=True)
        (data / rel).write_bytes(body)
        row.update(path=rel.as_posix(), sha256=hashlib.sha256(body).hexdigest(), bytes=len(body))
        row["fetched_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        if fetched % 25 == 0:
            _write_manifest(manifest_path, manifest)
    _write_manifest(manifest_path, manifest)
    wanted = [r for r in manifest.values() if r["tab"] in tabs]
    return {
        "states": len(states),
        "listed": len(manifest),
        "wanted": len(wanted),
        "held": sum(1 for r in wanted if r.get("path")),
        "fetched_this_run": fetched,
        "failures": failures[:50],
        "failure_count": len(failures),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--tabs", default="mki,aag", help="tabs whose documents are fetched (others are only listed)")
    ap.add_argument("--states", default="", help="comma-separated state ids (default: all)")
    ap.add_argument("--max-docs", type=int, default=None)
    args = ap.parse_args(argv)
    only = {s for s in args.states.split(",") if s} or None
    try:
        summary = crawl(args.data, Polite(), set(args.tabs.split(",")), only, args.max_docs)
    except RuntimeError as exc:
        write_status(args.data, False, error=str(exc))
        print(f"failed: {exc}")
        return 1
    ok = summary["failure_count"] == 0 and summary["held"] == summary["wanted"]
    write_status(args.data, ok, **summary)
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
