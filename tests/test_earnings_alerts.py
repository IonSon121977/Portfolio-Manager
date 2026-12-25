"""Earnings alert: dates from fundamentals.json (no Yahoo call), estimates from the Saturday
list, Yahoo asked directly only as a fallback, one e-mail per report, real currency."""
import json
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest

import price_digest
from pmlib import earnings_alerts as ea

TODAY = date(2026, 12, 14)                                        # Monday
NOW = datetime(2026, 12, 14, 5, 3, tzinfo=timezone.utc)           # 06:03 Vienna
FRESH = "2026-12-11T17:04:00"                                     # Friday evening run (UTC)


def ts(y, m, d, hh, mm, tz):
    return datetime(y, m, d, hh, mm, tzinfo=ZoneInfo(tz)).timestamp()


# -- date from Yahoo's company info ---------------------------------------------------
def test_date_is_taken_in_the_exchange_time_zone():
    after_close_ny = {"earningsTimestampStart": ts(2026, 12, 17, 16, 5, "America/New_York"),
                      "exchangeTimezoneName": "America/New_York", "isEarningsDateEstimate": False}
    assert ea.next_earnings_from_info(after_close_ny, TODAY) == {"date": "2026-12-17", "estimated": False}
    # 07:30 in Seoul on the 18th is still the 17th in UTC
    seoul = {"earningsTimestamp": ts(2026, 12, 18, 7, 30, "Asia/Seoul"),
             "exchangeTimezoneName": "Asia/Seoul", "isEarningsDateEstimate": True}
    assert ea.next_earnings_from_info(seoul, TODAY) == {"date": "2026-12-18", "estimated": True}


def test_earliest_future_date_wins_and_a_past_report_is_ignored():
    info = {"earningsTimestamp": ts(2026, 10, 28, 22, 0, "UTC"),             # last report
            "earningsTimestampStart": ts(2027, 1, 27, 22, 0, "UTC"),
            "earningsCallTimestampStart": ts(2027, 1, 28, 22, 0, "UTC"),
            "exchangeTimezoneName": "Not/AZone"}                           # bad zone -> UTC
    assert ea.next_earnings_from_info(info, TODAY)["date"] == "2027-01-27"


@pytest.mark.parametrize("info", [{}, {"earningsTimestamp": ts(2026, 11, 1, 12, 0, "UTC")},
                                  {"earningsTimestamp": "n/a"}, {"earningsTimestamp": 0}])
def test_no_future_date_gives_none(info):
    assert ea.next_earnings_from_info(info, TODAY) == {"date": None}


# -- which stocks report soon -----------------------------------------------------------
CFG = {"portfolio": {
    "stocks": [{"ticker": "AAA", "name": "Alpha"}, {"ticker": "BBB", "name": "Beta"},
               {"ticker": "CCC", "name": "Gamma"}, {"ticker": "DDD", "name": "Delta"},
               {"ticker": "EEE", "name": "Eps"}, {"ticker": "BTC-USD", "name": "Bitcoin"},
               {"ticker": "GC=F", "name": "Gold"}],
    "etfs": [{"ticker": "ETF.DE", "name": "World"}]},
    "alerts": {"email_enabled": True}}


def fund(updated=FRESH, **dates):
    rows = [{"ticker": "AAA", "currency": "EUR", "financial_currency": "EUR",
             "next_earnings": {"date": dates.get("AAA", "2026-12-15"), "estimated": False}},
            {"ticker": "BBB", "currency": "USD", "financial_currency": "USD",
             "next_earnings": {"date": dates.get("BBB", "2026-12-19"), "estimated": True}},
            {"ticker": "CCC", "currency": "USD", "financial_currency": "EUR"},   # field missing
            {"ticker": "DDD", "next_earnings": {"date": None}},                 # Yahoo had none
            {"ticker": "EEE", "next_earnings": {"date": "2026-12-01"}}]         # date passed
    return {"updated": updated, "holdings": rows}


WEEKLY = {"earnings_calendar": [
    {"ticker": "AAA", "date": "2026-12-16", "eps_estimate": 2.15, "revenue_est": 21.3e9},
    {"ticker": "BBB", "date": "2026-11-20", "eps_estimate": 9.99, "revenue_est": 1e9}]}


class Fetch:
    """Stands in for Yahoo; records which tickers were asked."""
    def __init__(self, found=None):
        self.asked, self.found = [], found or {}

    def __call__(self, ticker, from_date="", to_date=""):
        self.asked.append((ticker, from_date, to_date))
        return self.found.get(ticker, [])


