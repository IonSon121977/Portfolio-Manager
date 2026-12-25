"""1W / 1M change in EUR, and "What changed this week" (Saturday e-mail + weekly_report.json)."""
import json
from datetime import date, timedelta

import pytest

import price_digest
import saturday_summary
from pmlib import performance
from pmlib.performance import months_back, close_on_or_before, compute_changes, get_period_changes
from pmlib.weekly_changes import build_state, pick_previous, compare, what_changed_html
from pmlib.html_saturday import saturday_summary_html

TODAY = date(2026, 12, 4)                       # a Friday


# ── 1W / 1M: dates ──────────────────────────────────────────────────────────
def test_months_back_clamps_to_month_end():
    assert months_back(date(2027, 3, 31)) == date(2027, 2, 28)
    assert months_back(date(2028, 3, 31)) == date(2028, 2, 29)          # leap year
    assert months_back(date(2027, 1, 15)) == date(2026, 12, 15)         # year boundary


def test_close_uses_last_trading_day_on_or_before():
    closes = {date(2026, 11, 26): 10.0, date(2026, 11, 27): 11.0}     # Thu, Fri
    assert close_on_or_before(closes, date(2026, 11, 29)) == 11.0       # Sunday -> Friday
    assert close_on_or_before(closes, date(2026, 11, 26)) == 10.0
    assert close_on_or_before(closes, date(2026, 11, 25)) is None       # nothing before
    assert close_on_or_before(closes, date(2026, 12, 20)) is None       # last close too old (dead quote)


# ── 1W / 1M: values in EUR ──────────────────────────────────────────────────
def test_eur_stock():
    closes = {date(2026, 11, 27): 100.0, date(2026, 11, 4): 80.0}
    ch = compute_changes(110.0, closes, "EUR", {}, TODAY)
    assert ch == {"chg_1w_pct": 10.0, "chg_1m_pct": 37.5}


def test_usd_stock_includes_the_currency_effect():
    closes = {date(2026, 11, 27): 100.0, date(2026, 11, 4): 100.0}      # flat in USD
    fx = {"USD": {date(2026, 11, 27): 0.90, date(2026, 11, 4): 0.90}}
    now_eur = 100.0 * 0.88                                              # dollar fell vs euro
    ch = compute_changes(now_eur, closes, "USD", fx, TODAY)
    assert ch["chg_1w_pct"] == pytest.approx(-2.22, abs=0.01)
    assert ch["chg_1m_pct"] == pytest.approx(-2.22, abs=0.01)


def test_london_pence_use_gbp_rate_divided_by_100():
    closes = {date(2026, 11, 27): 600.0}                                # 600p
    fx = {"GBP": {date(2026, 11, 27): 1.15}}                            # -> EUR 6.90
    assert compute_changes(6.90, closes, "GBX", fx, TODAY)["chg_1w_pct"] == 0.0


def test_missing_data_gives_none_not_a_wrong_number():
    assert compute_changes(100.0, {}, "EUR", {}, TODAY) == {"chg_1w_pct": None, "chg_1m_pct": None}
    closes = {date(2026, 11, 27): 100.0}
    assert compute_changes(100.0, closes, "USD", {}, TODAY)["chg_1w_pct"] is None   # no FX history
    assert compute_changes(None, closes, "EUR", {}, TODAY)["chg_1w_pct"] is None


def test_get_period_changes_skips_errors_stale_and_survives_yahoo_failures(monkeypatch):
    def boom(symbol):
        raise RuntimeError("yahoo down")
    monkeypatch.setattr(performance, "_daily_closes", boom)
    assert get_period_changes({"ticker": "MSFT", "price_eur": 1.0}) == {
        "chg_day_pct": None, "fx_day_pct": None,
        **{p + k + "_pct": None for k in ("1w", "1m") for p in ("chg_", "local_", "fx_")}}
    assert get_period_changes({"ticker": "X", "error": "no price"})["chg_1w_pct"] is None
    assert get_period_changes({"ticker": "X", "price_eur": 1.0, "stale": True})["chg_1m_pct"] is None


