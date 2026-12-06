"""
performance.py -- 1-week and 1-month price change in EUR, for every stock and ETF;
6-month and 12-month change for single stocks (momentum part of the stock score).

Reference price = Yahoo's daily close on the last trading day ON OR BEFORE the reference
date (7 days ago / same day one month ago), converted to EUR with that DAY's exchange rate.
So the % includes the currency effect: what happened to money held in EUR.

"Now" is the snapshot's current price_eur (current rate). Closes are split-adjusted but not
dividend-adjusted (auto_adjust=False), so this is a price change, not a total return.

No data, or the last close before the reference date is more than MAX_GAP_DAYS older than
it (delisted / dead quote) -> None, shown as "-" instead of a wrong number.
"""

from datetime import date, timedelta
import calendar

import yfinance as yf

from .core import log

MAX_GAP_DAYS = 10

_fx_hist_cache: dict = {}        # currency -> {date: rate to EUR}, one download per run


def months_back(d: date, n: int = 1) -> date:
    """Same day n months earlier; 31 Mar -> 28/29 Feb."""
    y, m = d.year, d.month - n
    while m < 1:
        m += 12
        y -= 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def reference_dates(today: date, periods=("1w", "1m")) -> dict:
    refs = {"1w": today - timedelta(days=7), "1m": months_back(today, 1),
            "6m": months_back(today, 6), "12m": months_back(today, 12)}
    return {k: refs[k] for k in periods}


def close_on_or_before(closes: dict, target: date):
    """Close of the last trading day <= target, or None (no data / too old)."""
    days = [d for d in closes if d <= target]
    if not days:
        return None
    best = max(days)
    if (target - best).days > MAX_GAP_DAYS:
        return None
    return closes[best]


def fx_rate_on(currency: str, day: date, fx_hist: dict):
    """EUR per 1 unit of `currency` on `day` (GBX = pence)."""
    ccy = (currency or "EUR").upper()
    if ccy == "EUR":
        return 1.0
    if ccy == "GBX":
        gbp = fx_rate_on("GBP", day, fx_hist)
        return gbp / 100.0 if gbp else None
    return close_on_or_before(fx_hist.get(ccy) or {}, day)


def compute_changes(price_eur_now, closes: dict, currency: str, fx_hist: dict,
                    today: date, periods=("1w", "1m")) -> dict:
    out = {"chg_" + k + "_pct": None for k in periods}
    if not price_eur_now:
        return out
    for key, ref in reference_dates(today, periods).items():
        close = close_on_or_before(closes, ref)
        rate  = fx_rate_on(currency, ref, fx_hist)
        if close and rate:
            ref_eur = close * rate
            out["chg_" + key + "_pct"] = round((price_eur_now - ref_eur) / ref_eur * 100, 2)
    return out


def _daily_closes(symbol: str, period: str = "3mo") -> dict:
    hist = yf.Ticker(symbol).history(period=period, interval="1d", auto_adjust=False)
    if hist is None or hist.empty:
        return {}
    return {idx.date(): float(v) for idx, v in hist["Close"].items() if v == v and v > 0}


def _fx_history(currency: str) -> dict:
    ccy = (currency or "EUR").upper()
    if ccy == "GBX":
        ccy = "GBP"                      # pence: GBP rate, divided by 100 in fx_rate_on()
    if ccy == "EUR":
        return {}
    if ccy not in _fx_hist_cache:
        pair = "GBPEUR=X" if ccy == "GBP" else ccy + "EUR=X"
        try:
            _fx_hist_cache[ccy] = _daily_closes(pair, "2y")      # covers 12-month refs too
        except Exception as e:
            log.warning("  FX history failed for " + pair + ": " + str(e))
            _fx_hist_cache[ccy] = {}
    return {ccy: _fx_hist_cache[ccy]}


def get_period_changes(data: dict, today: date = None) -> dict:
    """{"chg_1w_pct": .., "chg_1m_pct": ..} for one snapshot entry; None values on any problem."""
    empty = {"chg_1w_pct": None, "chg_1m_pct": None}
    if data.get("error") or not data.get("price_eur") or data.get("stale"):
        return empty
    try:
        closes   = _daily_closes(data["ticker"])
        currency = data.get("currency") or "EUR"
        return compute_changes(data["price_eur"], closes, currency, _fx_history(currency),
                               today or date.today())
    except Exception as e:
        log.warning("  1W/1M change failed for " + str(data.get("ticker")) + ": " + str(e))
        return empty


def get_long_changes(data: dict, today: date = None) -> dict:
    """{"chg_6m_pct": .., "chg_12m_pct": ..} in EUR for one stock; None values on any problem."""
    periods = ("6m", "12m")
    empty = {"chg_" + k + "_pct": None for k in periods}
    if data.get("error") or not data.get("price_eur") or data.get("stale"):
        return empty
    try:
        closes   = _daily_closes(data["ticker"], "2y")
        currency = data.get("currency") or "EUR"
        return compute_changes(data["price_eur"], closes, currency, _fx_history(currency),
                               today or date.today(), periods)
    except Exception as e:
        log.warning("  6M/12M change failed for " + str(data.get("ticker")) + ": " + str(e))
        return empty
