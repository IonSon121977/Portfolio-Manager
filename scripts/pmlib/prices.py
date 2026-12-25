from datetime import datetime
import math
import yfinance as yf
from .core import SNAPSHOT_F, load_json, log
from .freshness import check_quote


# -- FX to EUR ----------------------------------------------------------------
_fx_cache: dict = {}          # currency -> EUR per unit, this run
_fx_from_last_run: set = set()   # currencies whose live rate failed (health warning)


def _num(v) -> float:
    """float, or 0.0 for None / NaN / Infinity / text (NaN is truthy, so `x or y` misses it)."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0.0
    return f if math.isfinite(f) else 0.0


def _get_fx_rate(currency: str) -> float:
    """
    EUR per 1 unit of `currency`. If Yahoo gives no rate, the rate of the last snapshot is used
    (and reported as a health issue); if there is none either, ValueError -> the ticker shows an
    error. Never a made-up rate: a wrong one looks like a price jump and triggers false alerts.
    """
    ccy = (currency or "USD").upper().strip()
    if ccy == "EUR":
        return 1.0
    if ccy == "GBX":
        return _get_fx_rate("GBP") / 100.0
    if ccy in _fx_cache:
        return _fx_cache[ccy]
    rate = 0.0
    try:
        rate = _last_two(yf.Ticker(ccy + "EUR=X"), ccy + "EUR=X")[0]
    except Exception as e:
        log.warning("  FX rate failed for " + ccy + ": " + str(e))
    if rate <= 0:
        rate = _num((load_json(SNAPSHOT_F, {}).get("fx_rates") or {}).get(ccy))
        if rate <= 0:
            raise ValueError("no exchange rate for " + ccy)
        _fx_from_last_run.add(ccy)
        log.warning("  FX " + ccy + ": using the rate of the last snapshot (" + str(rate) + ")")
    _fx_cache[ccy] = rate
    return rate


def fx_rates_used() -> dict:
    """Rates of this run, stored in snapshot.json as the fallback for the next one."""
    return {c: round(r, 8) for c, r in sorted(_fx_cache.items())}


def fx_issues() -> list:
    """Health issues (same shape as health._issue) for rates that Yahoo did not deliver."""
    return [{"key": "fx-fallback:" + c, "scope": "snapshot",
             "message": c + "/EUR: Yahoo gave no exchange rate, the last known one is used"}
            for c in sorted(_fx_from_last_run)]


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


# -- QUOTE (shared by the snapshot and fundamentals.py) -------------------------
_SUFFIX_CCY = {".DE": "EUR", ".PA": "EUR", ".AS": "EUR", ".MI": "EUR", ".BR": "EUR", ".MC": "EUR",
               ".HE": "EUR", ".L": "GBX", ".ST": "SEK", ".OL": "NOK", ".CO": "DKK"}

_REC_MAP = {"strong_buy": "buy", "buy": "buy", "hold": "hold", "underperform": "sell",
            "sell": "sell", "strong_sell": "sell"}


def map_recommendation(key) -> str:
    """Yahoo's recommendationKey -> buy / hold / sell, "" when there is none (Yahoo says "none")."""
    return _REC_MAP.get(str(key or "").lower(), "")


def _info(t) -> dict:
    try:
        return t.info or {}
    except Exception:
        return {}


def _last_two(t, symbol: str) -> tuple:
    """
    (last price, previous close) from the daily closes; from t.info when there are none.
    Not Ticker.fast_info: yfinance has deprecated it (seen in the log of 25 Dec 2026). The closes are
    where fast_info took its numbers from. auto_adjust=False: otherwise the previous close is
    lowered on an ex-dividend day.
    """
    try:
        hist   = t.history(period="10d", interval="1d", auto_adjust=False)
        closes = [_num(v) for v in hist["Close"]] if hist is not None and not hist.empty else []
        closes = [c for c in closes if c > 0]
        if closes:
            return closes[-1], (closes[-2] if len(closes) >= 2 else closes[-1])
        log.warning("  no daily closes for " + symbol + " - using info")
    except Exception as e:
        log.warning("  history() failed for " + symbol + " (" + str(e) + ") - using info")
    info  = _info(t)
    prev  = _num(info.get("regularMarketPreviousClose")) or _num(info.get("previousClose"))
    price = _num(info.get("regularMarketPrice")) or _num(info.get("currentPrice")) or prev
    return price, prev or price


def _quote_currency(t, ticker: str) -> str:
    """From Yahoo (the history's metadata, then info); the exchange suffix only as a last resort."""
    try:
        ccy = (t.history_metadata or {}).get("currency")
    except Exception:
        ccy = None
    ccy = ccy or _info(t).get("currency")
    if ccy:
        return normalise_currency(ccy)
    return next((c for sfx, c in _SUFFIX_CCY.items() if ticker.endswith(sfx)), "USD")


def fetch_quote(t, ticker: str) -> tuple:
    """(price, previous close, currency) of a yfinance Ticker; prices are 0.0 when unknown."""
    price, prev = _last_two(t, ticker)
    currency    = _quote_currency(t, ticker)
    # A Yahoo "GBP" that is really pence
    if currency == "GBP" and price > 500:
        currency = "GBX"
    return price, prev, currency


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

        price, prev, currency = fetch_quote(t, ticker)
        if not price and not prev:
            out["error"] = "No price data from yfinance for " + ticker
            return out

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

            rec = map_recommendation(info.get("recommendationKey"))
            if rec:
                out["recommendation"] = rec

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

    except Exception as e:
        out["error"] = "yfinance error for " + ticker + ": " + str(e)

    return out
