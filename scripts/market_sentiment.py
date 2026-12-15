#!/usr/bin/env python3
"""
market_sentiment.py - Composite market sentiment score (0-100, 50 = neutral).

Indicators (Dec 2026, owner's choice; weights fixed, add up to 100 %):
  VIX                          15 %  US fear gauge (level)
  VIX vs 3-month VIX (^VIX3M)  10 %  short-term stress (VIX above its 3-month version = stress)
  US high-yield credit spread  15 %  stress in the bond market (FRED series BAMLH0A0HYM2)
  S&P 500 vs 50-day average    25 %  US stocks (~60 % of the portfolio is North America)
  SOX vs 50-day average        10 %  semiconductors (Technology ~44 % of the portfolio)
  DAX vs 50-day average        15 %  European / German stocks (Germany ~14 %)
  EUR/USD vs 50-day average    10 %  currency trend (euro stronger = higher score)
An indicator without data is left out and the other weights are rescaled; fewer than
MIN_INDICATORS usable -> "Not available". Bands and weights are the project's own choices,
not a published model. One value per day is kept in market_sentiment_history.json.
Earlier versions: VSTOXX removed (Yahoo has no symbol), Euro Stoxx 50 replaced by DAX only,
EUR/USD one-day change replaced by its 50-day trend.
Saves to docs/data/market_sentiment.json
"""

import csv
import io
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent))
from shared import save_json, load_json, DATA_DIR, log

import yfinance as yf

SENTIMENT_F = DATA_DIR / "market_sentiment.json"
HISTORY_F   = DATA_DIR / "market_sentiment_history.json"
HISTORY_DAYS = 400
MA_DAYS      = 50          # the 50-day average needs 50 daily closes, otherwise no trend
FRED_SERIES  = "BAMLH0A0HYM2"     # ICE BofA US High Yield Index Option-Adjusted Spread, %
FRED_MAX_AGE = 10          # days; an older last value is treated as missing


# -- data -------------------------------------------------------------------------
def fetch_indicator(ticker: str, label: str, fallbacks: list = None) -> dict:
    """Price, previous close and 50-day average (only with 50 closes) for a Yahoo symbol."""
    last_err = None
    for t_sym in [ticker] + (fallbacks or []):
        try:
            hist = yf.Ticker(t_sym).history(period="6mo", interval="1d")
            if hist is None or hist.empty:
                raise ValueError("No price data for " + t_sym)
            closes = [float(v) for v in hist["Close"] if v == v and v > 0]
            if not closes:
                raise ValueError("No price data for " + t_sym)
            price = closes[-1]
            prev  = closes[-2] if len(closes) >= 2 else price
            ma50  = round(sum(closes[-MA_DAYS:]) / MA_DAYS, 4) if len(closes) >= MA_DAYS else None
            if t_sym != ticker:
                log.info("  " + label + " using fallback ticker " + t_sym)
            log.info("  " + label + " (" + t_sym + "): " + str(round(price, 4)) +
                     ("  MA50=" + str(ma50) if ma50 else "  (fewer than 50 closes: no MA50)"))
            return {"ticker": t_sym, "label": label, "price": round(price, 4), "prev": round(prev, 4),
                    "chg_pct": round((price - prev) / prev * 100, 2) if prev else 0.0,
                    "ma50": ma50, "above_ma50": (price > ma50) if ma50 else None}
        except Exception as e:
            last_err = e
            log.warning("  " + label + " (" + t_sym + ") failed: " + str(e))
    return {"ticker": ticker, "label": label, "error": str(last_err)}


def _http_get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "portfolio-bot/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode("utf-8", "replace")


def parse_fred_json(text: str) -> tuple:
    """(date, value) of the newest observation with a value, from fred/series/observations."""
    for o in json.loads(text).get("observations", []):          # newest first (sort_order=desc)
        try:
            return o["date"], float(o["value"])
        except (KeyError, ValueError):
            continue                                              # "." = no value that day
    return None, None


def parse_fred_csv(text: str) -> tuple:
    """(date, value) of the newest row with a value, from fredgraph.csv (oldest first)."""
    best = (None, None)
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 2:
            continue
        try:
            best = (row[0], float(row[1]))
        except ValueError:
            continue                                              # header or "."
    return best


