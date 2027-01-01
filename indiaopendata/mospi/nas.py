"""MoSPI National Accounts (eSankhyiki NAS API), annual national indicators, into the `mospi-nas/` dataset.

python -m indiaopendata.mospi.nas --data mirror/mospi-nas

Reads the 2022-23 base series (current and back series) and the old 2011-12 base series, so the two can be
compared, for the 22 national indicators (GVA by industry, GDP, PFCE, GFCE, GFCF, trade, GNI, saving ...).
BudgetAnalysis uses the GDP levels for its % of GDP ratios and the GVA by industry for sector shares.

Files:
- `pages/nas_<base>_<series>_<frequency>_<indicator>.json.gz`: every record of one request, as MoSPI served it.
- `filters/<base>_<series>_<indicator>.json`: the filter list MoSPI gives for that request.
- `filter-versions/<name>/<time>-<sha>.json.gz`: every distinct filter list, so a changed one keeps the earlier.
- `versions/`: an earlier copy of a page, kept when MoSPI's answer changed.
- `index.json`: per file, the query, the record count and when it was read.
- `status.json`: when the run finished, whether the core pages were read, and counts.
"""

from __future__ import annotations

import argparse
import gzip
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from indiaopendata.mospi.pull import Getter, http_get, read_all_pages
from indiaopendata.raw import keep_json
from indiaopendata.status import write_status

DATA = "/api/nas/getNASData"
FILTERS = "/api/nas/getNasFilterByIndicatorId"
INDICATORS = range(1, 23)  # national indicators; 23-34 are state-level
PLAN = [  # base year, series, frequency
    ("2022-23", "Current", "Annually"),
    ("2022-23", "Back", "Annually"),
    ("2011-12", "Current", "Annually"),
    ("2011-12", "Back", "Annually"),
]
QUARTERLY = [("2022-23", "Current", "Quarterly", i) for i in (1, 5)]  # GVA and GDP by quarter
CORE = {("2022-23", "Current", "Annually", 1), ("2022-23", "Current", "Annually", 5)}
MAX_PAGES = 200  # 100 records a page (MoSPI answers 400 to a larger limit)
RETRY_400 = 2  # MoSPI sometimes answers a valid call with 400 and serves it a moment later


def retry_400(get: Getter, pause_s: float = 2.0) -> Getter:
    def wrapped(endpoint: str, q: dict[str, Any]) -> Any:
        for attempt in range(RETRY_400 + 1):
            try:
                return get(endpoint, q)
            except RuntimeError as exc:
                if "HTTP 400" not in str(exc) or attempt == RETRY_400:
                    raise
                time.sleep(pause_s * (attempt + 1))
        raise AssertionError("unreachable")

    return wrapped


def requests() -> list[tuple[str, str, str, int]]:
    return [(b, s, f, i) for b, s, f in PLAN for i in INDICATORS] + QUARTERLY


def page_name(base: str, series: str, freq: str, indicator: int) -> str:
    return f"nas_{base}_{series.lower()}_{freq.lower()}_{indicator:02d}.json.gz"


def query(base: str, series: str, freq: str, indicator: int) -> dict[str, Any]:
    return {
        "base_year": base,
        "series": series,
        "frequency_code": freq,
        "indicator_code": indicator,
        "Format": "JSON",
        "limit": 100,
    }


def save(path: Path, records: list[dict], versions: Path, stamp: str) -> bool:
    """Write records; keep the earlier copy under versions/ when it differs. True if the file changed."""
    blob = gzip.compress(json.dumps(records, sort_keys=True).encode("utf-8"), mtime=0)
    if path.exists():
        if path.read_bytes() == blob:
            return False
        versions.mkdir(parents=True, exist_ok=True)
        (versions / f"{path.name.removesuffix('.json.gz')}_{stamp}.json.gz").write_bytes(path.read_bytes())
    path.write_bytes(blob)
    return True


def run(data: Path, get: Getter, now: datetime) -> dict:
    pages, versions, filters = data / "pages", data / "versions", data / "filters"
    pages.mkdir(parents=True, exist_ok=True)
    filters.mkdir(parents=True, exist_ok=True)
    index_path = data / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {}
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    read = changed = empty = failed = 0
    notes: list[str] = []
    core_ok = set()
    for base, series, freq, ind in requests():
        if freq == "Annually":
            try:
                f = get(FILTERS, {"base_year": base, "series": series, "frequency_code": 1, "indicator_code": ind})
                (filters / f"{base}_{series.lower()}_{ind:02d}.json").write_text(
                    json.dumps(f, indent=1, sort_keys=True) + "\n", encoding="utf-8"
                )
                keep_json(data / "filter-versions", f"{base}_{series.lower()}_{ind:02d}", f)
            except Exception as exc:  # filters are a guide only
                notes.append(f"filters {base} {series} {ind}: {exc}")
        q = query(base, series, freq, ind)
        try:
            records = read_all_pages(get, DATA, q, MAX_PAGES)
        except Exception as exc:  # a series MoSPI does not serve answers 400; keep going
            failed += 1
            notes.append(f"{base} {series} {freq} {ind}: {exc}")
            continue
        if not records:
            empty += 1
            continue
        name = page_name(base, series, freq, ind)
        changed += save(pages / name, records, versions, stamp)
        index[name] = {"query": q, "records": len(records), "read_at": now.isoformat(timespec="seconds")}
        read += 1
        if (base, series, freq, ind) in CORE:
            core_ok.add((base, series, freq, ind))
    index_path.write_text(json.dumps(index, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return write_status(
        data,
        core_ok == CORE,
        source="MoSPI eSankhyiki API (api.mospi.gov.in), National Accounts Statistics",
        files=len(index),
        read=read,
        changed=changed,
        empty=empty,
        failed=failed,
        note="; ".join(notes[:20]),
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("mirror/mospi-nas"))
    args = parser.parse_args(argv)
    status = run(args.data, retry_400(http_get()), datetime.now(UTC))
    print(json.dumps(status, indent=1))
    if not status["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
