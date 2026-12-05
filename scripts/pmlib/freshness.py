"""
freshness.py -- is a quote real or a leftover?

yfinance can return a price with previous_close == price (shown as "+0.00%") even when the
ticker has no recent trades or no price history at all (wrong symbol, delisted). That used to
be reported as a normal "OK" line. We only double-check when the change is exactly 0, so
normal tickers cost no extra request.
"""

from datetime import date

import yfinance as yf

from .core import log

MAX_AGE_DAYS = 5      # weekend + a public holiday still passes; longer means stale


def classify_freshness(last_bar, today: date, max_age_days: int = MAX_AGE_DAYS) -> tuple:
    """
    last_bar: date of the newest price bar, or None if the history is empty.
    -> (is_stale, reason)
    """
    if last_bar is None:
        return True, "no price history (wrong ticker or delisted?)"
    age = (today - last_bar).days
    if age > max_age_days:
        return True, f"last price from {last_bar.isoformat()} ({age} days old)"
    return False, ""


def last_bar_date(ticker: str):
    """Date of the newest daily bar, None if empty. Raises on network errors."""
    hist = yf.Ticker(ticker).history(period="10d")
    if hist is None or hist.empty:
        return None
    idx = hist.index[-1]
    return idx.date() if hasattr(idx, "date") else None


def check_quote(out: dict, ticker: str, change_pct: float, today: date = None) -> None:
    """Mark `out` as stale (in place) when a 0.00% quote cannot be backed by recent history."""
    if change_pct != 0:
        return
    today = today or date.today()
    try:
        stale, reason = classify_freshness(last_bar_date(ticker), today)
    except Exception as e:                      # cannot verify -> do not accuse
        log.warning(f"    freshness check failed for {ticker}: {e}")
        return
    if stale:
        out["stale"] = True
        out["stale_reason"] = reason
