"""1W / 1M change in EUR split into price change (trading currency) and currency effect;
ETFs: currency effect estimated from the currencies of their holdings (fx_effect.py)."""
import json
import re
import shutil
import subprocess
from datetime import date, timedelta

import pytest

import price_digest
from conftest import ROOT
from pmlib import fx_effect, performance
from pmlib.performance import compute_changes, months_back
from pmlib.public_data import portfolio_fx_split, public_snapshot

TODAY = date(2026, 12, 15)
REF_1W, REF_1M = date(2026, 12, 8), date(2026, 11, 15)


def test_usd_stock_split_into_price_and_currency():
    closes = {REF_1W: 100.0, REF_1M: 80.0}
    fx = {"USD": {REF_1W: 0.90, REF_1M: 0.95}}
    ch = compute_changes(110 * 0.95, closes, "USD", fx, TODAY, price_native_now=110.0)
    assert ch["chg_1w_pct"] == 16.11 and ch["local_1w_pct"] == 10.0 and ch["fx_1w_pct"] == 5.56
    assert ch["local_1m_pct"] == 37.5 and ch["fx_1m_pct"] == 0.0
    # (1 + chg) = (1 + local) x (1 + fx)
    assert (1 + ch["chg_1w_pct"] / 100) == pytest.approx((1.10) * (1 + ch["fx_1w_pct"] / 100), abs=1e-4)


def test_eur_stock_has_no_currency_effect_and_pence_stay_pence():
    ch = compute_changes(105.0, {REF_1W: 100.0, REF_1M: 100.0}, "EUR", {}, TODAY, price_native_now=105.0)
    assert ch["local_1w_pct"] == ch["chg_1w_pct"] == 5.0 and ch["fx_1w_pct"] == 0.0
    fx = {"GBP": {REF_1W: 1.20, REF_1M: 1.20}}
    ch = compute_changes(690 / 100 * 1.20, {REF_1W: 600.0, REF_1M: 600.0}, "GBX", fx, TODAY,
                         price_native_now=690.0)
    assert ch["local_1w_pct"] == 15.0 and ch["fx_1w_pct"] == 0.0


def test_without_native_price_only_the_eur_change_as_before():
    ch = compute_changes(110.0, {REF_1W: 100.0, REF_1M: 100.0}, "EUR", {}, TODAY)
    assert set(ch) == {"chg_1w_pct", "chg_1m_pct"}                     # 6M / 12M (score) unchanged


def test_period_changes_pass_the_native_price(monkeypatch):
    monkeypatch.setattr(performance, "_daily_closes", lambda s, p="3mo": {REF_1W: 100.0, REF_1M: 100.0})
    monkeypatch.setattr(performance, "_fx_history", lambda c: {"USD": {REF_1W: 0.9, REF_1M: 0.9}})
    ch = performance.get_period_changes({"ticker": "MSFT", "price_eur": 99.0, "price_native": 110.0,
                                         "currency": "USD"}, TODAY)
    assert ch["local_1w_pct"] == 10.0 and ch["fx_1w_pct"] == 0.0


# -- ETF estimate ---------------------------------------------------------------------------
BD = {"currencies": {"USD": 60.0, "EUR": 30.0, "JPY": 5.0, "Cash & other": 4.6, "ZAR": 0.4}}
MOVES = {("USD", REF_1W): 0.02, ("JPY", REF_1W): -0.01, ("USD", REF_1M): -0.03, ("JPY", REF_1M): 0.0}


def test_etf_estimate_from_the_holdings_currencies():
    asked = []

    def move(ccy, ref, today):
        asked.append(ccy)
        return 0.0 if ccy == "EUR" else MOVES[(ccy, ref)]
    row = {"ticker": "SPYY.DE", "currency": "EUR", "breakdown": BD, "chg_1w_pct": 3.0, "chg_1m_pct": -2.0}
    out = fx_effect.etf_fx_split(row, TODAY, move=move)
    assert out["fx_1w_pct"] == round((0.6 * 0.02 + 0.05 * -0.01) * 100, 2) == 1.15
    assert out["fx_1m_pct"] == -1.8
    assert out["local_1w_pct"] == round((1.03 / 1.0115 - 1) * 100, 2)
    assert out["fx_estimated"] is True and out["fx_coverage_pct"] == 95.0
    assert "ZAR" not in asked and "Cash & other" not in asked             # < 0.5 % / not a currency


def test_unpriced_currency_lowers_the_coverage():
    out = fx_effect.etf_fx_split({"breakdown": BD, "chg_1w_pct": 1.0, "chg_1m_pct": 1.0}, TODAY,
                                 move=lambda c, r, t: None if c == "JPY" else 0.0)
    assert out["fx_coverage_pct"] == 90.0 and out["fx_1w_pct"] == 0.0


def test_coverage_is_the_lower_of_the_two_periods():
    # JPY priced for 1W but not for 1M (e.g. no FX close a month ago) -> 90 %, not 95 %
    out = fx_effect.etf_fx_split({"breakdown": BD, "chg_1w_pct": 1.0, "chg_1m_pct": 1.0}, TODAY,
                                 move=lambda c, r, t: None if (c == "JPY" and r == REF_1M) else 0.0)
    assert out["fx_coverage_pct"] == 90.0


def test_etf_without_currency_split_keeps_the_trading_currency_split():
    assert fx_effect.etf_fx_split({"breakdown": None}, TODAY) == {}
    assert fx_effect.etf_fx_split({"breakdown": {"sectors": {"X": 100}}}, TODAY) == {}


