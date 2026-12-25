"""Rules added in the review of 25 Dec 2026 (v16): quotes and FX, JSON, news, calendars, alerts,
the workflows' push script and the dashboard helpers."""
import json
import re
import shutil
import smtplib
import subprocess
from datetime import datetime, timezone
from types import SimpleNamespace

import pandas as pd
import pytest

from conftest import ROOT
import fundamentals
import macro_calendar
import price_digest
import saturday_summary
from pmlib import core, events, health, holdings, news, notify, prices
from pmlib.html_emails import news_digest_html, rating_change_html, safe_url
from pmlib.html_saturday import next_week_calendar_html, saturday_summary_html

HTML = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
NAN = float("nan")


# -- JSON files -------------------------------------------------------------------------
def test_saved_json_is_always_valid(tmp_path):
    f = tmp_path / "x.json"
    core.save_json(f, {"a": NAN, "b": [float("inf"), 1.5], "c": {"d": -float("inf")}})
    assert json.loads(f.read_text(), parse_constant=pytest.fail) == {"a": None, "b": [None, 1.5], "c": {"d": None}}
    assert [p.name for p in tmp_path.iterdir()] == ["x.json"]           # no temp file left


# -- exchange rates ---------------------------------------------------------------------
@pytest.fixture
def fx(tmp_path, monkeypatch):
    monkeypatch.setattr(prices, "_fx_cache", {})
    monkeypatch.setattr(prices, "_fx_from_last_run", set())
    monkeypatch.setattr(prices, "SNAPSHOT_F", tmp_path / "snapshot.json")

    def live(rate):
        monkeypatch.setattr(prices.yf, "Ticker", lambda s: SimpleNamespace(
            info={}, history=lambda **k: pd.DataFrame({"Close": [rate]})))
    return tmp_path / "snapshot.json", live


def test_live_rate_is_used_and_remembered(fx):
    fx[1](0.93)
    assert prices._get_fx_rate("USD") == 0.93 and prices.fx_rates_used() == {"USD": 0.93}
    assert prices.fx_issues() == []


@pytest.mark.parametrize("bad", [None, NAN, 0.0])
def test_without_a_live_rate_the_last_snapshot_rate_is_used_and_reported(fx, bad):
    fx[0].write_text(json.dumps({"fx_rates": {"USD": 0.9332, "GBP": 1.15}}))
    fx[1](bad)
    assert prices._get_fx_rate("USD") == 0.9332
    assert prices._get_fx_rate("GBX") == pytest.approx(0.0115)
    assert [i["key"] for i in prices.fx_issues()] == ["fx-fallback:GBP", "fx-fallback:USD"]


def test_no_rate_at_all_is_an_error_never_an_invented_one(fx):
    fx[1](None)
    with pytest.raises(ValueError, match="KRW"):
        prices._get_fx_rate("KRW")


def test_snapshot_file_carries_the_rates_and_health_the_issue():
    src = (ROOT / "scripts" / "price_digest.py").read_text(encoding="utf-8")
    assert 'public["fx_rates"] = fx_rates_used()' in src and "snapshot_issues(snapshot) + fx_issues()" in src


# -- quotes -----------------------------------------------------------------------------
class FakeTicker:
    """No fast_info on purpose: yfinance has deprecated it, nothing may use it."""
    def __init__(self, closes=(), meta=None, info=None, broken=False):
        self._c, self.history_metadata, self.info, self._broken = list(closes), meta, info or {}, broken
        self.asked = []

    def history(self, **k):
        self.asked.append(k)
        if self._broken:
            raise OSError("Yahoo down")
        return pd.DataFrame({"Close": self._c})


def test_quote_comes_from_the_daily_closes():
    t = FakeTicker([98.0, 100.0, 104.0, NAN], {"currency": "USD"}, {"regularMarketPrice": 1.0})
    assert prices.fetch_quote(t, "X") == (104.0, 100.0, "USD")              # NaN is not a price
    assert t.asked[0]["auto_adjust"] is False                              # real previous close, no dividend cut
    assert prices.fetch_quote(FakeTicker([5.0], {"currency": "EUR"}), "X") == (5.0, 5.0, "EUR")


