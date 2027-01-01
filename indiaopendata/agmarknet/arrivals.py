"""Agmarknet's monthly mandi arrivals (tonnes) for onion, potato and tomato, into `agmarknet-arrivals/`.

python -m indiaopendata.agmarknet.arrivals --data mirror/agmarknet-arrivals

Agmarknet 2.0's market-wise arrivals report (api.agmarknet.gov.in, official, no key) gives, for one
commodity, district and month, each market's arrivals that month, the month before and a year earlier.
It only answers one district at a time, so the pull keeps a fixed panel: the districts that held most of
each commodity's arrivals in the newest month and a year before it (up to MAX_DISTRICTS, until COVER of
the total). The report refuses bursts, so requests go one a second.
PricePulseIndia reads the year-on-year change of the panel's arrivals as a supply signal for food prices.

The first runs read every month from FIRST_MONTH (newest first, within a time budget, so the backfill
spreads over a few runs); later runs read the last RECHECK_MONTHS finished months again.

Files:
- `districts.json`: the panel per commodity (Agmarknet ids, district names, sample tonnes).
- `district_months.csv`: commodity, month, state, district, `now_t` and `ago_t` (tonnes this month and a
  year earlier, over markets that reported both), `all_t` (all tonnes this month), `markets`.
- `monthly.csv`: month, commodity, `yoy_pct` (panel tonnes on a year earlier, matched markets),
  `districts` (districts in the sum), `tonnes` (all panel tonnes).
- `raw/<report>/<query>/<time>-<sha>.json.gz`: every answer Agmarknet gave (market-wise rows behind the
  district sums, the panel's sample reports and district lists), one file per distinct answer.
- `status.json`: when the run finished, whether it worked, months held and what is still to read.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path

from indiaopendata.agmarknet.pull import BASE_URL, MONTHS, USER_AGENT, Getter, shift
from indiaopendata.raw import keeping
from indiaopendata.status import write_status

COMMODITIES = {"Onion": r"^onion$", "Potato": r"^potato$", "Tomato": r"^tomato$"}
FIRST_MONTH = "2018-01"
RECHECK_MONTHS = 2
MAX_DISTRICTS = 15
COVER = 0.8
BUDGET_S = 45 * 60
ALL_STATES = 100000
REPORT = "price-trend/wholesale-arrivals-monthly"
DM_FIELDS = ["commodity", "month", "state", "district", "now_t", "ago_t", "all_t", "markets"]
M_FIELDS = ["month", "commodity", "yoy_pct", "districts", "tonnes"]

PAUSE_S = 1.0  # the report refuses bursts (HTTP 429), so one request a second
WAIT_429_S = 60.0

Clock = Callable[[], float]


def http_get(timeout_s: float = 60.0, tries: int = 5, sleep: Callable[[float], None] = time.sleep) -> Getter:
    """GET with a pause after each request; a refusal for too many requests waits a minute."""

    def get(path: str, params: dict) -> dict:
        url = f"{BASE_URL}/{path}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        last = ""
        for attempt in range(tries):
            try:
                with urllib.request.urlopen(request, timeout=timeout_s) as response:  # noqa: S310 - fixed host
                    body = json.loads(response.read().decode("utf-8"))
                sleep(PAUSE_S)
                return body
            except urllib.error.HTTPError as exc:
                last = f"HTTP {exc.code}"
                if exc.code == 429:
                    sleep(WAIT_429_S)
                    continue
                if 400 <= exc.code < 500:
                    break
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                last = type(exc).__name__
            sleep(5.0 * (attempt + 1))
        raise RuntimeError(f"Agmarknet {path} failed ({last})")

    return get


def last_finished(today: date) -> str:
    """The newest month the report serves: the month before, once it ended two days ago."""
    month = shift(f"{today.year:04d}-{today.month:02d}", -1)
    return month if today.day > 2 else shift(month, -1)


def key(month: str) -> str:
    return f"arrivals_{MONTHS[int(month[5:7]) - 1]}_{month[:4]}"


def tonnes(value) -> float | None:
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if x > 0 else None


def district_sums(rows: list[dict], month: str) -> dict[str, float]:
    """Tonnes this month (all markets) and, over markets with both, this month and a year earlier."""
    now_k, ago_k = key(month), key(shift(month, -12))
    out = {"now_t": 0.0, "ago_t": 0.0, "all_t": 0.0, "markets": 0}
    for r in rows:
        if str(r.get("market", "")).strip().lower() == "total":
            continue
        a, b = tonnes(r.get(now_k)), tonnes(r.get(ago_k))
        if a is not None:
            out["all_t"] += a
            out["markets"] += 1
        if a is not None and b is not None:
            out["now_t"] += a
            out["ago_t"] += b
    return out


def commodity_ids(listed: dict) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in listed.get("data", {}).get("cmdt_data", []):
        name = re.sub(r"\s+", " ", str(c.get("cmdt_name", ""))).strip().lower()
        for ours, rx in COMMODITIES.items():
            if ours not in out and re.search(rx, name):
                out[ours] = int(c["cmdt_id"])
    return out


def state_ids(listed: dict) -> list[int]:
    ids = [int(s["state_id"]) for s in listed.get("data", {}).get("state_data", []) if s.get("state_id")]
    return [s for s in ids if s != ALL_STATES]


def report(get: Getter, cid: int, state: int, district: int, month: str) -> list[dict]:
    params = {
        "report_mode": "Marketwise",
        "commodity": cid,
        "year": int(month[:4]),
        "month": int(month[5:7]),
        "state": state,
        "district": district,
        "export": "false",
    }
    return get(REPORT, params).get("rows") or []


def choose_panel(get: Getter, cid: int, states: list[int], sample: list[str]) -> list[dict]:
    """Districts that held most of the commodity's arrivals in the sample months."""
    seen, failed = [], 0
    for state in states:
        try:
            listed = get("price-trend/district-filter", {"commodity": cid, "state": state}).get("data") or []
        except RuntimeError:  # Agmarknet answers 500 for a state with no market for the commodity
            continue
        for d in listed:
            if not isinstance(d, dict) or not d.get("district_id"):
                continue
            total = 0.0
            for month in sample:
                try:
                    rows = report(get, cid, state, int(d["district_id"]), month)
                except RuntimeError:
                    failed += 1
                    continue
                for r in rows:
                    if str(r.get("market", "")).strip().lower() == "total":
                        continue
                    total += sum(tonnes(r.get(k)) or 0.0 for k in (key(month), key(shift(month, -12))))
            if total > 0:
                seen.append(
                    {
                        "state": state,
                        "district": int(d["district_id"]),
                        "name": d.get("district_name", ""),
                        "tonnes": round(total, 1),
                    }
                )
    if failed > max(10, len(seen)):
        raise RuntimeError(f"{failed} sample reports could not be read")
    seen.sort(key=lambda x: -x["tonnes"])
    grand = sum(x["tonnes"] for x in seen)
    panel, held = [], 0.0
    for x in seen:
        if len(panel) >= MAX_DISTRICTS or (grand and held >= COVER * grand):
            break
        panel.append(x)
        held += x["tonnes"]
    return panel


