"""QVM stock score (pmlib/scores.py) - real Yahoo rows of 6 Dec 2026 + synthetic edge cases."""
import json
from datetime import date

import pytest

from conftest import FIXTURES, ROOT
from pmlib.performance import compute_changes
from pmlib.scores import calc_score

REAL = {h["ticker"]: h for h in
        json.loads((FIXTURES / "fundamentals_sample.json").read_text())["holdings"]}


def item(score, label):
    return next(i for p in score["items"].values() for i in p if i["label"] == label)


def stock(**kw):
    """A complete, plausible stock; override fields per test."""
    base = {"ticker": "X", "sector": "Technology", "currency": "USD", "financial_currency": "USD",
            "price_eur": 100.0, "52w_low": 50.0, "52w_high": 150.0,
            "roe": 0.20, "profit_margin": 0.15, "gross_margin": 0.50, "revenue_growth": 0.12,
            "debt_to_equity": 50.0, "current_ratio": 1.8, "quick_ratio": 1.2,
            "pb_ratio": 3.0, "pe_ratio": 20.0, "ps_ratio": 3.0,
            "free_cashflow": 4e9, "market_cap": 1e11,
            "chg_12m_pct": 15.0, "chg_6m_pct": 6.0, "analyst_upside_pct": 10.0}
    base.update(kw)
    return base


# ── A: debt / equity is a percentage on Yahoo ───────────────────────────────
def test_real_msft_debt_equity_read_as_percent():
    s = calc_score(REAL["MSFT"])                       # Yahoo: 28.5 = D/E 0.285
    de = item(s, "Debt/Equity")
    assert de["value"] == 0.28 and de["points"] == 15 and "Very low" in de["reason"]


@pytest.mark.parametrize("yahoo, pts", [(25, 15), (50, 12), (100, 8), (200, 4), (400, 0)])
def test_debt_equity_bands(yahoo, pts):
    assert item(calc_score(stock(debt_to_equity=yahoo)), "Debt/Equity")["points"] == pts


# ── B: implausible values are left out and reported ─────────────────────────
def test_real_smsn_implausible_values_left_out_with_warnings():
    s = calc_score(dict(REAL["SMSN.L"], financial_currency="KRW"))
    assert item(s, "FCF Yield")["status"] == "implausible" and item(s, "FCF Yield")["points"] is None
    assert item(s, "P/S Ratio")["status"] == "implausible"
    assert any("FCF Yield" in w for w in s["warnings"])
    assert any("Quoted in USD, company reports in KRW" in w for w in s["warnings"])


def test_real_asml_price_to_book_1136_is_implausible():
    s = calc_score(REAL["ASML"])
    assert item(s, "P/B Ratio")["status"] == "implausible" and s["value"] is not None


def test_currency_warning_only_on_a_real_mismatch():
    assert calc_score(stock(currency="GBX", financial_currency="GBP"))["warnings"] == []
    assert calc_score(stock(financial_currency=""))["warnings"] == []      # unknown: no claim
    assert calc_score(stock(financial_currency="EUR"))["warnings"]


# ── C: missing data is not counted as 0 ─────────────────────────────────────
def test_real_anet_missing_debt_is_left_out_not_zero():
    s = calc_score(REAL["ANET"])
    assert item(s, "Debt/Equity")["status"] == "missing"
    full = calc_score(dict(REAL["ANET"], debt_to_equity=0.0))           # no debt at all
    assert s["quality"] == 100 and full["quality"] == 100               # 85/85 and 100/100
    assert s["coverage"]["used"] == full["coverage"]["used"] - 1


def test_pillar_needs_half_its_weight_and_total_needs_two_pillars():
    thin = stock(pb_ratio=None, pe_ratio=None, free_cashflow=None)     # value: only P/S (10 of 100)
    s = calc_score(thin)
    assert s["value"] is None and s["quality"] is not None and s["total"] is not None
    none = stock(pb_ratio=None, pe_ratio=None, free_cashflow=None, chg_12m_pct=None, chg_6m_pct=None)
    assert calc_score(none)["momentum"] is None and calc_score(none)["total"] is None


def test_total_rescales_weights_when_a_pillar_is_missing():
    s = calc_score(stock(chg_12m_pct=None, chg_6m_pct=None))           # momentum: only 52W (20 of 100)
    assert s["momentum"] is None
    assert s["total"] == round((0.40 * s["quality"] + 0.35 * s["value"]) / 0.75)


def test_nan_and_text_values_count_as_missing():
    s = calc_score(stock(roe=float("nan"), pe_ratio="n/a"))
    assert item(s, "ROE")["status"] == "missing" and item(s, "P/E Ratio")["status"] == "missing"


# ── E: banks / insurers ─────────────────────────────────────────────────────
def test_real_allianz_balance_sheet_metrics_are_not_applicable():
    s = calc_score(REAL["ALV.DE"])                     # current ratio 173 on Yahoo
    for label in ("Debt/Equity", "Current Ratio", "Gross Margin"):
        assert item(s, label)["status"] == "n/a" and item(s, label)["points"] is None
    assert s["coverage"]["of"] == 10 and s["quality"] is not None


# ── F: momentum = price change, analyst upside only shown ───────────────────
@pytest.mark.parametrize("c12, c6, pts", [(60, 30, 80), (30, 15, 64), (12, 6, 48), (5, 2, 32),
                                          (-5, -5, 16), (-20, -20, 0)])
def test_momentum_bands(c12, c6, pts):
    s = calc_score(stock(chg_12m_pct=c12, chg_6m_pct=c6))
    assert item(s, "12M Change")["points"] + item(s, "6M Change")["points"] == pts


