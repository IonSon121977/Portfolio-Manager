"""Market sentiment composite (market_sentiment.py, Dec 2026 rebuild) and its dashboard display."""
import json
import re
import shutil
import subprocess
from datetime import date

import pandas as pd
import pytest

from conftest import ROOT
import market_sentiment as ms

HTML = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")


def ind(price, ma50=None, chg=0.0):
    return {"price": price, "prev": price, "chg_pct": chg, "ma50": ma50,
            "above_ma50": (price > ma50) if ma50 else None}


# VIX / DAX / EUR/USD levels of the 12 Dec 2026 run; the new indicators are test values
ALL = {"vix": ind(23.25, 20.63), "vix_term": ind(24.5), "hy_spread": {"price": 3.1, "date": "2026-12-11"},
       "sp500": ind(6900.0, 6800.0), "sox": ind(7000.0, 7200.0), "dax": ind(25315.6, 25648.72),
       "eurusd": ind(1.0762, 1.1082)}


# -- set-up ----------------------------------------------------------------------------
def test_seven_indicators_fixed_weights_adding_to_100():
    assert ms.WEIGHTS == {"vix": 0.15, "vix_term": 0.10, "hy_spread": 0.15, "sp500": 0.25,
                          "sox": 0.10, "dax": 0.15, "eurusd": 0.10}
    assert round(sum(ms.WEIGHTS.values()), 9) == 1.0
    assert ms.SYMBOLS == {"vix": "^VIX", "vix_term": "^VIX3M", "sp500": "^GSPC", "sox": "^SOX",
                          "dax": "^GDAXI", "eurusd": "EURUSD=X"}
    assert ms.MIN_INDICATORS == 5 and ms.FRED_SERIES == "BAMLH0A0HYM2"


def test_old_indicators_are_gone():
    src = (ROOT / "scripts" / "market_sentiment.py").read_text(encoding="utf-8")
    assert "^STOXX50E" not in src and "V2TX" not in src
    assert "stoxx50" not in ms.WEIGHTS and "vstoxx" not in ms.WEIGHTS
    s = ms.calc_composite_score(dict(ALL, stoxx50=ind(1.0, 2.0), vstoxx={"price": 50.0}))
    assert s == ms.calc_composite_score(ALL)                   # old keys in the data are ignored


# -- score -------------------------------------------------------------------------------
def test_all_seven_indicators():
    s = ms.calc_composite_score(ALL)
    c = s["components"]
    # VIX 23.25 -> 50; 23.25/24.5 = 0.949 -> 60; HY 3.1 -> 60; S&P +1.47 % -> 55; SOX -2.78 % -> 35;
    # DAX -1.30 % -> 45; EUR/USD -2.89 % -> 35
    assert [c[k]["score"] for k in ms.WEIGHTS] == [50, 60, 60, 55, 35, 45, 35]
    expected = 50 + (0 * .15 + 10 * .10 + 10 * .15 + 5 * .25 - 15 * .10 - 5 * .15 - 15 * .10)
    assert s["score"] == round(expected) == 50 and (s["used"], s["of"], s["missing"]) == (7, 7, [])
    assert {k: v["weight_pct"] for k, v in c.items()} == {k: w * 100 for k, w in ms.WEIGHTS.items()}
    assert c["vix_term"]["value"] == 0.949 and c["hy_spread"]["date"] == "2026-12-11"


def test_missing_indicator_is_left_out_and_weights_rescaled():
    part = dict(ALL, hy_spread={"error": "HTTP 403"}, sox={"error": "No price data"})
    s = ms.calc_composite_score(part)
    wsum = 1 - .15 - .10
    expected = 50 + (0 * .15 + 10 * .10 + 5 * .25 - 5 * .15 - 15 * .10) / wsum
    assert s["score"] == round(expected) and s["used"] == 5
    assert s["missing"] == ["US high-yield spread", "Semiconductors (SOX)"]
    assert s["components"]["sp500"]["weight_pct"] == round(25 / wsum, 1)


def test_fewer_than_five_gives_no_score():
    four = {k: ALL[k] for k in ("vix", "vix_term", "sp500", "dax")}
    s = ms.calc_composite_score(four)
    assert s["score"] is None and s["label"] == "Not available" and s["used"] == 4
    assert ms.calc_composite_score({})["score"] is None


def test_vix_term_needs_both_vix_values():
    assert ms.calc_composite_score(dict(ALL, vix={"error": "x"}))["components"].get("vix_term") is None
    assert "vix_term" not in ms.calc_composite_score(dict(ALL, vix_term={"error": "x"}))["components"]


