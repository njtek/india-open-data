"""MoSPI eSankhyiki CPI and WPI pages, saved once and kept current, into the `mospi/` dataset.

python -m indiaopendata.mospi.pull --data mirror/mospi

PricePulseIndia's forecast refits on about ten years of CPI history every build. This keeps the exact
pages its build asks MoSPI for (api.mospi.gov.in, no key), so a forecast-only rebuild can run from here
without asking MoSPI again. Each request is saved under the key PricePulseIndia's MoSPI client uses for
its disk cache (endpoint and query, hashed), so its client reads these files as its cache unchanged.

The request plan copies PricePulseIndia's `ipa-pipeline build` (`cli.py` and `connectors/mospi.py`):
keep the two in step. Pages for years before last year are read once (the 2012=100 and 2011-12=100 series are final);
pages that include this year or last year are read again on every run.

Files:
- `pages/<endpoint>_<key>.json.gz`: every record of one request, all pages joined, as MoSPI served it.
- `vintages/<endpoint>_<key>/<read time>.json.gz`: an earlier answer to the same request, kept when MoSPI's answer
  changed (a revision, or a month added), so no version MoSPI served is lost.
- `index.json`: per file, the endpoint, the query, the record count and when it was read.
- `status.json`: when the run finished, whether every request was read, and counts.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from indiaopendata.status import write_status

BASE_URL = "https://api.mospi.gov.in"
USER_AGENT = "india-open-data/0.1 (open mirror of public data; +https://github.com/njtek/india-open-data)"
# The same constants as PricePulseIndia's build.
FORECAST_HISTORY_YEARS = 11
STATE_HISTORY_YEARS = (2023, 2024, 2025)
CPI_2024_PAGE_LIMIT = 100
RATE_LIMIT_RETRIES = 8

Request = tuple[str, dict[str, Any], int]  # endpoint, query, max pages
Getter = Callable[[str, dict[str, Any]], Any]


def slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def cpi_years(today: date, history_years: int) -> tuple[list[int], list[int]]:
    first = today.year - history_years
    old = [y for y in range(first, today.year + 1) if y <= 2025]
    new = list(range(2025, today.year + 1))
    return old, new


def full_query(params: dict[str, Any]) -> dict[str, Any]:
    query = dict(params)
    query.setdefault("Format", "JSON")
    query.setdefault("limit", 200)
    return query


def cache_name(endpoint: str, query: dict[str, Any]) -> str:
    """The file name PricePulseIndia's MospiClient gives this request in its disk cache."""
    key = json.dumps({"e": endpoint, "p": query}, sort_keys=True)
    return f"{slugify(endpoint)}_{hashlib.sha256(key.encode()).hexdigest()[:16]}.json"


def request_plan(today: date) -> list[Request]:
    groups, _ = cpi_years(today, FORECAST_HISTORY_YEARS)
    old, new = cpi_years(today, 3)
    plan: list[Request] = [
        ("/api/cpi/getCPIIndex", {"base_year": "2012", "year": y, "state_code": 99}, 10) for y in groups
    ]
    plan += [
        ("/api/cpi/getCPIIndex", {"base_year": "2012", "year": y, "group_code": 0}, 10)
        for y in sorted({*old[-2:], *STATE_HISTORY_YEARS})
    ]
    # Item indices over the same years as the groups: the mandi nowcast fits each item's retail
    # pass-through on them, so the backtest years before 2023 need their own item history.
    plan += [("/api/cpi/getItemIndex", {"base_year": "2012", "year": y}, 22) for y in groups]
    if new:
        years = ",".join(str(y) for y in new)
        common = {"base_year": "2024", "series": "Current", "year": years, "limit": CPI_2024_PAGE_LIMIT}
        plan.append(("/api/cpi/getCPIData", {**common, "state_code": 1}, 700))
        plan.append(("/api/cpi/getCPIData", {**common, "division_code": 0}, 120))
    plan += [
        ("/api/wpi/getWpiRecords", {"base_year": "2022-23", "year": y}, 80)
        for y in range(today.year - 2, today.year + 1)
    ]
    # WPI history for the WPI-to-CPI pass-through: the 2011-12 series over the same years as the CPI
    # groups, and the first year of the 2022-23 series (it starts in 2023), so the two can be linked.
    plan += [("/api/wpi/getWpiRecords", {"base_year": "2011-12", "year": y}, 80) for y in groups]
    plan += [("/api/wpi/getWpiRecords", {"base_year": "2022-23", "year": y}, 80) for y in range(2023, today.year - 2)]
    # Older WPI bases for the long food-price history behind the El Nino and monsoon sizing (1994 on):
    # 1993-94=100 to 2005, 2004-05=100 2005-2015, 2011-12=100 back to its 2012 start. All final.
    plan += [("/api/wpi/getWpiRecords", {"base_year": "1993-94", "year": y}, 40) for y in range(1994, 2006)]
    plan += [("/api/wpi/getWpiRecords", {"base_year": "2004-05", "year": y}, 60) for y in range(2005, 2016)]
    plan += [("/api/wpi/getWpiRecords", {"base_year": "2011-12", "year": y}, 80) for y in range(2012, groups[0])]
    return [(e, full_query(p), n) for e, p, n in plan]


