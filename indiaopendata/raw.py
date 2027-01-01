"""Keep every distinct answer a puller reads, so nothing read is thrown away.

A puller's tidy files (CSV tables, monthly changes) hold only what its app needs today. The answers they are
computed from are kept here too, gzipped, one file per distinct answer:

    <folder>/<key>/<YYYYMMDDTHHMMSSZ>-<first 12 hex digits of its sha256>.<ext>.gz

A new copy is written only when the answer differs from the newest copy kept for that key, so re-reading an
unchanged page adds nothing, and a revised page keeps its earlier version.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_UNSAFE = re.compile(r"[^A-Za-z0-9._=-]+")


def safe_key(key: str) -> str:
    """A relative folder path from a key: each part cleaned, no empty or dot-only parts."""
    parts = [_UNSAFE.sub("_", p).strip("._") for p in key.split("/")]
    parts = [p for p in parts if p]
    if not parts:
        raise ValueError(f"empty key: {key!r}")
    return "/".join(parts)


def keep(folder: Path, key: str, body: bytes, ext: str = "json", now: datetime | None = None) -> Path | None:
    """Save `body` for `key` unless the newest kept copy is the same. Returns the new file, or None."""
    target = folder / safe_key(key)
    digest = hashlib.sha256(body).hexdigest()[:12]
    held = sorted(target.glob("*.gz")) if target.exists() else []
    if held and held[-1].name.split("-", 1)[-1].startswith(digest + "."):
        return None
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    target.mkdir(parents=True, exist_ok=True)
    path = target / f"{stamp}-{digest}.{ext}.gz"
    path.write_bytes(gzip.compress(body, mtime=0))
    return path


def keep_json(folder: Path, key: str, payload: Any, now: datetime | None = None) -> Path | None:
    """keep() for a parsed JSON answer, written in a stable form (sorted keys)."""
    body = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return keep(folder, key, body, "json", now)


def params_key(path: str, params: dict[str, Any]) -> str:
    """A key for an API call: its path, then its query in a fixed order."""
    query = "_".join(f"{k}={params[k]}" for k in sorted(params))
    return f"{path}/{query}" if query else path


def keeping(get: Callable[[str, dict], Any], folder: Path) -> Callable[[str, dict], Any]:
    """Wrap a (path, params) -> JSON getter so every answer it returns is also kept under `folder`."""

    def wrapped(path: str, params: dict) -> Any:
        body = get(path, params)
        keep_json(folder, params_key(path, params), body)
        return body

    return wrapped