@pytest.mark.parametrize("broken", [True, False])
def test_info_is_the_fallback_when_there_are_no_closes(broken):
    info = {"regularMarketPrice": 104.0, "regularMarketPreviousClose": 100.0, "currency": "GBp"}
    assert prices.fetch_quote(FakeTicker(broken=broken, info=info), "BA.L") == (104.0, 100.0, "GBX")
    nan = {"regularMarketPrice": NAN, "currentPrice": 7.0, "previousClose": 6.0, "currency": "EUR"}
    assert prices.fetch_quote(FakeTicker(broken=broken, info=nan), "X") == (7.0, 6.0, "EUR")
    assert prices.fetch_quote(FakeTicker(broken=broken), "X")[:2] == (0.0, 0.0)


def test_currency_comes_from_yahoo_not_from_the_suffix():
    # SMSN.L trades in USD: treating 3432 as pence would show -99 %
    assert prices.fetch_quote(FakeTicker([3400.0, 3432.0], {"currency": "USD"}), "SMSN.L") == (3432.0, 3400.0, "USD")
    assert prices.fetch_quote(FakeTicker([3432.0], info={"currency": "USD"}), "SMSN.L")[2] == "USD"
    assert prices.fetch_quote(FakeTicker([430.0]), "BP.L")[2] == "GBX"      # London = pence
    assert prices.fetch_quote(FakeTicker([430.0]), "MILDEF.ST")[2] == "SEK"


def test_deprecated_fast_info_is_not_used_anywhere():
    for f in (ROOT / "scripts").rglob("*.py"):
        assert not re.search(r"\.fast_info\b(?!:)", re.sub(r'""".*?"""', "", f.read_text(encoding="utf-8"), flags=re.S)), f.name


def test_no_recommendation_is_not_hold():
    assert prices.map_recommendation("none") == "" == prices.map_recommendation(None)
    assert prices.map_recommendation("strong_buy") == "buy"
    assert prices.map_recommendation("underperform") == "sell"


# -- fundamentals -----------------------------------------------------------------------
def test_quarter_without_a_reported_figure_is_neither_beat_nor_miss():
    df = pd.DataFrame({"epsEstimate": [9.6, 2.0], "epsActual": [NAN, 2.5]},
                      index=["2026-03-31", "2026-06-30"])
    out = fundamentals.fetch_earnings_surprise(SimpleNamespace(earnings_history=df))
    assert [(q["period"], q["beat"], q["surprise_pct"]) for q in out] == [("2026-06-30", True, 25.0)]


# -- HOLDINGS secret ----------------------------------------------------------------------
@pytest.mark.parametrize("raw", ['{"MSFT": "12,5"}', '{"MSFT": NaN}'])
def test_bad_share_count_is_not_repeated_in_the_public_log(raw, caplog):
    with caplog.at_level("INFO"):
        assert holdings.apply_holdings({"portfolio": {}}, raw) == "invalid-secret"
    assert "entry no. 1" in caplog.text and "12,5" not in caplog.text and "MSFT" not in caplog.text


# -- news ---------------------------------------------------------------------------------
def test_yfinance_news_in_the_new_and_the_old_format():
    new = {"id": "1", "content": {"title": "A", "pubDate": "2026-12-24T10:00:00Z", "summary": "<b>s</b>",
                                  "provider": {"displayName": "Reuters"},
                                  "canonicalUrl": {"url": "https://x.y/a"}}}
    assert news.yf_article(new) == {"title": "A", "source": "Reuters", "url": "https://x.y/a",
                                    "date": "2026-12-24", "summary": "s"}
    old = {"title": "B", "publisher": "P", "link": "https://x.y/b", "providerPublishTime": 1798100000}
    assert news.yf_article(old)["date"] == "2026-12-24" and news.yf_article(old)["title"] == "B"
    assert news.yf_article({"title": "C"})["date"] == ""                     # not 1970-01-01


def test_yfinance_news_reaches_the_result(monkeypatch):
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("x")))
    day = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(news.yf, "Ticker", lambda t: SimpleNamespace(news=[
        {"content": {"title": "Fresh", "pubDate": day}}, {"content": {"title": "Old", "pubDate": "2020-01-01"}}]))
    assert [a["title"] for a in news.get_company_news("MSFT")] == ["Fresh"]


def test_summaries_are_plain_text():
    google = '<a href="https://news.google.com/rss/articles/' + "x" * 300 + '" target="_blank">Title</a>&nbsp;Site'
    assert news.plain_text(google) == "Title Site"
    assert news.plain_text("&lt;p&gt;AT&amp;amp;T up&lt;/p&gt;") == "AT&T up"
    assert news.plain_text("P/E < 5 and growth > 3") == "P/E < 5 and growth > 3"
    assert news.plain_text('cut <a href="https://half') == "cut"