def test_dates_come_from_fundamentals_and_yahoo_is_asked_only_where_there_is_none():
    fetch = Fetch({"CCC": [{"date": "2026-12-16", "eps_estimate": 1.5, "revenue_est": 5e9}]})
    events, asked = ea.upcoming_reports(CFG, fund(), WEEKLY, TODAY, NOW, fetch=fetch)
    assert asked == ["CCC", "DDD", "EEE"]                     # never AAA / BBB / ETF / BTC / gold
    assert [a[0] for a in fetch.asked] == asked
    assert fetch.asked[0][1:] == ("2026-12-14", "2026-12-16")   # 2-day window
    assert [(e["ticker"], e["date"], e["source"]) for e in events] == [
        ("AAA", "2026-12-15", "fundamentals"), ("CCC", "2026-12-16", "yahoo")]   # BBB: 19th, outside
    assert events[1]["eps_estimate"] == 1.5


def test_window_ends_two_days_after_today():
    events, _ = ea.upcoming_reports(CFG, fund(BBB="2026-12-16"), WEEKLY, TODAY, NOW, fetch=Fetch())
    assert "BBB" in [e["ticker"] for e in events]
    events, _ = ea.upcoming_reports(CFG, fund(BBB="2026-12-17"), WEEKLY, TODAY, NOW, fetch=Fetch())
    assert "BBB" not in [e["ticker"] for e in events]
    events, _ = ea.upcoming_reports(CFG, fund(AAA="2026-12-14"), WEEKLY, TODAY, NOW, fetch=Fetch())
    assert "AAA" in [e["ticker"] for e in events]                          # report today


def test_old_fundamentals_file_means_every_stock_is_asked_directly():
    fetch = Fetch()
    _, asked = ea.upcoming_reports(CFG, fund(updated="2026-12-09T17:04:00"), WEEKLY, TODAY, NOW, fetch=fetch)
    assert asked == ["AAA", "BBB", "CCC", "DDD", "EEE"]
    _, asked = ea.upcoming_reports(CFG, {}, WEEKLY, TODAY, NOW, fetch=Fetch())
    assert len(asked) == 5


def test_estimates_only_from_the_same_report_in_the_saturday_list():
    events, _ = ea.upcoming_reports(CFG, fund(BBB="2026-12-16"), WEEKLY, TODAY, NOW, fetch=Fetch())
    by = {e["ticker"]: e for e in events}
    assert by["AAA"]["eps_estimate"] == 2.15                  # Saturday said 16th, now 15th: same report
    assert by["BBB"].get("eps_estimate") is None              # Saturday's BBB row is last quarter


def test_currency_is_the_stocks_own_or_marked_unclear():
    fetch = Fetch({"CCC": [{"date": "2026-12-16", "eps_estimate": 1.5, "revenue_est": 5e9}]})
    events, _ = ea.upcoming_reports(CFG, fund(), WEEKLY, TODAY, NOW, fetch=fetch)
    html = ea.earnings_alert_html(events, "x")
    assert "EUR 2.15" in html and "EUR 21.3B" in html                       # AAA trades + reports EUR
    assert "currency not certain: trades in USD, reports in EUR" in html    # CCC (like ASML)
    assert ">1.50<" in html and ">5.0B<" in html                            # no code when unclear
    assert "$" not in html


# -- once per report ---------------------------------------------------------------------
def test_each_report_is_alerted_once_and_a_moved_date_once_more():
    ev = [{"ticker": "AAA", "date": "2026-12-15"}, {"ticker": "BBB", "date": "2026-12-16"},
          {"ticker": "CCC", "date": "2027-02-10"}]
    alerted = {"AAA": {"date": "2026-12-15"},                 # already sent
               "BBB": {"date": "2026-12-18"},                 # moved 2 days earlier
               "CCC": {"date": "2026-11-05"}}                 # last quarter's report
    todo = ea.new_alerts(ev, alerted)
    assert [(t["ticker"], t["moved_from"]) for t in todo] == [("BBB", "2026-12-18"), ("CCC", None)]


