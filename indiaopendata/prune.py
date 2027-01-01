"""Move old copies of list pages out of a fetcher cache, into an archive folder.

List pages carry ASP.NET form state that changes on every visit, so each daily read adds a new copy to the
cache. Keeping them all on the data branch would grow it by every day's copies, so only the newest copy stays
there. The older copies are not deleted: they move to an archive folder, which the workflow adds to a GitHub
release (`scripts/archive_release.sh`), and the data branch is published only after that upload worked.
Documents are never moved: every version RBI served stays in the cache.

Archive layout: `<archive>/<cache folder>/<file>` for each moved copy, and one `entries-<time>.jsonl` per run
listing them (cache folder, url, fetched_at, sha256, file), so monthly zips can be merged without clashes.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path


def keep_latest(cache_dir: Path, wanted: Callable[[str], bool], archive: Path | None) -> int:
    """Move all but the newest copy of every cached page whose key `wanted` accepts into `archive`.

    With no archive, nothing is moved or removed. Returns the copies moved.
    """
    if archive is None:
        return 0
    moved: list[dict] = []
    for index_path in sorted(cache_dir.glob("*/index.json")):
        entries = json.loads(index_path.read_text(encoding="utf-8"))
        if len(entries) <= 1 or not wanted(entries[-1].get("url", "")):
            continue
        folder = index_path.parent.name
        for entry in entries[:-1]:
            source = index_path.parent / entry["file"]
            if source.exists():
                target = archive / folder / entry["file"]
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(source, target)
            moved.append({"folder": folder, **entry})
        index_path.write_text(json.dumps(entries[-1:], indent=1), encoding="utf-8")
    if moved:
        archive.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        lines = "".join(json.dumps(m, sort_keys=True) + "\n" for m in moved)
        (archive / f"entries-{stamp}.jsonl").write_text(lines, encoding="utf-8")
    return len(moved)