# -- e-mails ------------------------------------------------------------------------------
EVIL = "<img src=x onerror=alert(1)>"


def test_outside_text_is_escaped_in_every_email():
    art = {"title": EVIL, "source": EVIL, "url": "javascript:alert(1)", "date": "2999-01-01", "summary": EVIL}
    rating = {"date": "2999-01-01", "firm": EVIL, "from_grade": EVIL, "to_grade": EVIL + "Buy", "action": "up"}
    snap = {"stocks": [{"ticker": "A", "name": EVIL, "price_eur": 1}], "etfs": []}
    mails = [news_digest_html([{"ticker": "A", "name": "A", "news": [art]}], "x"),
             rating_change_html("A", "A", [rating]), price_digest.digest_html(snap, "x"),
             saturday_summary_html(snap, {"holdings": [{"ticker": "A", "ratings": [rating], "news": [art]}]},
                                   [{"ticker": "A", "name": EVIL, "move_pct": 1, "from_eur": 1, "to_eur": 1}])]
    for m in mails:
        assert "<img" not in m and "javascript:" not in m and "&lt;img" in m
    assert safe_url("https://a.b/?x=1&y='") == "https://a.b/?x=1&amp;y=&#x27;"


def test_saturday_estimates_carry_their_own_currency(monkeypatch):
    ev = {"date": "2027-02-24", "ticker": "ALV.DE", "name": "Allianz", "eps_estimate": 6.5, "revenue_est": 4e10}
    html = next_week_calendar_html({"earnings": [dict(ev, currency="EUR")]}, "a", "b")
    assert "EUR 6.50" in html and "EUR 40.0B" in html and "$" not in html
    assert ">6.50<" in next_week_calendar_html({"earnings": [dict(ev, currency="")]}, "a", "b")

    cfg = {"portfolio": {"stocks": [{"ticker": "ASML", "name": "ASML"}, {"ticker": "ALV.DE", "name": "Allianz"}],
                         "etfs": []}}
    monkeypatch.setattr(saturday_summary, "load_json", lambda *a: {"holdings": [
        {"ticker": "ASML", "currency": "USD", "financial_currency": "EUR"},
        {"ticker": "ALV.DE", "currency": "EUR", "financial_currency": "EUR"}]})
    monkeypatch.setattr(saturday_summary, "get_earnings_calendar", lambda t, **k: [{"date": k["from_date"]}])
    monkeypatch.setattr(saturday_summary, "get_dividends", lambda t, **k: [])
    monkeypatch.setattr(saturday_summary, "get_stock_splits", lambda t, **k: [])
    rows = {e["ticker"]: e for e in saturday_summary.fetch_calendars(cfg)[1]}
    assert rows["ALV.DE"]["currency"] == "EUR" and rows["ALV.DE"]["currency_note"] == ""
    assert rows["ASML"]["currency"] == "" and "not certain" in rows["ASML"]["currency_note"]


# -- earnings / dividend calendar -----------------------------------------------------------
def ts(day):
    return datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp()


@pytest.mark.parametrize("report,last_quarter,fy_end,expected", [
    ("2027-02-11", "2026-09-30", "2025-12-31", (4, 2026)),       # calendar year
    ("2027-04-28", "2026-12-31", "2026-12-31", (1, 2027)),
    ("2027-01-27", "2026-09-30", "2026-06-30", (2, 2027)),       # Microsoft: year ends in June
    ("2027-02-24", "2026-10-25", "2026-01-25", (4, 2027)),       # Nvidia: year ends late January
    ("2027-03-03", "2026-11-01", "2026-11-01", (1, 2027)),       # Broadcom: 1 Nov
    ("2027-06-10", "2027-01-31", "2026-11-01", (2, 2027)),       # 52/53-week year: months shift by one
    ("2027-02-11", None, None, (4, 2026)),                       # no fields: last calendar quarter
    ("2027-05-05", None, None, (1, 2027)),
])
def test_quarter_is_the_one_reported_on(report, last_quarter, fy_end, expected):
    info = {"mostRecentQuarter": ts(last_quarter), "lastFiscalYearEnd": ts(fy_end)} if last_quarter else {}
    assert events.reported_quarter(report, info) == expected


