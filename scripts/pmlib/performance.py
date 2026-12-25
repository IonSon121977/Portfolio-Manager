"""
performance.py -- 1-week and 1-month price change in EUR, for every stock and ETF;
6-month and 12-month change for single stocks (momentum part of the stock score).

Reference price = Yahoo's daily close on the last trading day ON OR BEFORE the reference
date (7 days ago / same day one month ago), converted to EUR with that DAY's exchange rate.
So the % includes the currency effect: what happened to money held in EUR.
1W / 1M are also split (with the native price): local_*_pct = change in the trading currency,
fx_*_pct = currency effect; (1 + chg) = (1 + local) x (1 + fx). For ETFs the effect of the
currencies of their holdings is estimated in fx_effect.py.

Day = change since the previous close, also in EUR (day_change).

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
                    today: date, periods=("1w", "1m"), price_native_now=None) -> dict:
    split = price_native_now is not None
    out = {"chg_" + k + "_pct": None for k in periods}
    if split:
        out.update({p + k + "_pct": None for k in periods for p in ("local_", "fx_")})
    if not price_eur_now:
        return out
    for key, ref in reference_dates(today, periods).items():
        close = close_on_or_before(closes, ref)
        rate  = fx_rate_on(currency, ref, fx_hist)
        if close and rate:
            ref_eur = close * rate
            chg = (price_eur_now - ref_eur) / ref_eur
            out["chg_" + key + "_pct"] = round(chg * 100, 2)
            if split and price_native_now:
                local = price_native_now / close - 1                  # same unit (GBX: pence)
                out["local_" + key + "_pct"] = round(local * 100, 2)
                out["fx_" + key + "_pct"] = round(((1 + chg) / (1 + local) - 1) * 100, 2)
    return out


def day_change(change_pct, closes: dict, currency: str, fx_hist: dict, today: date) -> dict:
    """
    Change since the previous close in EUR: the price change in the trading currency (change_pct,
    from the quote) times the currency's move since that day.
    {"chg_day_pct": .., "fx_day_pct": ..}, None values when the exchange rate is not known.
    """
    out = {"chg_day_pct": None, "fx_day_pct": None}
    days = sorted(d for d in closes if d <= today)
    if change_pct is None:
        return out
    if (currency or "EUR").upper() == "EUR":
        return {"chg_day_pct": round(change_pct, 2), "fx_day_pct": 0.0}
    if len(days) < 2:
        return out
    then, now = fx_rate_on(currency, days[-2], fx_hist), fx_rate_on(currency, today, fx_hist)
    if then and now:
        fx = now / then - 1
        out["fx_day_pct"]  = round(fx * 100, 2)
        out["chg_day_pct"] = round(((1 + change_pct / 100) * (1 + fx) - 1) * 100, 2)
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
    """{"chg_1w_pct", "chg_1m_pct", "local_1w_pct", "fx_1w_pct", ...} for one snapshot entry;
    None values on any problem."""
    empty = {p + k + "_pct": None for k in ("1w", "1m") for p in ("chg_", "local_", "fx_")}
    empty.update(chg_day_pct=None, fx_day_pct=None)
    if data.get("error") or not data.get("price_eur") or data.get("stale"):
        return empty
    try:
        closes   = _daily_closes(data["ticker"])
        currency = data.get("currency") or "EUR"
        fx_hist, today = _fx_history(currency), today or date.today()
        out = compute_changes(data["price_eur"], closes, currency, fx_hist, today,
                              price_native_now=data.get("price_native"))
        out.update(day_change(data.get("change_pct"), closes, currency, fx_hist, today))
        return out
    except Exception as e:
        log.warning("  1W/1M change failed for " + str(data.get("ticker")) + ": " + str(e))
        return empty


def get_long_changes(data: dict, today: date = None) -> dict:
    """{"chg_6m_pct": .., "chg_12m_pct": .., "chg_day_pct": ..} in EUR for one stock; None values on any problem."""
    periods = ("6m", "12m")
    empty = {"chg_" + k + "_pct": None for k in periods}
    empty.update(chg_day_pct=None, fx_day_pct=None)
    if data.get("error") or not data.get("price_eur") or data.get("stale"):
        return empty
    try:
        closes   = _daily_closes(data["ticker"], "2y")
        currency = data.get("currency") or "EUR"
        fx_hist, today = _fx_history(currency), today or date.today()
        out = compute_changes(data["price_eur"], closes, currency, fx_hist, today, periods)
        out.update(day_change(data.get("change_pct"), closes, currency, fx_hist, today))
        return out
    except Exception as e:
        log.warning("  6M/12M change failed for " + str(data.get("ticker")) + ": " + str(e))
        return empty