def read_rows(path: Path) -> dict[tuple, dict[str, str]]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8", newline="") as fh:
        return {(r["commodity"], r["month"], r["state"], r["district"]): r for r in csv.DictReader(fh)}


def write_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def monthly(rows: dict[tuple, dict[str, str]], panel: dict) -> list[dict]:
    """Panel year-on-year change per month and commodity, only where every panel district was read."""
    out = []
    groups: dict[tuple[str, str], list[dict[str, str]]] = {}
    for (c, m, _, _), r in rows.items():
        groups.setdefault((m, c), []).append(r)
    for (m, c), rs in sorted(groups.items()):
        if len(rs) < len(panel.get(c, {}).get("districts", [])):
            continue
        now, ago = sum(float(r["now_t"]) for r in rs), sum(float(r["ago_t"]) for r in rs)
        if now <= 0 or ago <= 0:
            continue
        out.append(
            {
                "month": m,
                "commodity": c,
                "yoy_pct": f"{100.0 * (now / ago - 1.0):.2f}",
                "districts": sum(float(r["markets"]) > 0 for r in rs),
                "tonnes": f"{sum(float(r['all_t']) for r in rs):.1f}",
            }
        )
    return out


def to_read(rows: dict[tuple, dict], commodity: str, districts: list[dict], newest: str) -> list[tuple[str, dict]]:
    """(month, district) still to read, newest first; the last RECHECK_MONTHS are always read again."""
    recheck = {shift(newest, -k) for k in range(RECHECK_MONTHS)}
    out, m = [], newest
    while m >= FIRST_MONTH:
        for d in districts:
            if m in recheck or (commodity, m, str(d["state"]), str(d["district"])) not in rows:
                out.append((m, d))
        m = shift(m, -1)
    return out