def test_no_50_day_average_means_no_trend_not_neutral():
    s = ms.calc_composite_score(dict(ALL, dax=ind(25000.0, None)))
    assert "dax" not in s["components"] and "DAX" in s["missing"]


def test_bands():
    def score(fn, *args):
        return fn(*args)["score"]
    assert [score(ms._vix_component, ind(p)) for p in (11, 14, 19, 24, 29, 39, 45)] == [90, 75, 60, 50, 35, 20, 10]
    assert [score(ms._term_component, ind(r * 20), ind(20.0)) for r in (0.8, 0.9, 0.97, 1.05, 1.2)] == \
        [70, 60, 50, 35, 20]
    assert [score(ms._hy_component, {"price": p}) for p in (2.5, 3.5, 4.5, 5.5, 7.0, 9.0)] == [70, 60, 50, 40, 25, 15]
    assert [score(ms._trend_component, ind(100 + d, 100)) for d in (6, 3, 1, -1, -3, -6)] == [80, 65, 55, 45, 35, 20]
    assert ms._trend_component(ind(100.0, 100.0))["score"] == 45            # exactly on the average


# -- data ----------------------------------------------------------------------------------
@pytest.mark.parametrize("n, ma", [(49, None), (50, 125.5), (80, 155.5)])
def test_50_day_average_only_with_50_closes(monkeypatch, n, ma):
    closes = [float(i) for i in range(101, 101 + n)]

    class T:
        def __init__(self, sym):
            pass

        def history(self, period, interval):
            assert period == "6mo"
            return pd.DataFrame({"Close": closes})
    monkeypatch.setattr(ms.yf, "Ticker", T)
    r = ms.fetch_indicator("^GSPC", "S&P 500")
    assert r["price"] == closes[-1] and r["ma50"] == ma
    assert r["above_ma50"] == (None if ma is None else True)


FRED_JSON = json.dumps({"observations": [{"date": "2026-12-14", "value": "."},
                                         {"date": "2026-12-11", "value": "3.12"}]})
FRED_CSV = "observation_date,BAMLH0A0HYM2\n2026-12-10,3.05\n2026-12-11,3.12\n2026-12-14,.\n"


def test_fred_parsers_take_the_newest_value():
    assert ms.parse_fred_json(FRED_JSON) == ("2026-12-11", 3.12)
    assert ms.parse_fred_csv(FRED_CSV) == ("2026-12-11", 3.12)
    assert ms.parse_fred_csv("observation_date,X\n") == (None, None)


def test_fred_uses_the_key_first_then_the_public_csv(monkeypatch, caplog):
    urls = []

    def get(url):
        urls.append(url)
        if "api.stlouisfed.org" in url:
            raise OSError("HTTP 500 for key SECRET123")
        return FRED_CSV
    monkeypatch.setattr(ms, "_http_get", get)
    monkeypatch.setenv("FRED_API_KEY", "SECRET123")
    r = ms.fetch_fred("BAMLH0A0HYM2", "HY", today=date(2026, 12, 15))
    assert r["price"] == 3.12 and r["source"] == "fred-csv" and len(urls) == 2
    assert "api_key=SECRET123" in urls[0] and "fredgraph.csv?id=BAMLH0A0HYM2" in urls[1]
    assert "SECRET123" not in caplog.text and "***" in caplog.text           # key never logged

    urls.clear()
    monkeypatch.delenv("FRED_API_KEY")
    monkeypatch.setattr(ms, "_http_get", lambda url: urls.append(url) or FRED_CSV)
    assert ms.fetch_fred("BAMLH0A0HYM2", "HY", today=date(2026, 12, 15))["source"] == "fred-csv"
    assert len(urls) == 1                                                     # no key: CSV only


def test_old_fred_value_counts_as_missing(monkeypatch):
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    monkeypatch.setattr(ms, "_http_get", lambda url: FRED_CSV)
    assert "error" in ms.fetch_fred("BAMLH0A0HYM2", "HY", today=date(2026, 12, 22))     # 11 days
    assert "error" not in ms.fetch_fred("BAMLH0A0HYM2", "HY", today=date(2026, 12, 21))


def test_workflow_passes_the_fred_key_to_the_sentiment_step():
    wf = (ROOT / ".github" / "workflows" / "fundamentals.yml").read_text(encoding="utf-8")
    step = wf[wf.index("Run market sentiment"):wf.index("Run macro calendar")]
    assert "FRED_API_KEY:   ${{ secrets.FRED_API_KEY }}" in step