@pytest.fixture
def env(tmp_path, monkeypatch):
    files = {"fund": tmp_path / "fundamentals.json", "weekly": tmp_path / "weekly_report.json",
             "state": tmp_path / "earnings_alerted.json"}
    files["fund"].write_text(json.dumps(fund()))
    files["weekly"].write_text(json.dumps(WEEKLY))
    monkeypatch.setattr(ea, "FUND_F", files["fund"])
    monkeypatch.setattr(ea, "WEEKLY_F", files["weekly"])
    monkeypatch.setattr(ea, "EARN_ALERTED_F", files["state"])
    calls = {"mail": [], "log": [], "ok": True, "fetch": Fetch()}
    monkeypatch.setattr(ea, "get_earnings_calendar", calls["fetch"])
    monkeypatch.setattr(ea, "send_email", lambda s, h, c: calls["mail"].append((s, h)) or calls["ok"])
    monkeypatch.setattr(ea, "append_alert", lambda *a: calls["log"].append(a))
    calls["files"] = files
    return calls


def run(cfg=CFG):
    return ea.check_earnings_alerts(cfg, today=TODAY, now=NOW)


def test_second_run_sends_nothing_and_a_moved_date_sends_one_more(env):
    assert run() == 1
    assert env["mail"][0][0] == "[EARNINGS] AAA report within 2 days"
    assert json.loads(env["files"]["state"].read_text())["AAA"]["date"] == "2026-12-15"
    assert env["log"] == [("earnings", "AAA", "AAA earnings on 2026-12-15")]
    assert [a[0] for a in env["fetch"].asked] == ["CCC", "DDD", "EEE"]

    assert run() == 0 and len(env["mail"]) == 1                 # movement run later that day

    env["files"]["fund"].write_text(json.dumps(fund(AAA="2026-12-16")))
    assert run() == 1 and len(env["mail"]) == 2
    assert "date moved from 2026-12-15" in env["mail"][1][1]
    assert env["log"][-1] == ("earnings", "AAA", "AAA earnings on 2026-12-16 (moved from 2026-12-15)")


def test_failed_email_is_tried_again_next_run(env):
    env["ok"] = False
    assert run() == 0 and not env["files"]["state"].exists() and env["log"] == []
    env["ok"] = True
    assert run() == 1 and len(env["mail"]) == 2


def test_email_switched_off_still_logs_each_report_once(env):
    env["ok"] = False
    cfg = dict(CFG, alerts={"email_enabled": False})
    assert run(cfg) == 1 and run(cfg) == 0
    assert len(env["log"]) == 1


# -- wiring ------------------------------------------------------------------------------
@pytest.mark.parametrize("mode", ["full", "movement"])
def test_both_digest_modes_run_the_earnings_check(mode, monkeypatch, tmp_path):
    called = []
    monkeypatch.setenv("DIGEST_MODE", mode)
    cfg = {"portfolio": {"stocks": [], "etfs": []}, "alerts": {"email_enabled": False}}
    monkeypatch.setattr(price_digest, "load_config", lambda: cfg)
    monkeypatch.setattr(price_digest, "SNAPSHOT_F", tmp_path / "snapshot.json")
    monkeypatch.setattr(price_digest, "update_health", lambda *a, **k: None)
    monkeypatch.setattr(price_digest, "save_config", lambda c: None)
    monkeypatch.setattr(price_digest, "append_alert", lambda *a: None)
    monkeypatch.setattr(price_digest, "check_movements", lambda s, c: 0)
    monkeypatch.setattr(price_digest, "check_52w_alerts", lambda s, c: None)
    monkeypatch.setattr(price_digest, "check_earnings_alerts", lambda c: called.append(mode))
    price_digest.main()
    assert called == [mode]


def test_fundamentals_stores_the_date_for_stocks_only(monkeypatch):
    import fundamentals
    import pandas as pd

    class Ticker:
        history_metadata = {"currency": "USD"}

        def history(self, **k): return pd.DataFrame({"Close": [99.0, 100.0]})

        def __init__(self, sym):
            self.info = {"shortName": sym, "exchangeTimezoneName": "America/New_York",
                         "earningsTimestampStart": ts(2027, 1, 28, 16, 5, "America/New_York")}
            self.earnings_history = self.quarterly_financials = self.insider_transactions = None

    monkeypatch.setattr(fundamentals.yf, "Ticker", Ticker)
    monkeypatch.setattr(fundamentals, "to_eur", lambda v, c: v)            # no FX download
    monkeypatch.setattr(fundamentals, "_get_fx_rate", lambda c: 1.0)
    stock = fundamentals.fetch_fundamentals({"ticker": "MSFT"}, "stock")
    assert stock["next_earnings"] == {"date": "2027-01-28", "estimated": False}
    assert "next_earnings" not in fundamentals.fetch_fundamentals({"ticker": "ETF.DE"}, "etf")
