"""Encrypted monthly record files. NSE's terms do not allow republishing, so nothing readable is published.

Each file is gzip then `openssl enc -aes-256-cbc -pbkdf2`, keyed by the FILINGS_KEY environment variable.
"""

from __future__ import annotations

import gzip
import json
import os
import subprocess
from pathlib import Path
from typing import Any

KEY_ENV = "FILINGS_KEY"
_OPENSSL = ["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "100000", "-md", "sha256", "-pass", f"env:{KEY_ENV}"]


def require_key() -> None:
    if len(os.environ.get(KEY_ENV, "")) < 32:
        raise SystemExit(f"{KEY_ENV} is missing or shorter than 32 characters; refusing to run")


def save(path: Path, value: Any) -> None:
    require_key()
    packed = gzip.compress(json.dumps(value, sort_keys=True).encode("utf-8"), mtime=0)
    sealed = subprocess.run(_OPENSSL, input=packed, capture_output=True, check=True).stdout
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(sealed)


def load(path: Path, default: Any) -> Any:
    """The kept value, or `default` when there is no file. A wrong key raises, so nothing is overwritten."""
    if not path.exists():
        return default
    require_key()
    opened = subprocess.run([*_OPENSSL, "-d"], input=path.read_bytes(), capture_output=True, check=True).stdout
    return json.loads(gzip.decompress(opened))
