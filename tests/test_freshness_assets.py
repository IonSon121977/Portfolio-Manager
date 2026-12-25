from datetime import date

import pytest

from pmlib import freshness
from pmlib.assets import asset_kind, etf_tickers_from_config, has_analyst_coverage

TODAY = date(2026, 12, 3)


# ── freshness ───────────────────────────────────────────────────────────────
def test_classify_freshness():
    assert freshness.classify_freshness(None, TODAY)[0] is True                 # no history at all
    assert freshness.classify_freshness(date(2026, 12, 2), TODAY) == (False, "")
    assert freshness.classify_freshness(date(2026, 11, 30), TODAY)[0] is False  # weekend / holiday
    stale, reason = freshness.classify_freshness(date(2026, 10, 1), TODAY)
    assert stale and "2026-10-01" in reason


def test_nonzero_change_costs_no_extra_request(monkeypatch):
    monkeypatch.setattr(freshness, "last_bar_date", lambda t: pytest.fail("should not be called"))
    out = {}
    freshness.check_quote(out, "MSFT", 1.23, TODAY)
    assert out == {}


def test_zero_change_without_history_is_marked_stale(monkeypatch):
    """The SMSN.L case: price == previous close and yfinance has no price history."""
    monkeypatch.setattr(freshness, "last_bar_date", lambda t: None)
    out = {}
    freshness.check_quote(out, "SMSN.L", 0.0, TODAY)
    assert out["stale"] is True and "no price history" in out["stale_reason"]


def test_zero_change_with_recent_history_is_genuine(monkeypatch):
    monkeypatch.setattr(freshness, "last_bar_date", lambda t: date(2026, 12, 3))
    out = {}
    freshness.check_quote(out, "BTC-USD", 0.0, TODAY)
    assert out == {}


def test_failed_check_does_not_accuse(monkeypatch):
    def boom(t):
        raise RuntimeError("network")
    monkeypatch.setattr(freshness, "last_bar_date", boom)
    out = {}
    freshness.check_quote(out, "X", 0.0, TODAY)
    assert out == {}


def test_get_stock_data_flags_a_dead_ticker(monkeypatch):
    from pmlib import prices

    class T:                                 # no history at all, only a leftover quote
        history_metadata = {}

        def __init__(self, s):
            self.info = {"regularMarketPrice": 1085.61, "previousClose": 1085.61, "currency": "EUR"}

        def history(self, **k): return None

    monkeypatch.setattr(prices.yf, "Ticker", T)
    monkeypatch.setattr(freshness, "last_bar_date", lambda t: None)
    out = prices.get_stock_data({"ticker": "SMSN.L", "name": "Samsung"})
    assert out["stale"] is True and out["change_pct"] == 0.0 and "error" not in out


# ── asset kinds ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("ticker,kind", [
    ("MSFT", "stock"), ("ENR.DE", "stock"), ("BA.L", "stock"), ("BRK-B", "stock"),
    ("BTC-USD", "crypto"), ("ETH-EUR", "crypto"),
    ("GC=F", "commodity"), ("SI=F", "commodity"), ("EURUSD=X", "commodity"),
    ("^GSPC", "index"),
])
def test_asset_kind(ticker, kind):
    assert asset_kind(ticker) == kind


def test_etfs_come_from_the_config_and_have_no_analyst_coverage():
    cfg = {"portfolio": {"stocks": [], "etfs": [{"ticker": "EUNK.DE"}, {"ticker": ""}]}}
    etfs = etf_tickers_from_config(cfg)
    assert etfs == ["EUNK.DE"]
    assert asset_kind("eunk.de", etfs) == "etf"
    assert has_analyst_coverage("stock") and not any(
        has_analyst_coverage(k) for k in ("etf", "crypto", "commodity", "index"))