def _ticker(**kw):
    base = dict(earnings_dates=None, calendar={}, earnings_estimate=None, revenue_estimate=None, info={})
    return SimpleNamespace(**dict(base, **kw))


def test_annual_eps_is_never_shown_as_the_quarters_estimate(monkeypatch):
    est = pd.DataFrame({"avg": [2.5, 11.0]}, index=["0q", "0y"])
    cal = {"Earnings Date": [datetime(2027, 1, 28)]}
    monkeypatch.setattr(events.yf, "Ticker", lambda t: _ticker(calendar=cal, info={"forwardEps": 11.0}))
    (e,) = events.get_earnings_calendar("X")
    assert e["eps_estimate"] is None and e["revenue_est"] is None
    monkeypatch.setattr(events.yf, "Ticker", lambda t: _ticker(calendar=cal, earnings_estimate=est))
    (e,) = events.get_earnings_calendar("X")
    assert e["eps_estimate"] == 2.5 and e["revenue_est"] is None              # EPS is not revenue either
    full = dict(cal, **{"Earnings Average": 2.6, "Revenue Average": 9e10})
    monkeypatch.setattr(events.yf, "Ticker", lambda t: _ticker(calendar=full))
    (e,) = events.get_earnings_calendar("X")
    assert (e["eps_estimate"], e["revenue_est"]) == (2.6, 9e10)


@pytest.mark.parametrize("pay,shown", [(datetime(2026, 10, 23), ""), (None, ""), (datetime(2027, 1, 28), "2027-01-28")])
def test_pay_date_of_the_previous_dividend_is_dropped(monkeypatch, pay, shown):
    cal = {"Ex-Dividend Date": datetime(2027, 1, 8), "Dividend Date": pay}
    monkeypatch.setattr(events.yf, "Ticker", lambda t: _ticker(calendar=cal, info={"lastDividendValue": 0.5}))
    assert events.get_dividends("ORCL")[0]["pay_date"] == shown


# -- macro calendar --------------------------------------------------------------------------
def test_ecb_times_and_the_fomc_meeting_without_a_decision():
    ev = macro_calendar._build_hardcoded("2027-10-27", "2027-10-28")
    assert [(e["title"], e["time"]) for e in ev if e["currency"] == "EUR"] == [
        ("ECB Interest Rate Decision", "14:15 CET"), ("ECB Press Conference", "14:45 CET")]
    assert [e["title"] for e in ev if e["currency"] == "USD"] == ["FOMC strategy meeting (no rate decision)"]
    assert "Rate Decision (FOMC)" in macro_calendar._build_hardcoded("2027-11-17", "2027-11-17")[0]["title"]


def test_fred_asks_open_ended_and_filters_the_window_itself(monkeypatch, caplog):
    urls = []

    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return json.dumps({"release_dates": [{"date": "2027-01-08"}, {"date": "2027-02-05"}]}).encode()
    monkeypatch.setattr(macro_calendar.urllib.request, "urlopen", lambda r, timeout: urls.append(r.full_url) or Resp())
    assert macro_calendar._fetch_fred_dates(50, "KEY123", "2026-12-25", "2027-01-22") == ["2027-01-08"]
    assert "realtime_end=9999-12-31" in urls[0]

    def fail(*a, **k):
        import io
        raise macro_calendar.urllib.error.HTTPError("u", 400, "Bad Request", {}, io.BytesIO(b"bad value, api_key=KEY123"))
    monkeypatch.setattr(macro_calendar.urllib.request, "urlopen", fail)
    with caplog.at_level("WARNING"):
        assert macro_calendar._fetch_fred_dates(50, "KEY123", "a", "b") == []
    assert "bad value" in caplog.text and "KEY123" not in caplog.text


@pytest.mark.parametrize("key,dates,flagged", [("K", [], True), ("", [], False), ("K", [{"date": "2027-01-08",
                         "time": "14:30 CET", "title": "NFP"}], False)])
