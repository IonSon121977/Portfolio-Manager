"""Consensus grade-change alerts: pure logic + an end-to-end intelligence.py run with fakes."""
import pytest

import intelligence
from pmlib.consensus_alerts import grade_of, grade_change, change_message, consensus_change_html


def cons(grade, sb=0, b=0, h=0, s=0, ss=0):
    return {"latest": {"grade": grade, "strongBuy": sb, "buy": b, "hold": h,
                       "sell": s, "strongSell": ss, "period": "2026-12"}}


# ── pure logic ──────────────────────────────────────────────────────────────
def test_grade_of_handles_missing_data():
    assert grade_of(None) == "" and grade_of({}) == "" and grade_of({"latest": {}}) == ""
    assert grade_of(cons("Hold")) == "Hold"


def test_no_alert_without_a_previous_grade_or_without_a_change():
    assert grade_change("MSFT", "Microsoft", "", cons("Buy")) == {}        # first run
    assert grade_change("MSFT", "Microsoft", "Buy", cons("Buy")) == {}     # unchanged
    assert grade_change("MSFT", "Microsoft", "Buy", {}) == {}              # fetch returned nothing


def test_downgrade_and_upgrade_are_detected_with_counts():
    c = grade_change("NVDA", "Nvidia", "Buy", cons("Hold", sb=2, b=8, h=9, s=1))
    assert c["from_grade"] == "Buy" and c["to_grade"] == "Hold" and c["direction"] == "down"
    assert c["counts"] == "10 Buy · 9 Hold · 1 Sell (20 analysts)"
    assert change_message(c) == "Consensus Buy -> Hold | 10 Buy · 9 Hold · 1 Sell (20 analysts)"
    assert grade_change("INTC", "Intel", "Sell", cons("Hold", h=5))["direction"] == "up"
    assert grade_change("INTC", "Intel", "Hold", cons("Buy", b=9))["direction"] == "up"


def test_email_lists_every_change():
    changes = [grade_change("NVDA", "Nvidia", "Buy", cons("Hold", h=3)),
               grade_change("ENR.DE", "Siemens Energy", "Hold", cons("Buy", b=7))]
    html = consensus_change_html(changes)
    assert "NVDA" in html and "ENR.DE" in html and "DOWNGRADE" in html and "UPGRADE" in html


# ── intelligence.py end to end ──────────────────────────────────────────────
CFG = {
    "portfolio": {
        "stocks": [{"ticker": "NVDA", "name": "Nvidia", "shares": 0},          # watchlist
                   {"ticker": "ENR.DE", "name": "Siemens Energy", "shares": 1},
                   {"ticker": "BTC-USD", "name": "Bitcoin", "shares": 0}],
        "etfs": [{"ticker": "SEMI.AS", "name": "Semis", "shares": 10}],
    },
    "alerts": {"email_enabled": False},
}


@pytest.fixture
def run(tmp_path, monkeypatch):
    state = {"grades": {}, "mail": [], "alerts": []}
    monkeypatch.setattr(intelligence, "INTEL_F", tmp_path / "intelligence.json")
    monkeypatch.setattr(intelligence, "load_config", lambda: CFG)
    monkeypatch.setattr(intelligence, "get_analyst_upgrades", lambda t, days_back=7: [])   # stale feed
    monkeypatch.setattr(intelligence, "get_analyst_consensus",
                        lambda t: cons(state["grades"][t], b=5) if t in state["grades"] else {})
    monkeypatch.setattr(intelligence, "get_company_news", lambda t, **k: [])
    monkeypatch.setattr(intelligence, "send_email", lambda s, h, c: state["mail"].append(s))
    monkeypatch.setattr(intelligence, "append_alert", lambda *a: state["alerts"].append(a))
    monkeypatch.setattr(intelligence, "update_health", lambda *a, **k: None)
    return state


def test_first_run_is_quiet_then_one_email_for_all_changes(run):
    run["grades"] = {"NVDA": "Buy", "ENR.DE": "Hold"}
    intelligence.main()
    assert run["mail"] == [] and run["alerts"] == []                       # nothing to compare yet

    run["grades"] = {"NVDA": "Hold", "ENR.DE": "Buy"}
    intelligence.main()
    assert len(run["mail"]) == 1                                           # ONE e-mail per run
    assert run["mail"][0].startswith("[CONSENSUS] 2 grade change(s)")
    assert {(a[0], a[1]) for a in run["alerts"]} == {("consensus_change", "NVDA"),
                                                    ("consensus_change", "ENR.DE")}

    run["mail"].clear(); run["alerts"].clear()
    intelligence.main()                                                    # same grades again
    assert run["mail"] == [] and run["alerts"] == []


def test_failed_fetch_keeps_old_grade_and_does_not_alert(run):
    run["grades"] = {"NVDA": "Buy"}
    intelligence.main()
    run["grades"] = {}                                                     # Yahoo returns nothing
    intelligence.main()
    run["grades"] = {"NVDA": "Buy"}                                        # back, unchanged
    intelligence.main()
    assert run["mail"] == []


def test_broker_feed_is_still_queried(run, monkeypatch):
    asked = []
    monkeypatch.setattr(intelligence, "get_analyst_upgrades",
                        lambda t, days_back=7: asked.append(t) or [])
    intelligence.main()
    assert asked == ["NVDA", "ENR.DE"]                                     # kept, in case Yahoo fixes it