def test_52w_position_band_and_analyst_upside_has_no_points():
    s = calc_score(stock())                                             # price in the middle: 50 %
    assert item(s, "52W Position")["value"] == 50 and item(s, "52W Position")["points"] == 12
    up = item(s, "Analyst Upside %")
    assert up["status"] == "info" and up["points"] is None and up["max"] == 0
    assert calc_score(stock(analyst_upside_pct=150.0))["total"] == s["total"]


def test_real_orcl_upside_142_does_not_lift_the_score():
    a = calc_score(REAL["ORCL"])
    b = calc_score(dict(REAL["ORCL"], analyst_upside_pct=0.0))
    assert (a["total"], a["quality"], a["value"], a["momentum"]) == \
           (b["total"], b["quality"], b["value"], b["momentum"])
    assert item(a, "Analyst Upside %")["value"] == 142.19


def test_six_and_twelve_month_change_in_eur_with_that_days_fx():
    closes = {date(2025, 12, 5): 100.0, date(2026, 6, 5): 120.0}        # USD
    fx = {"USD": {date(2025, 12, 5): 0.90, date(2026, 6, 5): 0.80}}     # EUR per USD
    out = compute_changes(110.0, closes, "USD", fx, date(2026, 12, 6), ("6m", "12m"))
    assert out == {"chg_6m_pct": round((110 - 96) / 96 * 100, 2),
                   "chg_12m_pct": round((110 - 90) / 90 * 100, 2)}


# ── other rules ─────────────────────────────────────────────────────────────
def test_loss_maker_pe_gets_zero_points_not_left_out():
    p = item(calc_score(stock(pe_ratio=-12.0)), "P/E Ratio")
    assert p["status"] == "ok" and p["points"] == 0 and "loss" in p["reason"]


def test_reference_stock_total():
    s = calc_score(stock())
    # Q: ROE 18 + PM 14 + GM 12 + RG 11 + DE 12 + CR 8 = 75/100; V: PB 14 + PE 18 + FCF 14 + PS 6 = 52
    # M: 12M 30 + 6M 18 + 52W 12 = 60 -> 0.40*75 + 0.35*52 + 0.25*60 = 63.2
    assert (s["quality"], s["value"], s["momentum"], s["total"]) == (75, 52, 60, 63)
    assert s["coverage"] == {"used": 13, "of": 13} and s["warnings"] == []


# ── G: computed by the Fundamentals job; the dashboard only displays it ─────
def test_fundamentals_job_scores_stocks_but_not_etfs(tmp_path, monkeypatch):
    import fundamentals
    cfg = {"portfolio": {"stocks": [{"ticker": "MSFT", "name": "Microsoft"}],
                         "etfs": [{"ticker": "SPYY.DE", "name": "ACWI"}]}}
    monkeypatch.setattr(fundamentals, "FUNDAMENTALS_F", tmp_path / "f.json")
    monkeypatch.setattr(fundamentals, "load_config", lambda: cfg)
    monkeypatch.setattr(fundamentals, "fetch_fundamentals",
                        lambda h, kind="stock": dict(REAL["MSFT"], ticker=h["ticker"]))
    monkeypatch.setattr(fundamentals, "get_long_changes",
                        lambda d: {"chg_6m_pct": 5.0, "chg_12m_pct": 20.0})
    fundamentals.main()
    rows = {h["ticker"]: h for h in json.loads((tmp_path / "f.json").read_text())["holdings"]}
    assert rows["MSFT"]["score"]["total"] is not None and rows["MSFT"]["chg_12m_pct"] == 20.0
    assert "score" not in rows["SPYY.DE"]


def test_dashboard_has_no_score_formula_of_its_own():
    html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
    assert "function calcScore" not in html
    assert "h.score.total" in html and "h.score" in html
    # Yahoo's dividendYield is already a percentage: must not be multiplied by 100 again
    assert "dividend_yield * 100" not in html and "dividend_yield||0)*100" not in html



def test_forward_pe_is_labelled_in_the_breakdown():
    fwd = calc_score(stock(pe_ratio=32.7, pe_source="forward"))             # INTC-like
    pe = item(fwd, "P/E Ratio (forward)")
    assert pe["points"] == 10 and "forward P/E" in pe["reason"]
    for src in ("trailing", "", None):
        assert item(calc_score(stock(pe_source=src)), "P/E Ratio")["reason"] == "P/E 18-25"
    assert item(calc_score(stock(pe_ratio=None, pe_source="forward")), "P/E Ratio")["status"] == "missing"


def test_fundamentals_records_which_pe_yahoo_gave(monkeypatch):
    import fundamentals

    class Info:
        history_metadata = {"currency": "EUR"}

        def history(self, **k):
            import pandas as pd
            return pd.DataFrame({"Close": [10.0, 10.0]})

        def __init__(self, info):
            self.info = info

        def __getattr__(self, name):          # earnings / financials / insider calls: no data
            raise AttributeError(name)
    for info, pe, src in (({"trailingPE": 15.0, "forwardPE": 12.0}, 15.0, "trailing"),
                          ({"forwardPE": 30.0}, 30.0, "forward"), ({}, None, "")):
        monkeypatch.setattr(fundamentals.yf, "Ticker", lambda t, i=info: Info(i))
        out = fundamentals.fetch_fundamentals({"ticker": "X", "name": "X"}, "stock")
        assert (out.get("pe_ratio"), out.get("pe_source")) == (pe, src), info