def test_empty_fred_calendar_is_a_health_issue(tmp_path, monkeypatch, key, dates, flagged):
    seen = []
    monkeypatch.setenv("FRED_API_KEY", key)
    monkeypatch.setattr(macro_calendar, "MACRO_F", tmp_path / "m.json")
    monkeypatch.setattr(macro_calendar, "_fetch_fred_events", lambda a, b: list(dates))
    monkeypatch.setattr(macro_calendar, "load_config", lambda: {})
    monkeypatch.setattr(macro_calendar, "macro_date_issues", lambda *a: [])
    monkeypatch.setattr(macro_calendar, "update_health", lambda s, i, c: seen.extend(i))
    macro_calendar.main()
    assert [i["key"] for i in seen] == (["macro-fred-empty"] if flagged else [])


# -- alerts are not lost when an e-mail fails ------------------------------------------------
def test_health_mail_that_failed_is_sent_on_the_next_run(tmp_path, monkeypatch):
    logged, results = [], [False, True, True]
    monkeypatch.setattr(notify, "append_alert", lambda *a: logged.append(a))
    issue = [{"key": "k", "scope": "fundamentals", "message": "m"}]
    sent = []
    for _ in range(4):
        health.update_health("fundamentals", [dict(issue[0])], {"alerts": {"email_enabled": True}},
                             sender=lambda *a: sent.append(1) or results[len(sent) - 1], path=tmp_path / "h.json")
    assert len(sent) == 2 and len(logged) == 1          # run 2 failed, run 3 sent, run 4 quiet


def test_health_with_email_switched_off_is_logged_once(tmp_path, monkeypatch):
    logged = []
    monkeypatch.setattr(notify, "append_alert", lambda *a: logged.append(a))
    for _ in range(4):
        health.update_health("x", [{"key": "k", "scope": "x", "message": "m"}], {"alerts": {"email_enabled": False}},
                             sender=lambda *a: False, path=tmp_path / "h.json")
    assert len(logged) == 1


def test_fundamentals_step_gets_the_mail_secrets():
    yml = (ROOT / ".github" / "workflows" / "fundamentals.yml").read_text(encoding="utf-8")
    step = yml.split("- name: Run fundamentals")[1].split("- name:")[0]
    assert all(s in step for s in ("EMAIL_FROM", "EMAIL_PASSWORD", "EMAIL_TO"))


CFG = {"alerts": {"email_enabled": True, "email_from": "a", "email_password": "b", "email_to": "c"}}


@pytest.mark.parametrize("error,tries,ok", [(OSError("down"), 3, True), (OSError("down"), 9, False),
                                            (smtplib.SMTPAuthenticationError(535, b"no"), 9, False)])
def test_mail_is_retried_but_not_with_a_wrong_password(monkeypatch, error, tries, ok):
    calls = []

    class Smtp:
        def __init__(self, *a, **k): calls.append(1)
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def login(self, *a):
            if len(calls) < tries:
                raise error
        def send_message(self, m): pass
    monkeypatch.setattr(notify.smtplib, "SMTP_SSL", Smtp)
    monkeypatch.setattr(notify.time, "sleep", lambda s: None)
    assert notify.send_email("s", "h", CFG) is ok
    assert len(calls) == (1 if isinstance(error, smtplib.SMTPAuthenticationError) else 3)


@pytest.fixture
def w52(tmp_path, monkeypatch):
    f = tmp_path / "52.json"
    monkeypatch.setattr(price_digest, "ALERTED_52W_F", f)
    monkeypatch.setattr(price_digest, "append_alert", lambda *a: None)
    sent = []

    def run(price, ok=True):
        monkeypatch.setattr(price_digest, "send_email", lambda *a: sent.append(price) or ok)
        price_digest.check_52w_alerts({"stocks": [{"ticker": "HO.PA", "price_eur": price, "52w_high": 284.0,
                                                   "52w_low": 200.0}], "etfs": []}, CFG)
        return len(sent)

    def next_day():
        f.write_text(json.dumps(dict(json.loads(f.read_text()), date="2000-01-01")))
    return run, next_day


def test_52w_alert_not_repeated_while_the_price_stands_still(w52):
    run, next_day = w52
    assert run(283.1) == 1 and run(283.5) == 1           # once per day
    next_day()
    assert run(283.1) == 1                                # holiday: same price, same event
    assert run(283.6) == 2                                # traded again


def test_52w_alert_is_tried_again_when_the_mail_failed(w52):
    run, _ = w52
    assert run(283.1, ok=False) == 1 and run(283.1) == 2 and run(283.1) == 2