def fetch_fred(series: str, label: str, today: date = None) -> dict:
    """Latest value of a FRED series: API with FRED_API_KEY if set, else the public CSV."""
    today   = today or date.today()
    api_key = os.environ.get("FRED_API_KEY", "").strip()
    tries = []
    if api_key:
        tries.append(("fred-api", "https://api.stlouisfed.org/fred/series/observations?" +
                      urllib.parse.urlencode({"series_id": series, "api_key": api_key,
                                              "file_type": "json", "sort_order": "desc",
                                              "limit": 10}), parse_fred_json))
    tries.append(("fred-csv", "https://fred.stlouisfed.org/graph/fredgraph.csv?id=" + series,
                  parse_fred_csv))
    err = "no data"
    for source, url, parse in tries:
        try:
            day, value = parse(_http_get(url))
            if value is None:
                raise ValueError("no value in the " + source + " answer")
            age = (today - date.fromisoformat(day)).days
            if age > FRED_MAX_AGE:
                raise ValueError("last value is from " + day + " (" + str(age) + " days old)")
            log.info("  " + label + " (" + series + ", " + source + "): " + str(value) + " % on " + day)
            return {"ticker": series, "label": label, "price": value, "date": day, "source": source}
        except Exception as e:
            err = str(e).replace(api_key, "***") if api_key else str(e)   # never log the key
            log.warning("  " + label + " (" + source + ") failed: " + err)
    return {"ticker": series, "label": label, "error": err}


# -- scoring ------------------------------------------------------------------------
# (upper bound exclusive, score, interpretation); last = fallback
_VOL_BANDS  = [(12, 90, "Extreme greed"), (15, 75, "Greed"), (20, 60, "Calm"),
               (25, 50, "Neutral"), (30, 35, "Fear"), (40, 20, "High fear"),
               (None, 10, "Extreme fear")]
_TERM_BANDS = [(0.85, 70, "VIX well below 3-month VIX"), (0.95, 60, "VIX below 3-month VIX"),
               (1.00, 50, "VIX close to 3-month VIX"), (1.10, 35, "VIX above 3-month VIX"),
               (None, 20, "VIX far above 3-month VIX")]
_HY_BANDS   = [(3, 70, "Very low spread"), (4, 60, "Low spread"), (5, 50, "Average spread"),
               (6, 40, "Elevated spread"), (8, 25, "High spread"), (None, 15, "Very high spread")]
_MA_BANDS   = [(5, 80), (2, 65), (0, 55), (-2, 45), (-5, 35), (None, 20)]     # % vs MA50 (above)

WEIGHTS = {"vix": 0.15, "vix_term": 0.10, "hy_spread": 0.15, "sp500": 0.25,
           "sox": 0.10, "dax": 0.15, "eurusd": 0.10}
LABELS  = {"vix": "VIX", "vix_term": "VIX vs 3-month VIX", "hy_spread": "US high-yield spread",
           "sp500": "S&P 500", "sox": "Semiconductors (SOX)", "dax": "DAX", "eurusd": "EUR/USD"}
SYMBOLS = {"vix": "^VIX", "vix_term": "^VIX3M", "sp500": "^GSPC", "sox": "^SOX",
           "dax": "^GDAXI", "eurusd": "EURUSD=X"}             # hy_spread comes from FRED
MIN_INDICATORS = 5


def _ok(ind: dict) -> bool:
    return bool(ind) and "error" not in ind


def _band(value, bands):
    for bound, sc, interp in bands:
        if bound is None or value < bound:
            return sc, interp


def _vix_component(ind: dict):
    p = ind.get("price")
    if not _ok(ind) or not p:
        return None
    sc, interp = _band(p, _VOL_BANDS)
    return {"value": p, "score": sc, "interpretation": interp}


def _term_component(vix: dict, vix3m: dict):
    if not (_ok(vix) and _ok(vix3m) and vix.get("price") and vix3m.get("price")):
        return None
    ratio = vix["price"] / vix3m["price"]
    sc, interp = _band(ratio, _TERM_BANDS)
    return {"value": round(ratio, 3), "vix": vix["price"], "vix3m": vix3m["price"],
            "score": sc, "interpretation": interp}


def _hy_component(ind: dict):
    p = ind.get("price")
    if not _ok(ind) or p is None:
        return None
    sc, interp = _band(p, _HY_BANDS)
    return {"value": p, "date": ind.get("date"), "score": sc, "interpretation": interp}


