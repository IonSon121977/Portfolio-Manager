"""End-to-end runs of the two scheduled scripts with all network access replaced by fakes."""
import json
from datetime import datetime

import pytest

import intelligence
import price_digest
from pmlib import health

CFG = {
    "portfolio": {
        "stocks": [{"ticker": "NVDA", "name": "Nvidia", "shares": 2},
                   {"ticker": "ENR.DE", "name": "Siemens Energy", "shares": 1},
                   {"ticker": "BTC-USD", "name": "Bitcoin", "shares": 1},
                   {"ticker": "GC=F", "name": "Gold", "shares": 1}],
        "etfs": [{"ticker": "SEMI.AS", "name": "Semis", "shares": 10}],
    },
    "alerts": {"email_enabled": False},
}


# ── intelligence.py ─────────────────────────────────────────────────────────
@pytest.fixture
def intel_env(tmp_path, monkeypatch):
    calls = {"upgrades": [], "consensus": [], "news": [], "mail": [], "alerts": []}
    today = datetime.utcnow().strftime("%Y-%m-%d")

    def upgrades(ticker, days_back=7):
        calls["upgrades"].append(ticker)
        return [{"date": today, "firm": "Acme", "from_grade": "Hold", "to_grade": "Buy",
                 "action": "up", "source": "broker"}]

    monkeypatch.setattr(intelligence, "INTEL_F", tmp_path / "intelligence.json")
    monkeypatch.setattr(intelligence, "load_config", lambda: CFG)
    monkeypatch.setattr(intelligence, "get_analyst_upgrades", upgrades)
    monkeypatch.setattr(intelligence, "get_analyst_consensus",
                        lambda t: calls["consensus"].append(t) or {"latest": {"grade": "Buy"}, "trend": "stable"})
    monkeypatch.setattr(intelligence, "get_company_news",
                        lambda t, **k: calls["news"].append(t) or [])
    monkeypatch.setattr(intelligence, "send_email", lambda s, h, c: calls["mail"].append(s))
    monkeypatch.setattr(intelligence, "append_alert", lambda *a: calls["alerts"].append(a))
    monkeypatch.setattr(intelligence, "update_health", lambda *a, **k: calls.setdefault("health", a))
    return calls, tmp_path / "intelligence.json"


def test_intelligence_only_asks_for_ratings_where_they_exist(intel_env):
    calls, out = intel_env
    intelligence.main()
    assert calls["upgrades"] == ["NVDA", "ENR.DE"]          # no BTC-USD, GC=F or the ETF
    assert calls["consensus"] == ["NVDA", "ENR.DE"]
    assert calls["news"] == ["NVDA", "ENR.DE", "BTC-USD", "GC=F", "SEMI.AS"]   # news for everything
    data = json.loads(out.read_text())
    assert [h["ticker"] for h in data["holdings"]] == ["NVDA", "ENR.DE", "BTC-USD", "GC=F", "SEMI.AS"]
    skipped = [h for h in data["holdings"] if h["ticker"] in ("BTC-USD", "GC=F", "SEMI.AS")]
    assert all(h["new_ratings"] == [] and h["consensus"] == {} for h in skipped)


def test_intelligence_alerts_once_and_then_stays_quiet(intel_env):
    calls, out = intel_env
    intelligence.main()
    first = list(calls["mail"])
    assert first and all(s.startswith("[RATING]") for s in first)
    calls["mail"].clear()
    intelligence.main()                                     # same Yahoo data again
    assert calls["mail"] == []
    ratings = json.loads(out.read_text())["holdings"][0]["ratings"]
    assert len(ratings) == 1                                # no duplicate rows piling up


def test_intelligence_reports_health(intel_env):
    calls, _ = intel_env
    intelligence.main()
    assert calls["health"][0] == "intelligence"


# ── price_digest.py ─────────────────────────────────────────────────────────
def test_snapshot_marks_stale_quotes_and_keeps_etf_source(monkeypatch, caplog):
    def stock(holding, _=""):
        d = {"ticker": holding["ticker"], "name": holding["name"], "price_eur": 100.0, "change_pct": 1.0}
        if holding["ticker"] == "GC=F":
            d.update(change_pct=0.0, stale=True, stale_reason="no price history")
        return d
    monkeypatch.setattr(price_digest, "get_stock_data", stock)
    monkeypatch.setattr(price_digest, "get_period_changes", lambda d: {})       # no Yahoo in tests
    monkeypatch.setattr(price_digest, "get_etf_holdings_with_meta",
                        lambda t: ([{"ticker": "NVDA", "name": "x", "weight_pct": 7.0}],
                                   {"source": "yfinance", "as_of": "2026-12-03", "full_list": False}))
    with caplog.at_level("INFO"):
        snap = price_digest.build_snapshot(CFG)
    text = caplog.text
    assert "STALE" in text and "no price history" in text
    assert next(e for e in snap["etfs"])["holdings_meta"]["source"] == "yfinance"
    keys = {i["key"] for i in health.snapshot_issues(snap)}
    assert keys == {"price-stale:GC=F", "etf-fallback:SEMI.AS"}


def test_stale_quotes_never_trigger_movement_alerts(monkeypatch):
    sent = []
    monkeypatch.setattr(price_digest, "send_email", lambda *a: sent.append(a))
    monkeypatch.setattr(price_digest, "append_alert", lambda *a: sent.append(a))
    monkeypatch.setattr(price_digest, "save_config", lambda c: None)
    cfg = {"alerts": {"movement_threshold_pct": 3.0}, "last_prices": {"GC=F": 100.0},
           "morning_prices": {"GC=F": 100.0}}
    snap = {"stocks": [{"ticker": "GC=F", "price_eur": 120.0, "stale": True, "name": "Gold"}], "etfs": []}
    assert price_digest.check_movements(snap, cfg) == 0 and sent == []