def test_movement_alert_names_the_configured_threshold(monkeypatch):
    log, mail = [], []
    monkeypatch.setattr(price_digest, "append_alert", lambda *a: log.append(a[2]))
    monkeypatch.setattr(price_digest, "send_email", lambda s, h, c: mail.append(h))
    monkeypatch.setattr(price_digest, "save_config", lambda c: None)
    cfg = {"alerts": {"movement_threshold_pct": 4.5}, "last_prices": {"A": 100.0}}
    price_digest.check_movements({"stocks": [{"ticker": "A", "price_eur": 105.0, "change_pct": 5.0}], "etfs": []}, cfg)
    assert "[CROSSED 4.5%]" in log[0] and "crossed 4.5%" in mail[0]


# -- commit_data.sh: overlapping workflow runs ---------------------------------------------
@pytest.fixture
def repos(tmp_path, monkeypatch):
    if not (shutil.which("git") and shutil.which("bash")):
        pytest.skip("git / bash not installed")
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": "/dev/null", "GITHUB_REF_NAME": "main",
                 "PUSH_WAIT": "0"}.items():
        monkeypatch.setenv(k, v)

    def git(where, *a):
        return subprocess.run(["git", *a], cwd=where, check=True, capture_output=True, text=True).stdout
    git(tmp_path, "init", "-q", "--bare", "-b", "main", "origin")
    git(tmp_path, "clone", "-q", "origin", "seed")
    seed = tmp_path / "seed"
    (seed / "docs").mkdir()
    for name, v in {"docs/a.json": "a0", "docs/b.json": "b0", "portfolio_config.json": "c0"}.items():
        (seed / name).write_text(v)
    git(seed, "checkout", "-q", "-B", "main"), git(seed, "add", "-A"), git(seed, "commit", "-qm", "0")
    git(seed, "push", "-q", "origin", "main")
    for run in ("one", "two"):
        git(tmp_path, "clone", "-q", "origin", run)

    def commit(run, files, *paths):
        for n, v in files.items():
            (tmp_path / run / n).write_text(v)
        return subprocess.run(["bash", str(ROOT / "scripts" / "commit_data.sh"), "msg " + run, *paths],
                              cwd=tmp_path / run, capture_output=True, text=True)

    return commit, lambda n: git(tmp_path / "origin", "show", "main:" + n)


def test_a_run_that_was_overtaken_still_gets_its_files_in(repos):
    commit, show = repos
    assert commit("one", {"docs/a.json": "a1", "portfolio_config.json": "owner"}, "docs/", "portfolio_config.json").returncode == 0
    r = commit("two", {"docs/b.json": "b2", "docs/new.json": "n2", "portfolio_config.json": "bot"},
               "docs/", "portfolio_config.json")
    assert r.returncode == 0, r.stderr
    assert (show("docs/a.json"), show("docs/b.json"), show("docs/new.json")) == ("a1", "b2", "n2")
    assert show("portfolio_config.json") == "owner"          # changed meanwhile: that version wins


def test_config_is_saved_when_nobody_else_changed_it_and_nothing_to_do_is_fine(repos):
    commit, show = repos
    commit("one", {"docs/a.json": "a1"}, "docs/")
    assert commit("two", {"portfolio_config.json": "bot"}, "docs/", "portfolio_config.json").returncode == 0
    assert show("portfolio_config.json") == "bot" and show("docs/a.json") == "a1"
    assert commit("two", {}, "docs/").returncode == 0


def test_every_data_workflow_uses_the_script():
    for f in ("price_digest", "movement_check", "fundamentals", "saturday_summary"):
        yml = (ROOT / ".github" / "workflows" / (f + ".yml")).read_text(encoding="utf-8")
        assert "bash scripts/commit_data.sh" in yml and "git push" not in yml


# -- dashboard ----------------------------------------------------------------------------------
def js(code, tz="Europe/Vienna"):
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    script = re.search(r"<script>(.*?)</script>\s*</body>", HTML, re.S).group(1).rstrip()
    assert script.endswith("reload();")                      # start-up call: not in tests
    script = script[:-len("reload();")]
    dom = """const els = {}; const mk = () => ({style:{}, classList:{add(){},remove(){},toggle(){}}, value:'', innerHTML:'', textContent:''});
      const document = {getElementById: id => els[id] = els[id] || mk(), querySelectorAll: () => []};
      const sessionStorage = {getItem: () => null, setItem(){}, removeItem(){}}; const localStorage = sessionStorage;
      const setInterval = () => 0; const setTimeout = () => 0; const window = {};"""
    out = subprocess.run([node, "-e", dom + script + ";" + code], capture_output=True, text=True,
                         env={"TZ": tz, "PATH": "/usr/bin:/bin"})
    assert out.returncode == 0, out.stderr[-1500:]
    return out.stdout