# -- history -------------------------------------------------------------------------------
def test_history_one_value_per_day_400_days():
    s = ms.calc_composite_score(ALL)
    h = ms.update_history({}, date(2026, 12, 15), s)
    h = ms.update_history(h, date(2026, 12, 15), dict(s, score=61, label="Greed"))     # later run
    assert h == {"2026-12-15": {"score": 61, "label": "Greed", "used": 7, "of": 7}}
    old = {"2025-11-10": {"score": 40}, "2025-11-11": {"score": 41}}
    h = ms.update_history(old, date(2026, 12, 15), s)
    assert list(h) == ["2025-11-11", "2026-12-15"]                       # 2025-11-10 = 400 days ago
    assert ms.update_history(h, date(2026, 12, 16), {"score": None}) == h


def test_main_writes_score_and_history(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(ms, "SENTIMENT_F", tmp_path / "s.json")
    monkeypatch.setattr(ms, "HISTORY_F", tmp_path / "h.json")
    by_symbol = {ms.SYMBOLS[k]: ALL[k] for k in ms.SYMBOLS if k != "sox"}
    calls = []

    def fake(ticker, label, fallbacks=None):
        calls.append(ticker)
        return dict(by_symbol[ticker], ticker=ticker) if ticker in by_symbol else \
            {"ticker": ticker, "error": "No price data"}
    monkeypatch.setattr(ms, "fetch_indicator", fake)
    monkeypatch.setattr(ms, "fetch_fred", lambda s, l: dict(ALL["hy_spread"], ticker=s))
    ms.main()
    out = json.loads((tmp_path / "s.json").read_text())
    assert calls == ["^VIX", "^VIX3M", "^GSPC", "^SOX", "^GDAXI", "EURUSD=X"]
    assert out["composite"]["missing"] == ["Semiconductors (SOX)"] and out["composite"]["used"] == 6
    hist = json.loads((tmp_path / "h.json").read_text())
    assert list(hist.values())[0]["score"] == out["composite"]["score"]
    assert "left out of the score: Semiconductors (SOX)" in caplog.text


# -- dashboard -----------------------------------------------------------------------------
def test_dashboard_has_a_card_per_indicator_and_no_advice():
    cards = HTML[HTML.index("const cards = ["):HTML.index("const indEl")]
    for k in ms.WEIGHTS:
        assert f"key: '{k}'" in cards
    assert "stoxx50" not in HTML and "Euro Stoxx" not in HTML and "vstoxx" not in HTML.lower()
    for phrase in ("position sizing", "prudent", "may outperform", "defensive positioning"):
        assert phrase not in HTML
    banner = HTML[HTML.index("function renderSentimentBanner"):HTML.index("function renderTargets")]
    assert ".value" not in banner and "vix.price" in banner


def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    return subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout.strip()


def _facts(sentiment):
    fn = re.search(r"function sentimentFacts\(sent\) \{.*?\n\}\n", HTML, re.S).group(0)
    return _node(fn + f"console.log(sentimentFacts({json.dumps(sentiment)}));")


def test_dashboard_fact_line():
    txt = _facts({"composite": ms.calc_composite_score(ALL), "indicators": ALL})
    assert txt == ("Composite 50 (Neutral), from 7 of 7 indicators · VIX 23.3 · VIX / 3-month VIX 0.95 · "
                   "US high-yield spread 3.10% · S&P 500 +1.5% vs 50-day average · "
                   "SOX -2.8% vs 50-day average · DAX -1.3% vs 50-day average · "
                   "EUR/USD -2.9% vs 50-day average.")
    part = dict(ALL, sox={"error": "x"})
    assert _facts({"composite": ms.calc_composite_score(part), "indicators": part}).endswith(
        "Not available (left out): Semiconductors (SOX).")


def _history_html(history):
    fn = re.search(r"function renderSentimentHistory\(\) \{.*?\n\}\n", HTML, re.S).group(0)
    return _node("const el = {innerHTML: ''}; const document = {getElementById: () => el};"
                 f"const sentHistory = {json.dumps(history)};" + fn +
                 "renderSentimentHistory(); console.log(el.innerHTML);")


def test_dashboard_history_line():
    assert "the line appears from the second day on" in _history_html({})
    h = {f"2026-11-{d:02d}": {"score": 40 + d} for d in range(1, 31)}
    h.update({"2026-12-01": {"score": 55}, "2026-12-02": {"score": 57}})
    html = _history_html(h)
    assert "Last 30 days" in html and "<polyline" in html
    assert "2026-11-03: 43" in html and "2026-12-02: 57" in html             # oldest 2 days dropped
