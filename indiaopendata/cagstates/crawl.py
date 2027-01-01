"""Mirror CAG's State Accounts Report documents into the `cag-states/` dataset.

python -m indiaopendata.cagstates.crawl --data mirror/cag-states --raw raw-new [--tabs mki] [--states 64,93]

Files under `--data` (published to the data branch):
- `pages/<state>.html`, `pages/<state>-archive.html`, `pages/states.html`: the list pages, newest copy.
- `page-versions/<page>/<time>-<sha>.html.gz`: every distinct copy of those list pages, so a document CAG later
  drops from a list is still on record (see `indiaopendata/raw.py`).
- `documents.jsonl`: every document the pages list, one per line. Once held: `path`, `sha256`, `bytes`,
  `asset` (the release asset that holds the file) and, for PDFs, `text` (the text file) and `text_chars`.
- `text/<state>/<tab>/<fiscal year>/<file>.txt.gz`: each PDF's text, read by `pdftotext -layout`, gzipped.
- `status.json`: when the run finished, how many documents are listed and held, and any failures.

Files under `--raw` (this run's new documents only, byte for byte, at the document's `path`): the
workflow adds them to the zip files of the `cag-states-raw` release, one per state, tab and fiscal year,
so the data branch stays small. A link is fetched once: CAG gives a corrected file a new address, so a
new address is a new file and old ones are kept.

Only Monthly Key Indicators are fetched by default. The other tabs are listed; their files run to
megabytes (Accounts at a Glance) or tens of megabytes (Finance Accounts) a state a year.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from indiaopendata.cagstates.listing import BASE, DOC_HOSTS, Document, State, parse_documents, parse_states, state_url
from indiaopendata.raw import keep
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
                parts = urllib.parse.urlsplit(url)
                safe = parts._replace(path=urllib.parse.quote(urllib.parse.unquote(parts.path)))
                request = urllib.request.Request(urllib.parse.urlunsplit(safe), headers={"User-Agent": USER_AGENT})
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
    """`<state>/<tab>/<fiscal year>/<8 hex of the address>-<file name>`: older file names repeat."""
    name = Path(urllib.parse.unquote(urllib.parse.urlparse(doc.url).path)).name
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_") or "document"
    tag = hashlib.sha256(doc.url.encode("utf-8")).hexdigest()[:8]
    return Path(state.slug) / (doc.tab or "other") / (doc.fiscal_year or "undated") / f"{tag}-{name}"


def asset_name(path: Path) -> str:
    """The release asset that holds a document: `<tab>_<state>_<fiscal year>.zip`."""
    state, tab, year = path.parts[:3]
    return f"{tab}_{state}_{year}.zip"


def pdf_text(pdf: Path) -> str | None:
    """The PDF's text with its layout kept, or None when `pdftotext` is missing or fails."""
    if shutil.which("pdftotext") is None:
        return None
    try:
        done = subprocess.run(  # noqa: S603 - fixed program, our own file
            ["pdftotext", "-layout", "-enc", "UTF-8", str(pdf), "-"], capture_output=True, timeout=120, check=False
        )
    except subprocess.TimeoutExpired:
        return None
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else None


def fetch_order(doc: Document) -> tuple[int, int]:
    """Year-end (March) reports first, newest year first: they hold the full-year figures."""
    year = int(doc.fiscal_year[:4]) if doc.fiscal_year else 0
    return (0 if doc.label.lower().startswith("march") else 1, -year)


def crawl(
    data: Path,
    raw: Path,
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
    keep(data / "page-versions", "states", states_html.encode("utf-8"), "html")
    states = parse_states(states_html)
    if not states:
        raise RuntimeError("no states found on the State Accounts Report page")
    if only_states:
        states = [s for s in states if s.id in only_states]
    manifest_path = data / "documents.jsonl"
    manifest = _read_manifest(manifest_path)
    for row in manifest.values():  # text was first kept uncompressed
        old = data / str(row.get("text", ""))
        if old.suffix == ".txt" and old.is_file():
            old.with_suffix(".txt.gz").write_bytes(gzip.compress(old.read_bytes(), mtime=0))
            old.unlink()
            row["text"] = str(row["text"]) + ".gz"
    shutil.rmtree(data / "derived", ignore_errors=True)  # scores are no longer published here
    if (data / "raw").exists():  # the first preview kept files on the data branch; they now go to the release
        shutil.rmtree(data / "raw")
        for row in manifest.values():
            if str(row.get("path", "")).startswith("raw/"):
                for key in ("path", "sha256", "bytes", "fetched_at"):
                    row.pop(key, None)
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
            keep(data / "page-versions", name, html.encode("utf-8"), "html")
            docs = parse_documents(html, state, archive)
            if not docs and not archive:
                failures.append(f"{state.name}: no documents found")
            listed += [(d, state) for d in docs]
    fetched = 0
    listed.sort(key=lambda pair: fetch_order(pair[0]))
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
        (raw / rel).parent.mkdir(parents=True, exist_ok=True)
        (raw / rel).write_bytes(body)
        row.update(path=rel.as_posix(), sha256=hashlib.sha256(body).hexdigest(), bytes=len(body))
        row["asset"] = asset_name(rel)
        if doc.kind == "pdf":
            text = pdf_text(raw / rel)
            if text is not None:
                text_rel = Path("text") / rel.with_suffix(".txt.gz")
                (data / text_rel).parent.mkdir(parents=True, exist_ok=True)
                (data / text_rel).write_bytes(gzip.compress(text.encode("utf-8"), mtime=0))
                row.update(text=text_rel.as_posix(), text_chars=len(text.strip()))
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
    ap.add_argument("--raw", type=Path, required=True, help="where this run's new documents go")
    ap.add_argument("--tabs", default="mki", help="tabs whose documents are fetched (others are only listed)")
    ap.add_argument("--states", default="", help="comma-separated state ids (default: all)")
    ap.add_argument("--max-docs", type=int, default=None)
    args = ap.parse_args(argv)
    only = {s for s in args.states.split(",") if s} or None
    try:
        summary = crawl(args.data, args.raw, Polite(), set(args.tabs.split(",")), only, args.max_docs)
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