def test_dashboard_escapes_headlines_names_and_links():
    e = json.dumps(EVIL)
    out = js(f"""
      intel = {{holdings: [{{ticker:'A', name:{e}, ratings:[{{date:'2999-01-01', firm:{e}, from_grade:{e}, to_grade:{e}, source:'broker'}}],
        new_ratings:[{{date:'2999-01-01', firm:{e}, to_grade:{e}}}], news:[{{title:{e}, source:{e}, url:'javascript:alert(1)'}}]}}]}};
      snap = {{stocks:[{{ticker:'A', name:{e}, sector:{e}, price_eur:1, stale:true, stale_reason:{e}}}, {{ticker:'B', error:{e}}}],
               etfs:[{{ticker:'E', name:{e}, holdings:[{{ticker:{e}, name:{e}, weight_pct:1}}], holdings_meta:{{source:'ssga'}}}}]}};
      alerts = [{{type:'x', message:{e}}}]; health = {{scopes:{{a:[{{message:{e}}}]}}}};
      fundamentals = {{holdings:[{{ticker:'A', name:{e}, sector:{e}, price_eur:1, score:{{total:5, group:'Low'}},
        insider_transactions:[{{date:'x', insider:{e}, title:{e}, transaction:{e}}}]}}]}};
      renderIntel(); renderDashboard(); renderEtf(); renderAlerts(); renderHealth(); renderScores(); renderInsiders(); renderTargets();
      console.log(Object.values(els).map(x => x.innerHTML).join('\\n'));""")
    assert "&lt;img" in out and "<img" not in out and "javascript:" not in out


def test_dashboard_money_and_week_labels():
    out = js("""
      weeklyReport = {earnings_calendar: [
        {date:'2027-01-27', ticker:'ALV.DE', eps_estimate:6.5, revenue_est:4e10, currency:'EUR'},
        {date:'2027-01-28', ticker:'ASML', eps_estimate:7.25, revenue_est:9e9, currency:'', currency_note:'not certain'},
        {date:'2027-02-01', ticker:'X', currency:''}],
        dividend_calendar: [{ex_date:'2027-01-08', ticker:'MILDEF.ST', amount:0.75, currency:'SEK'}]};
      renderWeekly();
      console.log(els['wr-earnings-wrap'].innerHTML + els['wr-exdiv-wrap'].innerHTML);""")
    assert "1 Feb → 5 Feb" in out                                 # report on a Monday
    assert "25 Jan → 29 Jan" in out                               # Monday to Friday, in Vienna too
    assert "€6.50" in out and "€40.00B" in out and "7.25 <span title=\"not certain\"" in out
    assert "SEK 0.75" in out and "$" not in out


def test_score_table_filter_zero_and_missing_values_last():
    out = js("""
      const row = (t, chg, pe) => ({ticker:t, name:t, price_eur:1, change_pct:chg, pe_ratio:pe, score:{total:50, group:'Middle'}});
      fundamentals = {holdings:[row('UP',1,30), row('DOWN',-1,10), row('NOPE',2,null)]};
      document.getElementById('sc-min-chg').value = '0'; scSortField = 'pe'; scSortDir = 'asc'; renderScores();
      console.log(scFiltered.map(x => x.h.ticker).join());
      scSortDir = 'desc'; document.getElementById('sc-min-chg').value = ''; renderScores();
      console.log(scFiltered.map(x => x.h.ticker).join());""")
    assert out.split() == ["UP,NOPE", "UP,DOWN,NOPE"]


def test_only_sales_are_red_in_the_insider_table():
    out = js("""const t = x => ({date:'d', transaction:x});
      fundamentals = {holdings:[{ticker:'A', insider_transactions:[t('Sale at price 5'), t('Purchase'), t('Stock Gift at price 0'), t('')]}]};
      renderInsiders(); console.log([...els['mi-insiders'].innerHTML.matchAll(/color:var\\(--(up|dn|muted)\\);font-size:12px/g)].map(m => m[1]).join());""")
    assert out.strip() == "dn,up,muted,muted"