def needs_refresh(query: dict[str, Any], today: date) -> bool:
    """Pages that include this year or last year can still change."""
    years = [int(y) for y in str(query.get("year", "")).split(",") if y.strip().isdigit()]
    return not years or max(years) >= today.year - 1


def http_get(timeout_s: float = 90.0, tries: int = 4, pause_s: float = 1.0) -> Getter:
    def get(endpoint: str, query: dict[str, Any]) -> Any:
        url = f"{BASE_URL}{endpoint}?{urllib.parse.urlencode(query)}"
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        last, throttled, attempt = "", 0, 0
        while attempt < tries:
            try:
                with urllib.request.urlopen(request, timeout=timeout_s) as response:  # noqa: S310 - fixed host
                    body = json.loads(response.read().decode("utf-8"))
                time.sleep(pause_s)  # MoSPI throttles bursts
                return body
            except urllib.error.HTTPError as exc:
                if exc.code == 429 and throttled < RATE_LIMIT_RETRIES:
                    throttled += 1
                    time.sleep(61)
                    continue
                last = f"HTTP {exc.code}"
                if exc.code < 500:
                    break
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                last = type(exc).__name__
            attempt += 1
            time.sleep(5 * attempt)
        raise RuntimeError(f"MoSPI {endpoint} failed ({last})")

    return get


def extract_rows(payload: Any) -> list[dict]:
    if isinstance(payload, list):
        return [r for r in payload if isinstance(r, dict)]
    if isinstance(payload, dict):
        for key in ("data", "records", "result", "items"):
            if isinstance(payload.get(key), list):
                return [r for r in payload[key] if isinstance(r, dict)]
    return []


def read_all_pages(get: Getter, endpoint: str, query: dict[str, Any], max_pages: int) -> list[dict]:
    """Every record of one request, pages joined, as PricePulseIndia's client joins them."""
    records: list[dict] = []
    for page in range(1, max_pages + 1):
        payload = get(endpoint, {**query, "page": page})
        rows = extract_rows(payload)
        if not rows:
            break
        records.extend(rows)
        meta = payload.get("meta_data") if isinstance(payload, dict) else None
        total = int(
            (meta.get("totalPages") if isinstance(meta, dict) else None)
            or (payload.get("totalPages") if isinstance(payload, dict) else None)
            or (payload.get("total_pages") if isinstance(payload, dict) else None)
            or 1
        )
        if page >= total:
            break
    return records


def keep_vintage(data: Path, name: str, path: Path, blob: bytes, read_at: str) -> bool:
    """Before a page is rewritten with a different answer, move the earlier answer to `vintages/`."""
    if not path.exists() or path.read_bytes() == blob:
        return False
    stamp = re.sub(r"[^0-9T]", "", read_at)[:15] or "unknown"
    folder = data / "vintages" / name.removesuffix(".json")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{stamp}.json.gz").write_bytes(path.read_bytes())
    return True


def run(data: Path, get: Getter, today: date) -> dict:
    pages = data / "pages"
    pages.mkdir(parents=True, exist_ok=True)
    index_path = data / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {}
    read = kept = failed = 0
    notes = []
    for endpoint, query, max_pages in request_plan(today):
        name = cache_name(endpoint, query)
        path = pages / f"{name}.gz"
        if path.exists() and not needs_refresh(query, today):
            kept += 1
            continue
        try:
            records = read_all_pages(get, endpoint, query, max_pages)
            if not records:
                raise RuntimeError("no records")
        except Exception as exc:  # keep the copy held; record the failure
            failed += 1
            notes.append(f"{endpoint} {query.get('year')}: {exc}")
            continue
        blob = gzip.compress(json.dumps(records).encode("utf-8"), mtime=0)
        keep_vintage(data, name, path, blob, index.get(name, {}).get("read_at", ""))
        path.write_bytes(blob)
        index[name] = {
            "endpoint": endpoint,
            "query": query,
            "records": len(records),
            "read_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        read += 1
    index_path.write_text(json.dumps(index, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return write_status(
        data,
        failed == 0,
        source="MoSPI eSankhyiki API (api.mospi.gov.in), CPI and WPI",
        files=len(index),
        read=read,
        kept=kept,
        failed=failed,
        note="; ".join(notes[:10]),
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("mirror/mospi"))
    args = parser.parse_args(argv)
    status = run(args.data, http_get(), datetime.now(UTC).date())
    print(json.dumps(status, indent=1))
    if not status["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