def test_snapshot_rows_get_the_new_fields(monkeypatch):
    cfg = {"portfolio": {"stocks": [{"ticker": "MSFT", "name": "Microsoft", "shares": 0}],
                         "etfs": [{"ticker": "SPYY.DE", "name": "ACWI", "shares": 0}]}}
    monkeypatch.setattr(price_digest, "get_stock_data",
                        lambda h, _="": {"ticker": h["ticker"], "name": h["name"], "price_eur": 10.0,
                                         "change_pct": 0.5})
    monkeypatch.setattr(price_digest, "get_etf_holdings_with_meta",
                        lambda t: ([], {"source": "ishares", "as_of": "2026-12-03", "full_list": True}))
    monkeypatch.setattr(price_digest, "get_period_changes",
                        lambda d: {"chg_1w_pct": 1.5, "chg_1m_pct": -4.0})
    snap = price_digest.build_snapshot(cfg)
    for row in snap["stocks"] + snap["etfs"]:
        assert row["chg_1w_pct"] == 1.5 and row["chg_1m_pct"] == -4.0


# ── Saturday e-mail table ───────────────────────────────────────────────────
def test_saturday_table_shows_1w_and_1m_instead_of_week_chg():
    snap = {"total_eur": 100, "stocks": [
        {"ticker": "MSFT", "name": "Microsoft", "price_eur": 10.0, "chg_1w_pct": 2.5, "chg_1m_pct": -7.25},
        {"ticker": "NVDA", "name": "Nvidia", "price_eur": 5.0, "chg_1w_pct": None, "chg_1m_pct": None}],
        "etfs": []}
    html = saturday_summary_html(snap, {"holdings": []}, [])
    assert ">1W<" in html and ">1M<" in html and "Week Chg" not in html
    assert "+2.50%" in html and "-7.25%" in html and "&ndash;" in html
    assert "white-space:nowrap" in html                                  # sign never wraps


# ── What changed this week ──────────────────────────────────────────────────
def intel(grades):
    return {"holdings": [{"ticker": t, "consensus": {"latest": {"grade": g}}} for t, g in grades.items()]}


def fund(targets):
    return {"holdings": [{"ticker": t, "analyst_target_mean": v} for t, v in targets.items()]}


SNAP = {"stocks": [{"ticker": t, "chg_1w_pct": v} for t, v in
                   [("A", 1.0), ("B", -9.0), ("C", 3.0), ("D", None), ("E", 0.5), ("F", -2.0), ("G", 7.0)]],
        "etfs": [{"ticker": "ETF1", "chg_1w_pct": -4.0}]}


def test_first_saturday_is_a_baseline_but_movers_and_problems_already_show():
    cur = build_state(intel({"NVDA": "Buy"}), fund({}), [], [], TODAY)
    ch = compare({}, cur, [], [], SNAP, {"scopes": {"x": [{"message": "feed stale"}]}}, {})
    assert ch["baseline"] is True and ch["since"] is None
    assert ch["grade_changes"] == ch["target_changes"] == ch["new_dates"] == []
    assert [m["ticker"] for m in ch["movers"]] == ["B", "G", "ETF1", "C", "F"]   # top 5 by |1W|
    assert ch["health"] == ["feed stale"]
    assert "Comparison starts next Saturday" in what_changed_html(ch)


def test_grade_target_and_new_date_changes():
    earn_old = [{"ticker": "AVGO", "date": "2026-12-11"}]
    prev = build_state(intel({"NVDA": "Buy", "ENR.DE": "Hold", "MSFT": "Buy"}),
                       fund({"ORCL": 200.0, "ASML": 1000.0, "MSFT": 400.0}), earn_old, [], TODAY - timedelta(days=7))
    earn = earn_old + [{"ticker": "MU", "date": "2026-12-18"}]
    divs = [{"ticker": "TTE.PA", "ex_date": "2026-12-31", "amount": 0.9, "currency": "EUR"}]
    cur = build_state(intel({"NVDA": "Hold", "ENR.DE": "Buy", "MSFT": "Buy", "NEW": "Buy"}),
                      fund({"ORCL": 189.0, "ASML": 1050.0, "MSFT": 419.6}), earn, divs, TODAY)
    ch = compare(prev, cur, earn, divs, SNAP, {}, {"NVDA": "Nvidia"})
    assert ch["since"] == "2026-11-27" and ch["baseline"] is False
    assert [(c["ticker"], c["from"], c["to"]) for c in ch["grade_changes"]] == \
        [("ENR.DE", "Hold", "Buy"), ("NVDA", "Buy", "Hold")]                  # NEW has no previous grade
    assert [(c["ticker"], c["pct"]) for c in ch["target_changes"]] == [("ASML", 5.0), ("ORCL", -5.5)]  # MSFT +4.9% not
    assert [(d["ticker"], d["type"], d["detail"]) for d in ch["new_dates"]] == \
        [("MU", "Earnings", ""), ("TTE.PA", "Ex-dividend", "EUR 0.90")]       # AVGO was known
    html = what_changed_html(ch)
    for txt in ("NVDA", "ASML", "MU", "TTE.PA", "since 2026-11-27"):
        assert txt in html


