#!/usr/bin/env python3
"""
market_sentiment.py - Fetch market sentiment indicators.
Calculates a composite sentiment score (0-100) from:
  - VIX     (US fear gauge)
  - EUR/USD (risk appetite)
  - Euro Stoxx 50 vs 50-day MA (EU momentum)
  - DAX vs 50-day MA (German/EU momentum)
An indicator without data is left out and the other weights are rescaled.
VSTOXX was removed (Dec 2026): Yahoo no longer serves V2TX.DE, OVS.EX or ^V2TX.
Saves to docs/data/market_sentiment.json
"""

import sys
from pathlib import Path
from datetime import datetime

sys.path.insert(0, str(Path(__file__).parent))
from shared import save_json, DATA_DIR, log

import yfinance as yf

SENTIMENT_F = DATA_DIR / "market_sentiment.json"


def fetch_indicator(ticker: str, label: str, fallbacks: list = None) -> dict:
    """Fetch price + 50-day MA for a ticker. Tries fallback tickers on failure."""
    candidates = [ticker] + (fallbacks or [])
    last_err   = None

    for t_sym in candidates:
        try:
            t     = yf.Ticker(t_sym)
            price = 0.0
            prev  = 0.0

            # Try fast_info first; some index tickers  trigger yfinance
            # regressions ('NoneType not iterable' or missing exchangeTimezoneName).
            # Fall back to history() which is more robust for index tickers.
            try:
                fi    = t.fast_info
                price = float(fi.last_price or fi.previous_close or 0)
                prev  = float(fi.previous_close or fi.last_price or 0)
            except Exception:
                pass

            # history() fallback — always try this; it works when fast_info doesn't
            if not price:
                hist_fb = t.history(period="5d", interval="1d")
                if hist_fb is not None and not hist_fb.empty:
                    price = float(hist_fb["Close"].iloc[-1])
                    prev  = float(hist_fb["Close"].iloc[-2]) if len(hist_fb) >= 2 else price

            if not price:
                raise ValueError("No price data for " + t_sym)

            chg = round(((price - prev) / prev * 100) if prev else 0, 2)

            # 50-day MA from history
            ma50 = None
            try:
                hist = t.history(period="3mo", interval="1d")
                if hist is not None and not hist.empty and len(hist) >= 10:
                    ma50 = round(float(hist["Close"].tail(50).mean()), 4)
            except Exception:
                pass

            if t_sym != ticker:
                log.info("  " + label + " using fallback ticker " + t_sym)
            log.info("  " + label + " (" + t_sym + "): " + str(round(price, 2)) +
                     ("  MA50=" + str(ma50) if ma50 else ""))
            return {
                "ticker":     t_sym,
                "label":      label,
                "price":      round(price, 4),
                "prev":       round(prev,  4),
                "chg_pct":    chg,
                "ma50":       ma50,
                "above_ma50": (price > ma50) if ma50 else None,
            }

        except Exception as e:
            last_err = e
            log.warning("  " + label + " (" + t_sym + ") failed: " + str(e))
            continue

    return {"ticker": ticker, "label": label, "error": str(last_err)}


# Volatility bands (VIX): (upper bound exclusive, score, interpretation); last = fallback
_VOL_BANDS = [(12, 90, "Extreme greed"), (15, 75, "Greed"), (20, 60, "Calm"),
              (25, 50, "Neutral"), (30, 35, "Fear"), (40, 20, "High fear"),
              (None, 10, "Extreme fear")]
_MA_BANDS = [(5, 80), (2, 65), (0, 55), (-2, 45), (-5, 35), (None, 20)]     # % vs MA50 (above)

# Indicator weights (VSTOXX removed Dec 2026: Yahoo no longer has any VSTOXX symbol).
WEIGHTS = {"vix": 0.20, "eurusd": 0.15, "stoxx50": 0.25, "dax": 0.15}
LABELS  = {"vix": "VIX", "eurusd": "EUR/USD", "stoxx50": "Euro Stoxx 50", "dax": "DAX"}
MIN_INDICATORS = 3


def _ok(ind: dict) -> bool:
    return bool(ind) and "error" not in ind


def _vix_component(ind: dict):
    p = ind.get("price")
    if not _ok(ind) or not p:
        return None
    for bound, sc, interp in _VOL_BANDS:
        if bound is None or p < bound:
            return {"value": p, "score": sc, "interpretation": interp}


def _eurusd_component(ind: dict):
    chg = ind.get("chg_pct")
    if not _ok(ind) or chg is None:
        return None
    sc = 80 if chg > 1.0 else 65 if chg > 0.3 else 50 if chg > -0.3 else 35 if chg > -1.0 else 20
    return {"value": ind.get("price"), "chg_pct": chg, "score": sc,
            "interpretation": "Risk-on" if chg > 0.3 else "Neutral" if chg > -0.3 else "Risk-off"}


def _trend_component(ind: dict):
    above = ind.get("above_ma50")
    if not _ok(ind) or above is None:
        return None
    pct = None
    if ind.get("ma50") and ind.get("price"):
        pct = (ind["price"] - ind["ma50"]) / ind["ma50"] * 100
    if pct is None:
        sc = 55 if above else 45
    else:
        sc = next(s for b, s in _MA_BANDS if b is None or pct > b)
    p = pct or 0
    return {"value": ind.get("price"), "ma50": ind.get("ma50"),
            "pct_from_ma": round(pct, 2) if pct is not None else None,
            "above_ma50": above, "score": sc,
            "interpretation": ("Strong uptrend" if p > 5 else "Uptrend" if p > 0 else
                               "Downtrend" if p > -5 else "Strong downtrend")}


def calc_composite_score(indicators: dict) -> dict:
    """
    Composite sentiment score 0-100 (50 = neutral) from the indicators in WEIGHTS.
    An indicator without data is left out (not counted as neutral) and the weights of
    the others are rescaled; listed in "missing". With fewer than MIN_INDICATORS
    usable indicators the score is None ("Not available").
    "contribution" = points the indicator moves the score away from 50 (rescaled weight).
    """
    makers = {"vix": _vix_component, "eurusd": _eurusd_component,
              "stoxx50": _trend_component, "dax": _trend_component}
    comps = {k: makers[k](indicators.get(k) or {}) for k in WEIGHTS}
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


def main():
    log.info("=== Market Sentiment ===")

    indicators = {}

    log.info("Fetching VIX (US fear gauge)...")
    indicators["vix"]    = fetch_indicator("^VIX",      "VIX")

    log.info("Fetching EUR/USD...")
    indicators["eurusd"] = fetch_indicator("EURUSD=X",  "EUR/USD")

    log.info("Fetching Euro Stoxx 50...")
    indicators["stoxx50"]= fetch_indicator("^STOXX50E", "Euro Stoxx 50")

    log.info("Fetching DAX...")
    indicators["dax"]    = fetch_indicator("^GDAXI",    "DAX")

    sentiment = calc_composite_score(indicators)

    log.info("Composite score: " + str(sentiment["score"]) + " — " + sentiment["label"] +
             " (" + str(sentiment["used"]) + " of " + str(sentiment["of"]) + " indicators)")
    if sentiment["missing"]:
        log.warning("  Not available, left out of the score: " + ", ".join(sentiment["missing"]))

    output = {
        "composite":  sentiment,
        "indicators": indicators,
        "updated":    datetime.utcnow().isoformat(),
    }

    save_json(SENTIMENT_F, output)
    log.info("Saved -> " + str(SENTIMENT_F))
    log.info("=== Done ===")


if __name__ == "__main__":
    main()