def test_currency_move_uses_the_latest_and_the_reference_close(monkeypatch):
    monkeypatch.setattr(fx_effect, "_fx_history",
                        lambda c: {c: {date(2026, 12, 5): 0.80, TODAY: 0.84}})
    assert fx_effect.currency_move("USD", REF_1W, TODAY) == pytest.approx(0.05)
    assert fx_effect.currency_move("EUR", REF_1W, TODAY) == 0.0
    monkeypatch.setattr(fx_effect, "_fx_history", lambda c: {c: {}})
    assert fx_effect.currency_move("TWD", REF_1W, TODAY) is None


def test_snapshot_etf_rows_get_the_estimate(monkeypatch):
    now = date.today()          # build_snapshot uses the real date; fixed dates here expired after 10 days
    monkeypatch.setattr(price_digest, "get_stock_data", lambda h, _="": {
        "ticker": h["ticker"], "name": h["name"], "price_eur": 10.0, "price_native": 10.0,
        "currency": "EUR", "change_pct": 0.0})
    monkeypatch.setattr(price_digest, "get_period_changes", lambda d: {
        "chg_1w_pct": 3.0, "chg_1m_pct": -2.0, "local_1w_pct": 3.0, "fx_1w_pct": 0.0,
        "local_1m_pct": -2.0, "fx_1m_pct": 0.0})
    monkeypatch.setattr(price_digest, "get_etf_holdings_with_meta",
                        lambda t: ([], {"source": "ssga", "as_of": "x", "full_list": True, "breakdown": BD}))
    monkeypatch.setattr(fx_effect, "_fx_history",
                        lambda c: {c: {months_back(now): 1.0, now - timedelta(days=7): 1.0, now: 1.02}})
    cfg = {"portfolio": {"stocks": [], "etfs": [{"ticker": "SPYY.DE", "name": "ACWI", "shares": 1}]}}
    row = price_digest.build_snapshot(cfg)["etfs"][0]
    assert row["fx_estimated"] and row["fx_1w_pct"] == 1.3                 # 65 % non-EUR x +2 %


# -- portfolio -------------------------------------------------------------------------------
def test_portfolio_split_is_exact():
    snap = {"stocks": [
        {"ticker": "A", "value_eur": 110.0, "chg_1w_pct": 10.0, "local_1w_pct": 10.0, "fx_1w_pct": 0.0},
        {"ticker": "B", "value_eur": 105.0, "chg_1w_pct": 5.0, "local_1w_pct": 0.0, "fx_1w_pct": 5.0},
        {"ticker": "W", "value_eur": 0, "chg_1w_pct": 50.0, "local_1w_pct": 50.0}],      # watchlist
        "etfs": []}
    sp = portfolio_fx_split(snap, "1w")
    # before 100 + 100; at old FX 110 + 100; now 215
    assert sp == {"local_pct": 5.0, "fx_pct": round((215 / 200 / 1.05 - 1) * 100, 2)}
    assert portfolio_fx_split({"stocks": [], "etfs": []}, "1m") == {"local_pct": None, "fx_pct": None}


def test_public_snapshot_carries_the_split():
    cfg = {"portfolio": {"stocks": [{"ticker": "A", "name": "A"}], "etfs": []}}
    snap = {"stocks": [{"ticker": "A", "value_eur": 110.0, "chg_1w_pct": 10.0, "local_1w_pct": 4.0,
                        "fx_1w_pct": 5.77}], "etfs": []}
    pf = public_snapshot(snap, cfg)["portfolio"]
    assert pf["w1_split"]["local_pct"] == 4.0 and pf["m1_split"]["local_pct"] is None


# -- dashboard -------------------------------------------------------------------------------
HTML = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")


def _node(expr):
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    fns = "\n".join(re.search(rf"{p}.*?\n\}};?\n", HTML, re.S).group(0) for p in (
        r"const pctCell = ", r"function fxTip\(r, k\) \{", r"const fxCell = ", r"function fxSplitLine\(pf\) \{"))
    pre = "const cc = p => p >= 0 ? 'up' : 'dn'; const fp = p => (p >= 0 ? '+' : '') + p.toFixed(2) + '%';\n"
    pre += re.search(r"const pctCell = .*\n", HTML).group(0)
    fns = fns.replace(re.search(r"const pctCell = .*\n", HTML).group(0), "")
    return subprocess.run([node, "-e", pre + fns + f"console.log({expr});"],
                          capture_output=True, text=True, check=True).stdout.strip()


def test_dashboard_tooltips_and_portfolio_line():
    stock = {"chg_1w_pct": 16.11, "local_1w_pct": 10.0, "fx_1w_pct": 5.56, "currency": "USD"}
    assert "Price +10.00% · currency +5.56% (USD vs EUR)" in _node(f"fxCell({json.dumps(stock)}, '1w')")
    etf = {"chg_1w_pct": 3.0, "local_1w_pct": 1.86, "fx_1w_pct": 1.15, "fx_estimated": True,
           "fx_coverage_pct": 95.0, "currency": "EUR"}
    assert "(estimated from the currencies of its holdings, 95% of the fund)" in \
        _node(f"fxTip({json.dumps(etf)}, '1w')")
    assert "title" not in _node("fxCell({chg_1w_pct: 1.0}, '1w')")             # no split: plain cell
    line = _node("fxSplitLine({w1_split: {local_pct: -1.9, fx_pct: -1.1}, m1_split: {local_pct: null}})")
    assert "1W: price" in line and "-1.90%" in line and "-1.10%" in line and "1M" not in line