def test_rerun_on_the_same_saturday_compares_with_last_week_again():
    last_week = {"date": "2026-11-28"}
    today_state = {"date": "2026-12-05"}
    assert pick_previous({"current": last_week}, date(2026, 12, 5)) == last_week
    assert pick_previous({"current": today_state, "previous": last_week}, date(2026, 12, 5)) == last_week
    assert pick_previous({}, date(2026, 12, 5)) == {}


# ── saturday_summary.py end to end ──────────────────────────────────────────
@pytest.fixture
def saturday(tmp_path, monkeypatch):
    d = tmp_path
    state = {"mail": [], "grades": {"NVDA": "Buy"}}
    cfg = {"portfolio": {"stocks": [{"ticker": "NVDA", "name": "Nvidia", "shares": 0}], "etfs": []},
           "alerts": {"email_enabled": False}}
    (d / "snapshot.json").write_text(json.dumps(
        {"total_eur": 0, "etfs": [], "stocks": [{"ticker": "NVDA", "name": "Nvidia", "price_eur": 100.0,
                                                 "chg_1w_pct": -7.4, "chg_1m_pct": -22.5}]}))
    (d / "fundamentals.json").write_text(json.dumps(fund({"NVDA": 200.0})))
    monkeypatch.setattr(saturday_summary, "load_config", lambda: cfg)
    for name, f in (("SNAPSHOT_F", "snapshot.json"), ("INTEL_F", "intelligence.json"),
                    ("WEEKLY_STATE_F", "weekly_state.json"),
                    ("FUND_F", "fundamentals.json"), ("HEALTH_F", "health.json")):
        monkeypatch.setattr(saturday_summary, name, d / f)
    monkeypatch.setattr(saturday_summary, "DATA_DIR", d)
    monkeypatch.setattr(saturday_summary, "fetch_calendars",
                        lambda c: ({"earnings": [], "dividends": [], "splits": [],
                                    "next_mon": "2026-12-07", "next_fri": "2026-12-11"}, [], []))
    monkeypatch.setattr(saturday_summary, "send_email", lambda s, h, c: state["mail"].append(h) or True)
    monkeypatch.setattr(saturday_summary, "append_alert", lambda *a: None)

    def run():
        (d / "intelligence.json").write_text(json.dumps(intel(state["grades"])))
        saturday_summary.main()
        return json.loads((d / "weekly_report.json").read_text())["what_changed"]
    return d, state, run


def test_saturday_run_saves_state_and_reports_changes_next_week(saturday):
    d, state, run = saturday
    first = run()
    assert first["baseline"] is True
    assert "What changed this week" in state["mail"][0]
    assert state["mail"][0].index("What changed this week") < state["mail"][0].index(">Stocks<")

    stored = json.loads((d / "weekly_state.json").read_text())       # pretend a week passed
    stored["current"]["date"] = (date.today() - timedelta(days=7)).isoformat()
    (d / "weekly_state.json").write_text(json.dumps(stored))
    state["grades"] = {"NVDA": "Hold"}
    second = run()
    assert second["baseline"] is False
    assert [(c["ticker"], c["to"]) for c in second["grade_changes"]] == [("NVDA", "Hold")]
    assert second["movers"][0]["chg_1w_pct"] == -7.4

    third = run()                                                    # rerun the same day
    assert [(c["ticker"], c["to"]) for c in third["grade_changes"]] == [("NVDA", "Hold")]