def run(data: Path, get: Getter, today: date, clock: Clock = time.monotonic, budget_s: float = BUDGET_S) -> dict:
    deadline = clock() + budget_s
    get = keeping(get, data / "raw")  # every report as served, so the market-wise tonnes are kept too
    path, panel_path = data / "district_months.csv", data / "districts.json"
    rows = read_rows(path)
    panel = json.loads(panel_path.read_text(encoding="utf-8")) if panel_path.exists() else {}
    newest = last_finished(today)
    ok, notes, added, failed, left = True, [], 0, 0, 0
    try:
        listed = get("daily-price-arrival/filters", {})
        ids, states = commodity_ids(listed), state_ids(listed)
        if not ids or not states:
            raise RuntimeError("commodities or states missing from the filter list")
    except Exception as exc:  # network, refusal or format: record it and keep what is held
        ids, states, ok = {}, [], False
        notes.append(f"filters: {exc}")
    for name, cid in sorted(ids.items()):
        if name not in panel:
            if clock() > deadline:
                left += 1
                continue
            try:
                chosen = choose_panel(get, cid, states, [newest])
            except Exception as exc:
                ok = False
                notes.append(f"{name} panel: {exc}")
                continue
            if not chosen:
                notes.append(f"{name}: no district reported arrivals")
                continue
            panel[name] = {"id": cid, "chosen_from": [newest], "districts": chosen}
            print(f"{name}: panel of {len(chosen)} districts", flush=True)
            data.mkdir(parents=True, exist_ok=True)
            panel_path.write_text(json.dumps(panel, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    # Every commodity month by month, newest first, so a run cut by the budget leaves all three
    # read back to the same month.
    tasks = sorted(
        (
            (month, name, d)
            for name in sorted(ids)
            if name in panel
            for month, d in to_read(rows, name, panel[name]["districts"], newest)
        ),
        key=lambda x: x[0],
        reverse=True,
    )
    for month, name, d in tasks:
        if clock() > deadline:
            left += 1
            continue
        try:
            sums = district_sums(report(get, ids[name], d["state"], d["district"], month), month)
        except Exception:  # one report failing should not stop the rest
            failed += 1
            continue
        k = (name, month, str(d["state"]), str(d["district"]))
        added += k not in rows
        if added and added % 500 == 0:
            print(f"read {added} reports, now at {month}", flush=True)
        rows[k] = {
            "commodity": name,
            "month": month,
            "state": str(d["state"]),
            "district": str(d["district"]),
            "now_t": f"{sums['now_t']:.1f}",
            "ago_t": f"{sums['ago_t']:.1f}",
            "all_t": f"{sums['all_t']:.1f}",
            "markets": str(sums["markets"]),
        }
    if failed:
        notes.append(f"{failed} reports could not be read")
        ok = ok and failed < 50
    if left:
        notes.append(f"{left} reports left for the next run (time budget)")
    if rows:
        write_csv(path, DM_FIELDS, [rows[k] for k in sorted(rows)])
        write_csv(data / "monthly.csv", M_FIELDS, monthly(rows, panel))
    months = sorted({k[1] for k in rows})
    return write_status(
        data,
        ok,
        source="Agmarknet 2.0 market-wise monthly arrivals report (api.agmarknet.gov.in)",
        first_month=months[0] if months else None,
        latest_month=months[-1] if months else None,
        commodities=sorted(panel),
        rows=len(rows),
        rows_added=added,
        reports_left=left,
        note="; ".join(notes),
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("mirror/agmarknet-arrivals"))
    parser.add_argument("--budget-minutes", type=float, default=BUDGET_S / 60)
    args = parser.parse_args(argv)
    status = run(args.data, http_get(), datetime.now(UTC).date(), budget_s=60 * args.budget_minutes)
    print(json.dumps(status, indent=1), flush=True)
    if not status["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
