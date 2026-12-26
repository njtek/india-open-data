import json
from datetime import date

from indiaopendata.inr.pull import forward_rows, parse_imf_csv, parse_nsdl_year, read_csv, run

IMF = """STRUCTURE,STRUCTURE_ID,ACTION,COUNTRY,INDICATOR,SECTOR,FREQUENCY,TIME_PERIOD,OBS_VALUE
dataflow,IMF.STA:IRFCL(12.0.0),R,IND,IRFCLDT2_IRFCL1T_SHP_USD,S1XS1311,M,2026-M10,-49514000000
dataflow,IMF.STA:IRFCL(12.0.0),R,IND,IRFCLDT2_IRFCL1T_IN_LP_USD,S1XS1311,M,2026-M10,16766000000
dataflow,IMF.STA:IRFCL(12.0.0),R,IND,IRFCLDT4_IRFCLU96_RMGT1Y_A_USD,S1XS1311,M,2026-M10,-198633000000
dataflow,IMF.STA:IRFCL(12.0.0),R,IND,IRFCLDT2_IRFCL1T_SHP_USD,S1XS1311,M,2008-M08,-100000000
dataflow,IMF.STA:IRFCL(12.0.0),R,IND,IRFCLDT1_IRFCL121_USD,S1XS1311,M,2016-M06,0
"""

OLD = (
    "<table><tr><td>Calendar Year</td><td>INR Crores</td></tr><tr><td>Equity</td><td>Debt</td><td>Total</td></tr>"
    "<tr><td>January</td><td>22059</td><td>2948</td><td>25007</td></tr>"
    "<tr><td>June</td><td>-11027</td><td>-33135</td><td>-44162</td></tr></table>"
)
NEW = (
    "<table><tr><td>Equity</td><td>Debt</td><td>Hybrid</td><td>Mutual Funds</td><td>Total</td></tr>"
    "<tr><td>Equity</td><td>Debt-General Limit</td><td>Debt-VRR</td><td>Debt-FAR</td><td>Hybrid</td>"
    "<td>Equity</td><td>Debt</td><td>Hybrid</td><td>Solution Oriented</td><td>Other</td><td>AIF</td></tr>"
    "<tr><td>January</td>"
    + "".join(f"<td>{v}</td>" for v in (-35962, -7308, 60, 13261, 232, 312, 42, 0, 0, 128, -4))
    + "<td>-29240</td><tr><td>December **</td>"
    + "".join("<td>1</td>" for _ in range(11))
    + "<td>11</td></table>"
    "<p>** up to 24 Dec 2026</p>"
)


def test_forward_book_from_imf():
    rows = forward_rows(parse_imf_csv(IMF))
    assert rows[0] == {
        "month": "2008-08",
        "short_1y": "-100.0",
        "long_1y": "",
        "net_1y": "-100.0",
        "over_1y": "",
        "net_total": "",
    }
    assert rows[1] == {
        "month": "2026-10",
        "short_1y": "-49514.0",
        "long_1y": "16766.0",
        "net_1y": "-32748.0",
        "over_1y": "-198633.0",
        "net_total": "-231381.0",
    }


def test_nsdl_old_and_new_layouts():
    old = parse_nsdl_year(OLD, 2013)
    assert old["2013-06"] == {"equity": "-11027", "debt": "-33135", "total": "-44162", "up_to": ""}
    new = parse_nsdl_year(NEW, 2026)
    assert new["2026-01"] == {"equity": "-35962", "debt": "6013", "total": "-29240", "up_to": ""}
    assert new["2026-12"]["up_to"] == "2026-12-24"


def test_run_writes_both_files_and_keeps_old_on_failure(tmp_path):
    def get(url, headers, body):
        if "imf.org" in url:
            return IMF
        return NEW.replace("<table>", '<input type="hidden" name="__VIEWSTATE" id="v" value="x"><table>')

    status = run(tmp_path, get, date(2026, 12, 26), pause_s=0)
    assert status["ok"], status
    assert status["latest_month"] == {"forward_book": "2026-10", "fpi": "2026-12"}
    assert [r["month"] for r in read_csv(tmp_path / "fpi_monthly.csv")][-3:] == ["2025-12", "2026-01", "2026-12"]

    def broken(url, headers, body):
        raise RuntimeError("down")

    before = (tmp_path / "forward_book.csv").read_bytes()
    status = run(tmp_path, broken, date(2026, 12, 27), pause_s=0)
    assert not status["ok"] and "forward_book: down" in status["note"]
    assert (tmp_path / "forward_book.csv").read_bytes() == before
    assert json.loads((tmp_path / "status.json").read_text())["ok"] is False


def test_nsdl_wrong_year_is_refused():
    import pytest

    with pytest.raises(RuntimeError, match="showed 2026"):
        parse_nsdl_year("<p>Monthly FPI Net Investments (Calendar Year - 2026)</p>" + OLD, 2013)
