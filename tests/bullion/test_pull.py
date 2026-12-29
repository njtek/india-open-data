import json

from indiaopendata.bullion.pull import HISTORY_URL, NAV_ALL_URL, metal_of, monthly, parse_nav_all, read_daily, run

NAV_ALL = """Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Plan;Option;Net Asset Value;Date

Open Ended Schemes(Other Scheme - Gold ETF)

Nippon India Mutual Fund

140088;INF204KB17I5;-;Nippon India ETF Gold BeES;-;-;112.5;28-Dec-2026
149758;INF204KC1402;-;Nippon India Silver ETF;-;-;150.0;28-Dec-2026
118550;INF204K01EY0;-;Nippon India Gold Savings Fund - Direct Plan - Growth;Direct;Growth;40.1;28-Dec-2026
120684;INF109K01Z00;-;ICICI Prudential Gold ETF FOF - Growth;-;Growth;30.0;28-Dec-2026
151111;INF000000001;-;Some Gold Miners ETF;-;-;20.0;28-Dec-2026
"""


def test_metal_of_keeps_physical_etfs_only():
    assert metal_of("Nippon India ETF Gold BeES") == "gold"
    assert metal_of("SBI Silver ETF") == "silver"
    assert metal_of("HDFC Gold ETF Fund of Fund - Direct Plan") is None
    assert metal_of("Kotak Gold Fund") is None  # not an ETF
    assert metal_of("Gold and Silver ETF") is None  # both metals


def test_parse_nav_all_by_header_names():
    rows = parse_nav_all(NAV_ALL)
    assert [(r["scheme_code"], r["metal"], r["date"], r["nav"]) for r in rows] == [
        ("140088", "gold", "2026-12-28", "112.5"),
        ("149758", "silver", "2026-12-28", "150.0"),
    ]


def test_monthly_median_change_of_mean_nav():
    rows = {}
    for code, navs in {"1": (100, 102, 95), "2": (50, 51, 49)}.items():
        for day, nav in zip(("2026-11-10", "2026-11-20", "2026-12-05"), navs, strict=True):
            rows[(code, day)] = {"date": day, "metal": "gold", "scheme_code": code, "scheme_name": "x", "nav": str(nav)}
    table = {r["month"]: r for r in monthly(rows)}
    assert table["2026-11"]["change_pct"] == ""
    # ETF 1: log(95/101) = -6.12%, ETF 2: log(49/50.5) = -3.02%; median of two = mean
    assert abs(float(table["2026-12"]["change_pct"]) - (-4.57)) < 0.01
    assert (table["2026-12"]["etfs"], table["2026-12"]["days"]) == ("2", "1")


def test_first_run_backfills_history_then_adds_days(tmp_path):
    asked = []

    def get(url):
        asked.append(url)
        if url == NAV_ALL_URL:
            return NAV_ALL.encode()
        return json.dumps(
            {"data": [{"date": "27-11-2026", "nav": "120.0"}, {"date": "26-11-2026", "nav": "119"}]}
        ).encode()

    status = run(tmp_path, get)
    assert asked == [NAV_ALL_URL, HISTORY_URL.format(code="140088"), HISTORY_URL.format(code="149758")]
    assert (status["ok"], status["etfs"], status["rows"], status["latest_date"]) == (True, 2, 6, "2026-12-28")
    asked.clear()
    run(tmp_path, get)
    assert asked == [NAV_ALL_URL]  # history only once per ETF while there is no gap
    held = read_daily(tmp_path / "etf_daily.csv")
    assert held[("140088", "2026-11-27")]["nav"] == "120.0"
    assert "2026-12,gold,1,1," in (tmp_path / "monthly.csv").read_text()


def test_failure_keeps_the_files(tmp_path):
    run(tmp_path, lambda url: NAV_ALL.encode() if url == NAV_ALL_URL else b'{"data": []}')
    before = (tmp_path / "etf_daily.csv").read_bytes()

    def broken(url):
        raise RuntimeError("down")

    status = run(tmp_path, broken)
    assert (status["ok"], status["latest_date"]) == (False, "2026-12-28")
    assert "NAVAll: down" in status["note"]
    assert (tmp_path / "etf_daily.csv").read_bytes() == before


def test_a_gap_reads_history_again(tmp_path):
    asked = []
    hist = json.dumps({"data": [{"date": "01-12-2026", "nav": "110"}]}).encode()
    old = NAV_ALL.replace("28-Dec-2026", "01-Dec-2026")

    def first(url):
        return old.encode() if url == NAV_ALL_URL else hist

    run(tmp_path, first)

    def later(url):
        asked.append(url)
        return NAV_ALL.encode() if url == NAV_ALL_URL else hist

    run(tmp_path, later)
    assert HISTORY_URL.format(code="140088") in asked