def _trend_component(ind: dict):
    if not _ok(ind) or not ind.get("ma50") or not ind.get("price"):
        return None                       # no 50-day average = no trend (not "neutral")
    pct = (ind["price"] - ind["ma50"]) / ind["ma50"] * 100
    sc = next(s for b, s in _MA_BANDS if b is None or pct > b)
    return {"value": ind["price"], "ma50": ind["ma50"], "pct_from_ma": round(pct, 2),
            "above_ma50": pct > 0, "score": sc,
            "interpretation": ("Strong uptrend" if pct > 5 else "Uptrend" if pct > 0 else
                               "Downtrend" if pct > -5 else "Strong downtrend")}


def calc_composite_score(indicators: dict) -> dict:
    """
    Weighted average of the components' scores around 50. A missing indicator is left out
    (not counted as neutral), the other weights are rescaled; listed in "missing".
    "contribution" = points the indicator moves the score away from 50 (rescaled weight).
    """
    g = lambda k: indicators.get(k) or {}                                         # noqa: E731
    comps = {"vix": _vix_component(g("vix")), "vix_term": _term_component(g("vix"), g("vix_term")),
             "hy_spread": _hy_component(g("hy_spread")), "sp500": _trend_component(g("sp500")),
             "sox": _trend_component(g("sox")), "dax": _trend_component(g("dax")),
             "eurusd": _trend_component(g("eurusd"))}
    avail = {k: c for k, c in comps.items() if c is not None}
    missing = [LABELS[k] for k in WEIGHTS if k not in avail]
    if len(avail) < MIN_INDICATORS:
        return {"score": None, "label": "Not available", "color": "#888888",
                "components": {}, "missing": missing, "used": len(avail), "of": len(WEIGHTS)}

    wsum = sum(WEIGHTS[k] for k in avail)
    score = 50.0
    for k, c in avail.items():
        contribution = (c["score"] - 50) * WEIGHTS[k] / wsum
        c["contribution"] = round(contribution, 1)
        c["weight_pct"] = round(WEIGHTS[k] / wsum * 100, 1)
        score += contribution

    final_score = max(0, min(100, round(score)))
    if final_score >= 75:
        label, color = "Extreme Greed", "#52d68a"
    elif final_score >= 60:
        label, color = "Greed", "#a8d68a"
    elif final_score >= 45:
        label, color = "Neutral", "#f6ad55"
    elif final_score >= 30:
        label, color = "Fear", "#f56565"
    else:
        label, color = "Extreme Fear", "#c0392b"
    return {"score": final_score, "label": label, "color": color, "components": avail,
            "missing": missing, "used": len(avail), "of": len(WEIGHTS)}


# -- history -------------------------------------------------------------------------
def update_history(history: dict, day: date, composite: dict) -> dict:
    """One entry per day (a later run the same day replaces it); the last HISTORY_DAYS kept.
    A run without a score adds nothing."""
    if composite.get("score") is None:
        return history
    history = dict(history)
    history[day.isoformat()] = {"score": composite["score"], "label": composite["label"],
                                "used": composite["used"], "of": composite["of"]}
    cutoff = (day - timedelta(days=HISTORY_DAYS)).isoformat()
    return {d: v for d, v in sorted(history.items()) if d > cutoff}


def main():
    log.info("=== Market Sentiment ===")
    indicators = {}
    for key, sym in SYMBOLS.items():
        log.info("Fetching " + LABELS[key] + "...")
        indicators[key] = fetch_indicator(sym, LABELS[key] if key != "vix_term" else "3-month VIX")
    log.info("Fetching " + LABELS["hy_spread"] + " (FRED)...")
    indicators["hy_spread"] = fetch_fred(FRED_SERIES, LABELS["hy_spread"])

    sentiment = calc_composite_score(indicators)
    log.info("Composite score: " + str(sentiment["score"]) + " — " + sentiment["label"] +
             " (" + str(sentiment["used"]) + " of " + str(sentiment["of"]) + " indicators)")
    if sentiment["missing"]:
        log.warning("  Not available, left out of the score: " + ", ".join(sentiment["missing"]))

    save_json(SENTIMENT_F, {"composite": sentiment, "indicators": indicators,
                            "updated": datetime.utcnow().isoformat()})
    today = datetime.now(ZoneInfo("Europe/Vienna")).date()
    save_json(HISTORY_F, update_history(load_json(HISTORY_F, {}), today, sentiment))
    log.info("Saved -> " + str(SENTIMENT_F) + " + history")
    log.info("=== Done ===")


if __name__ == "__main__":
    main()
