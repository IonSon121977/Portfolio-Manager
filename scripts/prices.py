from datetime import datetime
import yfinance as yf
from .core import log
from .freshness import check_quote


# -- FX to EUR ----------------------------------------------------------------
_fx_cache: dict = {}


def _get_fx_rate(currency: str) -> float:
    ccy = (currency or "USD").upper().strip()
    if ccy == "EUR":
        return 1.0
    if ccy == "GBX":
        rate = _get_fx_rate("GBP") / 100.0
        _fx_cache["GBX"] = rate
        return rate
    if ccy in _fx_cache:
        return _fx_cache[ccy]
    try:
        pair = "GBPEUR=X" if ccy == "GBP" else ccy + "EUR=X"
        t    = yf.Ticker(pair)
        fi   = t.fast_info
        rate = float(fi.last_price or fi.previous_close or 1.0)
        _fx_cache[ccy] = rate
        return rate
    except Exception:
        fallbacks = {
            "USD": 0.925, "GBP": 1.17, "CHF": 1.06, "SEK": 0.087,
            "NOK": 0.086, "DKK": 0.134, "JPY": 0.006, "CAD": 0.683,
        }
        return fallbacks.get(ccy, 1.0)


def normalise_currency(raw) -> str:
    """
    Yahoo reports London prices in pence as "GBp" (small p). Upper-casing that gives "GBP"
    and makes a 590p share look like GBP 590, so pence must be detected before .upper().
    """
    ccy = str(raw or "EUR").strip()
    if ccy in ("GBp", "GBX", "GBx"):
        return "GBX"
    return ccy.upper()


def to_eur(price, currency: str) -> float:
    if price is None:
        return 0.0
    return float(price) * _get_fx_rate(currency)


# -- STOCK DATA ---------------------------------------------------------------
def get_stock_data(holding: dict, _ignored: str = "") -> dict:
    ticker = holding["ticker"]
    log.info("  " + ticker)

    out = {
        "ticker": ticker,
        "name":   holding.get("name", ticker),
    }

    try:
        t = yf.Ticker(ticker)

        # fast_info raises 'PriceHistory has no attribute _dividends' for some
        # Euronext tickers (yfinance regression). Fall back to t.history().
        price    = 0.0
        prev     = 0.0
        currency = "EUR"
        try:
            fi       = t.fast_info
            price    = float(fi.last_price    or fi.previous_close or 0)
            prev     = float(fi.previous_close or fi.last_price    or 0)
            currency = normalise_currency(fi.currency)
        except Exception as fi_err:
            log.warning("  fast_info failed for " + ticker + " (" + str(fi_err) + ") — using history()")
            try:
                hist = t.history(period="5d")
                if hist is not None and not hist.empty:
                    price = float(hist["Close"].iloc[-1])
                    prev  = float(hist["Close"].iloc[-2]) if len(hist) >= 2 else price
                if ticker.endswith(".DE") or ticker.endswith(".PA") or \
                   ticker.endswith(".AS") or ticker.endswith(".MI") or \
                   ticker.endswith(".BR") or ticker.endswith(".MC"):
                    currency = "EUR"
                elif ticker.endswith(".L"):
                    currency = "GBP"
                elif ticker.endswith(".ST"):
                    currency = "SEK"
                elif ticker.endswith(".HE"):
                    currency = "EUR"
                elif ticker.endswith(".OL"):
                    currency = "NOK"
                elif ticker.endswith(".CO"):
                    currency = "DKK"
                else:
                    currency = "USD"
            except Exception as hist_err:
                log.warning("  history() also failed for " + ticker + ": " + str(hist_err))

        if not price and not prev:
            out["error"] = "No price data from yfinance for " + ticker
            return out

        # Pence are normally detected from Yahoo's "GBp". This fallback only catches a
        # currency guessed from the ticker suffix (or a Yahoo "GBP" that is really pence).
        if currency == "GBP" and price > 500:
            currency = "GBX"

        chg_pct   = ((price - prev) / prev * 100) if prev else 0.0
        price_eur = to_eur(price, currency)
        prev_eur  = to_eur(prev,  currency)

        out.update({
            "price_native": round(price, 4),
            "prev_close":   round(prev,  4),
            "currency":     currency,
            "change_pct":   round(chg_pct, 2),
            "price_eur":    round(price_eur, 2),
            "prev_eur":     round(prev_eur,  2),
        })

        check_quote(out, ticker, round(chg_pct, 2))      # flags stale / dead quotes

        try:
            info = t.info
            out["name"]           = info.get("shortName") or info.get("longName") or out["name"]
            out["sector"]         = info.get("sector", "")
            out["country"]        = info.get("country", "")
            out["pe_ratio"]       = info.get("trailingPE") or info.get("forwardPE")
            out["beta"]           = info.get("beta")
            out["eps_ttm"]        = info.get("trailingEps")
            out["dividend_yield"] = info.get("dividendYield")
            out["market_cap"]     = info.get("marketCap")
            out["pb_ratio"]        = info.get("priceToBook")
            out["ps_ratio"]        = info.get("priceToSalesTrailing12Months")
            out["roe"]             = info.get("returnOnEquity")
            out["roa"]             = info.get("returnOnAssets")
            out["debt_to_equity"]  = info.get("debtToEquity")
            out["current_ratio"]   = info.get("currentRatio")
            out["profit_margin"]   = info.get("profitMargins")
            out["revenue_growth"]  = info.get("revenueGrowth")
            out["earnings_growth"] = info.get("earningsGrowth")

            rec_key = info.get("recommendationKey", "")
            if rec_key:
                rec_map = {
                    "strong_buy": "buy", "buy": "buy",
                    "hold": "hold", "underperform": "sell",
                    "sell": "sell", "strong_sell": "sell"
                }
                out["recommendation"] = rec_map.get(rec_key.lower(), "hold")

            out["analyst_total"] = info.get("numberOfAnalystOpinions", 0) or 0

            target_mean = info.get("targetMeanPrice")
            target_high = info.get("targetHighPrice")
            target_low  = info.get("targetLowPrice")
            if target_mean:
                # yfinance returns analyst targets in the native currency of the ticker
                # (GBX pence for LSE stocks), consistent with price and 52W values.
                out["analyst_target_mean"] = round(to_eur(target_mean, currency), 2)
                out["analyst_target_high"] = round(to_eur(target_high, currency), 2) if target_high else None
                out["analyst_target_low"]  = round(to_eur(target_low,  currency), 2) if target_low  else None

            w52_high = info.get("fiftyTwoWeekHigh")
            w52_low  = info.get("fiftyTwoWeekLow")
            if w52_high:
                # yfinance returns fiftyTwoWeekHigh/Low in the same native currency
                # as the price (GBX pence for LSE stocks), so use `currency` directly.
                out["52w_high"] = round(to_eur(w52_high, currency), 2)
                out["52w_low"]  = round(to_eur(w52_low,  currency), 2)

        except Exception as e:
            log.warning("  info fetch failed for " + ticker + ": " + str(e))

        out["timestamp"] = datetime.utcnow().isoformat()
       # Attach Morningstar data if pre-fetched (passed in via holding dict)
        if holding.get("star_rating"):
            out["star_rating"]    = holding["star_rating"]
        if holding.get("analyst_rating"):
            out["analyst_rating"] = holding["analyst_rating"]

    except Exception as e:
        out["error"] = "yfinance error for " + ticker + ": " + str(e)

    return out
