"""Revenue/Earnings trend: Yahoo dropped "Total Revenue" (Dec 2026, yfinance #3095). Revenue is then
gross profit + cost of revenue (exact); never "Operating Revenue"; missing for all stocks -> health."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pandas as pd
import pytest

import fundamentals
from pmlib.health import fundamentals_issues

NAN = float("nan")
COLS = [pd.Timestamp(d) for d in ("2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30")]


class T:
    def __init__(self, rows):
        self.quarterly_financials = pd.DataFrame(rows, index=COLS).T      # rows = Yahoo row names


def trend(rows):
    return fundamentals.fetch_revenue_earnings_trend(T(rows))


def test_total_revenue_is_used_when_yahoo_has_it():
    t = trend({"Total Revenue": [50e9, 40e9, 30e9, 20e9, 10e9], "Gross Profit": [1, 1, 1, 1, 1],
               "Cost Of Revenue": [1, 1, 1, 1, 1], "Net Income": [5e9, 4e9, 3e9, 2e9, 1e9]})
    assert [q["period"] for q in t] == ["2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
    assert [q["revenue"] for q in t] == [20e9, 30e9, 40e9, 50e9]
    assert {q["revenue_source"] for q in t} == {"total_revenue"}
    assert t[-1]["net_income"] == 5e9


def test_without_total_revenue_gross_profit_plus_cost_of_revenue():
    # what Yahoo sends since Dec 2026 (AAPL in the issue): no Total Revenue row at all
    t = trend({"Operating Revenue": [9e9] * 5, "Gross Profit": [47e9, 44e9, 40e9, 42e9, 41e9],
               "Cost Of Revenue": [55e9, 51e9, 48e9, 49e9, 50e9], "Net Income": [1e9] * 5})
    assert [q["revenue"] for q in t] == [91e9, 88e9, 95e9, 102e9]
    assert {q["revenue_source"] for q in t} == {"gross_profit+cost_of_revenue"}


def test_empty_total_revenue_cells_fall_back_per_quarter():
    t = trend({"Total Revenue": [NAN, 40e9, NAN, NAN, NAN], "Gross Profit": [20e9, 1, NAN, 5e9, 1],
               "Cost Of Revenue": [30e9, 1, 7e9, 5e9, 1], "Net Income": [1e9] * 5})
    assert [(q["revenue"], q["revenue_source"]) for q in t] == [
        (10e9, "gross_profit+cost_of_revenue"), (None, ""), (40e9, "total_revenue"),
        (50e9, "gross_profit+cost_of_revenue")]


def test_operating_revenue_alone_gives_no_revenue():
    # owner's choice: Operating Revenue is not total revenue for every industry (insurers)
    t = trend({"Operating Revenue": [9e9] * 5, "Net Income": [1e9] * 5})
    assert all(q["revenue"] is None and q["revenue_source"] == "" for q in t)
    assert all(q["net_income"] == 1e9 for q in t)


def test_impossible_sum_is_not_revenue():
    t = trend({"Gross Profit": [-5e9] * 5, "Cost Of Revenue": [2e9] * 5, "Net Income": [1e9] * 5})
    assert all(q["revenue"] is None for q in t)


# -- health ------------------------------------------------------------------------------
def fund(*revenues):
    rows = [{"ticker": f"S{i}", "revenue_earnings_trend": [{"revenue": r, "net_income": 1}]}
            for i, r in enumerate(revenues)]
    rows += [{"ticker": "ETF", "revenue_earnings_trend": []}, {"ticker": "BTC-USD", "skip": True},
             {"ticker": "BAD", "error": "x", "revenue_earnings_trend": [{"revenue": 5}]}]
    return {"holdings": rows}


def test_health_warns_only_when_no_stock_has_revenue():
    issues = fundamentals_issues(fund(None, None, None))
    assert [i["key"] for i in issues] == ["revenue-missing"]
    assert issues[0]["scope"] == "fundamentals" and "any of 3 stocks" in issues[0]["message"]
    assert fundamentals_issues(fund(None, 7e9, None)) == []          # one stock without: normal
    assert fundamentals_issues({"holdings": [{"ticker": "ETF", "revenue_earnings_trend": []}]}) == []


def test_fundamentals_run_reports_to_health(monkeypatch, tmp_path):
    seen = []
    cfg = {"portfolio": {"stocks": [{"ticker": "AAA", "name": "A"}], "etfs": []}, "alerts": {}}
    monkeypatch.setattr(fundamentals, "FUNDAMENTALS_F", tmp_path / "fundamentals.json")
    monkeypatch.setattr(fundamentals, "load_config", lambda: cfg)
    monkeypatch.setattr(fundamentals, "get_long_changes", lambda d: {})
    monkeypatch.setattr(fundamentals, "fetch_fundamentals", lambda h, kind="stock": {
        "ticker": "AAA", "revenue_earnings_trend": [{"revenue": None, "net_income": 1}]})
    monkeypatch.setattr(fundamentals, "update_health", lambda scope, issues, c: seen.append((scope, issues)))
    fundamentals.main()
    assert seen[0][0] == "fundamentals" and seen[0][1][0]["key"] == "revenue-missing"


# -- dashboard ---------------------------------------------------------------------------
HTML = (Path(__file__).resolve().parent.parent / "docs" / "index.html").read_text(encoding="utf-8")


def render(holdings):
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    fn = re.search(r"function renderRevTrend\(\) \{.*?\n\}\n", HTML, re.S).group(0)
    esc = re.search(r"^const esc = .*$", HTML, re.M).group(0)
    esc += "\n" + re.search(r"^const abcRows = .*$", HTML, re.M).group(0) + "\n"
    js = (esc + "const el = {innerHTML: ''}; const document = {getElementById: () => el};"
          f"const fundamentals = {{holdings: {json.dumps(holdings)}}};"
          + fn + "renderRevTrend(); console.log(el.innerHTML);")
    return subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout


def test_dashboard_note_instead_of_empty_bars():
    html = render([{"ticker": "MSFT", "name": "Microsoft", "revenue_earnings_trend": [
        {"period": "2026-06-30", "revenue": None, "net_income": 35.8e9},
        {"period": "2026-09-30", "revenue": None, "net_income": 36.6e9}]}])
    assert "Revenue not available from Yahoo" in html
    assert "rev-bar" not in html and "36.60B" in html                 # net income still shown


def test_dashboard_bars_and_source_in_tooltip():
    html = render([{"ticker": "AAPL", "name": "Apple", "revenue_earnings_trend": [
        {"period": "2026-06-30", "revenue": 94e9, "revenue_source": "gross_profit+cost_of_revenue",
         "net_income": 23e9},
        {"period": "2026-09-30", "revenue": None, "net_income": 27e9}]}])
    assert html.count("rev-bar") == 1 and "Revenue not available" not in html
    assert "Revenue: 94.00B (gross profit + cost of revenue)" in html
