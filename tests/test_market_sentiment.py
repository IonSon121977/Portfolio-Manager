"""Market sentiment composite (market_sentiment.py) and its dashboard display."""
import json
import re
import shutil
import subprocess

import pytest

from conftest import ROOT
import market_sentiment as ms

HTML = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")


def ind(price, ma50=None, chg=0.0):
    return {"price": price, "prev": price, "chg_pct": chg, "ma50": ma50,
            "above_ma50": (price > ma50) if ma50 else None}


# Real values of the run on 6 Dec 2026 (log pasted by the owner)
REAL = {"vix": ind(21.67, 19.9262, 17.45), "eurusd": ind(1.0813, 1.112, -0.02),
        "stoxx50": ind(6201.54, 6182.8494), "dax": ind(25917.0508, 25602.5037)}


# ── a2: VSTOXX removed ──────────────────────────────────────────────────────
def test_vstoxx_is_no_longer_fetched_or_scored():
    src = (ROOT / "scripts" / "market_sentiment.py").read_text(encoding="utf-8")
    assert "fetch_indicator(\"V2TX" not in src and "OVS.EX\"" not in src
    assert "vstoxx" not in ms.WEIGHTS
    s = ms.calc_composite_score(dict(REAL, vstoxx={"price": 50.0}))      # old data ignored
    assert s == ms.calc_composite_score(REAL)


# ── b: a missing indicator is left out, weights rescaled ────────────────────
def test_real_run_all_four_indicators():
    s = ms.calc_composite_score(REAL)
    # VIX 50, EURUSD 50, Stoxx 55 (+0.3 %), DAX 55 (+1.23 %): 50 + 5*(0.25+0.15)/0.75 = 52.67
    assert (s["score"], s["label"], s["used"], s["of"], s["missing"]) == (53, "Neutral", 4, 4, [])
    assert s["components"]["stoxx50"]["contribution"] == 1.7
    assert s["components"]["dax"]["contribution"] == 1.0
    assert round(sum(c["weight_pct"] for c in s["components"].values())) == 100


def test_missing_indicator_is_left_out_not_counted_as_neutral():
    calm = {"vix": ind(11.0, 12.0), "eurusd": ind(1.1, 1.1, 0.0),
            "stoxx50": ind(110.0, 100.0), "dax": {"error": "No price data for ^GDAXI"}}
    s = ms.calc_composite_score(calm)
    # VIX 90 (w .20), EURUSD 50 (w .15), Stoxx 80 (w .25) over 0.60
    expected = round(50 + ((90 - 50) * 0.20 + 0 + (80 - 50) * 0.25) / 0.60)
    assert s["score"] == expected == 76
    assert s["missing"] == ["DAX"] and s["used"] == 3 and "dax" not in s["components"]
    assert calm["dax"] == {"error": "No price data for ^GDAXI"}


def test_fewer_than_three_indicators_gives_no_score():
    two = {"vix": ind(15.0), "stoxx50": ind(100.0, 99.0)}
    s = ms.calc_composite_score(two)
    assert s["score"] is None and s["label"] == "Not available"
    assert s["missing"] == ["EUR/USD", "DAX"] and s["components"] == {}
    assert ms.calc_composite_score({})["score"] is None


def test_bands_unchanged():
    def vix_score(p):
        return ms._vix_component(ind(p))["score"]
    assert [vix_score(p) for p in (11, 14, 19, 24, 29, 39, 45)] == [90, 75, 60, 50, 35, 20, 10]
    assert [ms._eurusd_component(ind(1, chg=c))["score"]
            for c in (1.5, 0.5, 0.0, -0.5, -1.5)] == [80, 65, 50, 35, 20]
    assert [ms._trend_component(ind(100 + d, 100))["score"]
            for d in (6, 3, 1, -1, -3, -6)] == [80, 65, 55, 45, 35, 20]


def test_price_exactly_on_ma50_keeps_its_zero_distance():
    c = ms._trend_component({"price": 100.0, "ma50": 100.0, "above_ma50": False})
    assert c["pct_from_ma"] == 0.0 and c["score"] == 45


def test_main_logs_missing_indicators(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(ms, "SENTIMENT_F", tmp_path / "s.json")
    data = {"^VIX": REAL["vix"], "EURUSD=X": REAL["eurusd"], "^STOXX50E": REAL["stoxx50"]}
    calls = []

    def fake(ticker, label, fallbacks=None):
        calls.append(ticker)
        return dict(data[ticker], ticker=ticker, label=label) if ticker in data else \
            {"ticker": ticker, "label": label, "error": "No price data"}
    monkeypatch.setattr(ms, "fetch_indicator", fake)
    ms.main()
    out = json.loads((tmp_path / "s.json").read_text())
    assert calls == ["^VIX", "EURUSD=X", "^STOXX50E", "^GDAXI"]
    assert out["composite"]["missing"] == ["DAX"] and "vstoxx" not in out["indicators"]
    assert "left out of the score: DAX" in caplog.text


# ── c: dashboard shows the levels and facts only ────────────────────────────
def test_dashboard_reads_price_and_gives_no_advice():
    banner = HTML[HTML.index("function renderSentimentBanner"):HTML.index("function renderTargets")]
    assert ".value" not in banner and "vix.price" in banner
    for phrase in ("position sizing", "prudent", "may outperform", "defensive positioning"):
        assert phrase not in HTML
    assert "vstoxx" not in HTML.lower()


def _facts(sentiment):
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    m = re.search(r"function sentimentFacts\(sent\) \{.*?\n\}\n", HTML, re.S)
    js = m.group(0) + f"console.log(sentimentFacts({json.dumps(sentiment)}));"
    return subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout.strip()


def test_dashboard_fact_line_real_run():
    sent = {"composite": ms.calc_composite_score(REAL), "indicators": REAL}
    assert _facts(sent) == ("Composite 53 (Neutral), from 4 of 4 indicators · VIX 21.7 · "
                            "Euro Stoxx 50 +0.3% vs 50-day average · DAX +1.2% vs 50-day average.")


def test_dashboard_fact_line_names_missing_and_no_score():
    part = dict(REAL, dax={"error": "x"})
    txt = _facts({"composite": ms.calc_composite_score(part), "indicators": part})
    assert txt.endswith("Not available (left out): DAX.") and "from 3 of 4" in txt
    none = {"composite": ms.calc_composite_score({}), "indicators": {}}
    assert _facts(none) == ("Sentiment score not available — no data for: "
                            "VIX, EUR/USD, Euro Stoxx 50, DAX.")


def test_indicator_with_error_is_left_out_even_if_it_has_a_price():
    s = ms.calc_composite_score(dict(REAL, vix=dict(REAL["vix"], error="stale")))
    assert s["missing"] == ["VIX"] and "vix" not in s["components"]
