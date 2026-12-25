#!/usr/bin/env python3
"""
fundamentals.py - Fetch fundamental + decision-support data for all holdings.
Runs every 2 hours during market hours via GitHub Actions.
Saves to docs/data/fundamentals.json
"""

import math
import sys
from pathlib import Path
from datetime import datetime

sys.path.insert(0, str(Path(__file__).parent))
from shared import (
    load_config, save_json,
    DATA_DIR, log
)

import yfinance as yf

from pmlib.assets import asset_kind, etf_tickers_from_config   # noqa: E402
from pmlib.prices import fetch_quote, map_recommendation, to_eur, _get_fx_rate   # noqa: E402
from pmlib.public_data import public_fundamentals              # noqa: E402
from pmlib.performance import get_long_changes                  # noqa: E402
from pmlib.scores import calc_score                             # noqa: E402
from pmlib.earnings_alerts import next_earnings_from_info        # noqa: E402
from pmlib.health import fundamentals_issues, update_health      # noqa: E402

FUNDAMENTALS_F = DATA_DIR / "fundamentals.json"
MIN_MARGIN_YEARS = 3       # full years needed for the average margin
SKIP_TICKERS   = {"BTC-USD", "GC=F", "SI=F", "ETH-USD"}


def safe(val, decimals=2):
    try:
        f = float(val) if val is not None else None
        return round(f, decimals) if f is not None and math.isfinite(f) else None
    except Exception:
        return None


def safe_int(val):
    """Convert to int, handling NaN and None safely."""
    try:
        if val is None:
            return None
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return None
        return int(f)
    except Exception:
        return None


def fetch_earnings_surprise(t) -> list:
    """Last 4 quarters: EPS estimate vs actual — beat/miss history."""
    try:
        df = t.earnings_history
        if df is None or df.empty:
            return []
        results = []
        for idx, row in df.tail(4).iterrows():
            est, act = safe(row.get("epsEstimate"), 6), safe(row.get("epsActual"), 6)
            if est is None or act is None:      # not reported / no figure: neither beat nor miss
                continue
            surprise_pct = ((act - est) / abs(est) * 100) if est != 0 else 0
            # "period" is stored in the DataFrame index, not as a column
            period_val = row.get("period") or row.get("quarterDate") or row.get("date") or idx
            results.append({
                "period":       str(period_val)[:10],
                "eps_estimate": safe(est, 3),
                "eps_actual":   safe(act, 3),
                "surprise_pct": safe(surprise_pct, 1),
                "beat":         bool(act >= est),
            })
        return results
    except Exception as e:
        log.warning("  earnings_surprise failed: " + str(e))
        return []


def quarter_revenue(df, col) -> tuple:
    """
    (revenue, source) for one quarter of Yahoo's income statement.
    Since Dec 2026 Yahoo returns no values for "Total Revenue" (yfinance issue #3095); it still
    has "Gross Profit" and "Cost Of Revenue", whose sum IS total revenue (gross profit = revenue
    - cost of revenue). "Operating Revenue" is NOT used: it is not total revenue for every
    industry (e.g. insurers) - owner's choice: exact figures only, otherwise no revenue.
    """
    def row(name):
        return safe_int(df.loc[name, col]) if name in df.index else None

    total = row("Total Revenue")
    if total is not None:
        return total, "total_revenue"
    gross, cost = row("Gross Profit"), row("Cost Of Revenue")
    if gross is not None and cost is not None and gross + cost > 0:
        return gross + cost, "gross_profit+cost_of_revenue"
    return None, ""


def fetch_revenue_earnings_trend(t) -> list:
    """Quarterly revenue and net income for last 4 quarters (yfinance: newest column first)."""
    try:
        df = t.quarterly_financials
        if df is None or df.empty:
            return []
        results = []
        cols = list(df.columns[:4])
        for col in cols:
            rev, source = quarter_revenue(df, col)
            net = df.loc["Net Income",    col] if "Net Income"    in df.index else None
            results.append({
                "period":         str(col)[:10],
                "revenue":        rev,
                "revenue_source": source,
                "net_income":     safe_int(net),
            })
        return list(reversed(results))
    except Exception as e:
        log.warning("  revenue_earnings_trend failed: " + str(e))
        return []


def fetch_margin_history(t) -> dict:
    """
    Net margin over the last 3-5 full years: sum of the profits / sum of the revenues. One record
    year (or one bad year) says little about a cyclical company; the score uses this average.
    {} when Yahoo has fewer than 3 years with both figures.
    """
    try:
        df = t.income_stmt
        if df is None or df.empty or "Net Income" not in df.index:
            return {}
        years = []
        for col in df.columns:
            rev, net = quarter_revenue(df, col)[0], safe_int(df.loc["Net Income", col])
            if rev and rev > 0 and net is not None:
                years.append((str(col)[:4], rev, net))
        if len(years) < MIN_MARGIN_YEARS:
            return {}
        return {"margin_pct": round(sum(n for _, _, n in years) / sum(r for _, r, _ in years) * 100, 2),
                "years": len(years), "from": min(y for y, _, _ in years), "to": max(y for y, _, _ in years)}
    except Exception as e:
        log.warning("  margin history failed: " + str(e))
        return {}


def fetch_insider_transactions(t) -> list:
    """Recent insider buy/sell transactions (last 10)."""
    try:
        df = t.insider_transactions
        if df is None or df.empty:
            return []
        cols = list(df.columns)
        log.debug("  insider cols: " + str(cols))
        results = []
        for _, row in df.head(10).iterrows():
            shares = row.get("Shares")
            value  = row.get("Value")
            txn = (
                row.get("Transaction") or
                row.get("Text") or
                row.get("Type") or
                row.get("Action") or ""
            )
            dt = (
                row.get("Start Date") or
                row.get("Date") or
                row.get("startDate") or ""
            )
            insider = (
                row.get("Insider") or
                row.get("Name") or
                row.get("insiderName") or ""
            )
            title = (
                row.get("Position") or
                row.get("Title") or
                row.get("Relation") or
                row.get("position") or ""
            )
            results.append({
                "date":        str(dt)[:10],
                "insider":     str(insider)[:30],
                "title":       str(title or "")[:20],
                "transaction": str(txn),
                "shares":      safe_int(shares),
                "value_usd":   safe_int(value),
            })
        return results
    except Exception as e:
        log.warning("  insider_transactions failed: " + str(e))
        return []


def fetch_fundamentals(holding: dict, kind: str = "stock") -> dict:
    """
    kind: asset_kind() of the ticker. Crypto / commodities / indices are skipped. ETFs get
    price, 52W range and the few ratios Yahoo has; their earnings history, financials and
    insider data do not exist on Yahoo (those calls only produced 404 lines in the log).
    """
    ticker = holding.get("ticker", "").strip()
    name   = holding.get("name", ticker)
    isin   = holding.get("isin", "")
    shares = holding.get("shares", 0)

    out = {
        "ticker":    ticker,
        "name":      name,
        "isin":      isin,
        "shares":    shares,
        "timestamp": datetime.utcnow().isoformat(),
    }

    if not ticker:
        return out

    if ticker in SKIP_TICKERS or kind in ("crypto", "commodity", "index"):
        out["skip"] = True
        reason = "in SKIP_TICKERS" if ticker in SKIP_TICKERS else kind
        log.info("  " + ticker + ": skipped (" + reason + ")")
        return out

    try:
        t  = yf.Ticker(ticker)

        price, prev, currency = fetch_quote(t, ticker)
        if not price:
            raise ValueError("no price data from Yahoo")

        out["price_native"] = safe(price, 4)
        out["prev_close"]   = safe(prev,  4)
        out["currency"]     = currency
        out["change_pct"]   = safe(((price - prev) / prev * 100) if prev else 0)

        price_eur      = to_eur(price, currency)
        out["price_eur"]   = safe(price_eur)
        out["value_eur"]   = safe(price_eur * shares)

        try:
            info = t.info
            out["name"] = info.get("shortName") or info.get("longName") or name

            # Basic ratios
            # Yahoo has no trailing P/E when the last 12 months were a loss; the forward P/E
            # (analysts' estimate) is used then and marked, so the breakdown can say so.
            out["pe_ratio"]       = safe(info.get("trailingPE") or info.get("forwardPE"))
            out["pe_source"]      = ("trailing" if info.get("trailingPE") else
                                     "forward" if info.get("forwardPE") else "")
            out["pb_ratio"]       = safe(info.get("priceToBook"))
            out["ps_ratio"]       = safe(info.get("priceToSalesTrailing12Months"))
            out["beta"]           = safe(info.get("beta"))
            out["market_cap"]     = info.get("marketCap")
            out["eps_ttm"]        = safe(info.get("trailingEps"), 3)
            out["dividend_yield"] = safe(info.get("dividendYield"), 4)   # already percent (0.87 = 0.87 %)

            # Profitability
            out["roe"]           = safe(info.get("returnOnEquity"),  4)
            out["roa"]           = safe(info.get("returnOnAssets"),  4)
            out["profit_margin"] = safe(info.get("profitMargins"),   4)
            out["gross_margin"]  = safe(info.get("grossMargins"),    4)
            out["ebitda_margin"] = safe(info.get("ebitdaMargins"),   4)

            # Financial health
            out["debt_to_equity"] = safe(info.get("debtToEquity"))
            out["current_ratio"]  = safe(info.get("currentRatio"))
            out["quick_ratio"]    = safe(info.get("quickRatio"))
            out["free_cashflow"]  = info.get("freeCashflow")
            out["financial_currency"] = info.get("financialCurrency") or ""

            # Growth
            out["revenue_growth"]  = safe(info.get("revenueGrowth"),  4)
            out["earnings_growth"] = safe(info.get("earningsGrowth"), 4)
            if kind == "stock":      # read by the earnings alert (no extra Yahoo call)
                out["next_earnings"] = next_earnings_from_info(info)

            # Short interest
            out["short_ratio"]     = safe(info.get("shortRatio"))
            out["short_pct_float"] = safe(info.get("shortPercentOfFloat"), 4)
            out["shares_short"]    = info.get("sharesShort")

            # 52-week - converted to EUR, because the dashboard compares it with price_eur
            # (Yahoo gives it in the ticker's own currency: USD, GBX pence, SEK ...)
            w52_high = info.get("fiftyTwoWeekHigh")
            w52_low  = info.get("fiftyTwoWeekLow")
            out["52w_high"] = safe(to_eur(w52_high, currency)) if w52_high else None
            out["52w_low"]  = safe(to_eur(w52_low,  currency)) if w52_low  else None

            # Analyst
            out["sector"]  = info.get("sector", "")
            out["country"] = info.get("country", "")

            rec = map_recommendation(info.get("recommendationKey"))
            if rec:
                out["recommendation"] = rec

            out["analyst_total"] = info.get("numberOfAnalystOpinions", 0) or 0

            # Convert analyst targets to EUR at fetch time.
            # yfinance returns analyst targets in the native currency of the ticker
            # (GBX pence for LSE stocks), consistent with price and 52W values.
            fx_targets = _get_fx_rate(currency)
            t_mean = info.get("targetMeanPrice")
            t_high = info.get("targetHighPrice")
            t_low  = info.get("targetLowPrice")
            out["analyst_target_mean"] = safe(t_mean * fx_targets) if t_mean else None
            out["analyst_target_high"] = safe(t_high * fx_targets) if t_high else None
            out["analyst_target_low"]  = safe(t_low  * fx_targets) if t_low  else None

            # Analyst upside % — both already in EUR
            if out["analyst_target_mean"] and price_eur and price_eur > 0:
                out["analyst_upside_pct"] = safe(
                    (out["analyst_target_mean"] - price_eur) / price_eur * 100
                )
            else:
                out["analyst_upside_pct"] = None

            parts = []
            if out.get("pe_ratio") is not None:
                parts.append("P/E=" + str(out["pe_ratio"]))
            if out.get("short_pct_float") is not None:
                parts.append("short=" + str(out["short_pct_float"]))
            if out.get("analyst_upside_pct") is not None:
                parts.append("upside=" + str(out["analyst_upside_pct"]) + "%")
            label = " OK (ETF)" if kind == "etf" else " OK"
            log.info("  " + ticker + label + " — " + ("  ".join(parts) or "price + 52W only"))

        except Exception as e:
            log.warning("  " + ticker + " info failed: " + str(e))

        # Extended data - single stocks only
        if kind == "stock":
            out["earnings_surprise"]      = fetch_earnings_surprise(t)
            out["revenue_earnings_trend"] = fetch_revenue_earnings_trend(t)
            out["insider_transactions"]   = fetch_insider_transactions(t)
            out["margin_history"]         = fetch_margin_history(t)
        else:
            out["earnings_surprise"]      = []
            out["revenue_earnings_trend"] = []
            out["insider_transactions"]   = []

    except Exception as e:
        out["error"] = str(e)
        log.warning("  " + ticker + " FAIL: " + str(e))

    return out


def main():
    log.info("=== Fundamentals update ===")
    cfg          = load_config()
    all_holdings = cfg["portfolio"]["stocks"] + cfg["portfolio"]["etfs"]
    etfs         = etf_tickers_from_config(cfg)
    log.info("Holdings: " + str(len(all_holdings)))

    results   = []
    total_eur = 0.0

    for h in all_holdings:
        ticker = (h.get("ticker") or "").strip()
        if not ticker:
            continue
        log.info("Fetching: " + ticker)
        kind = asset_kind(ticker, etfs)
        data = fetch_fundamentals(h, kind)
        if kind == "stock" and "error" not in data and not data.get("skip"):
            data.update(get_long_changes(data))         # 6M / 12M change in EUR (momentum)
            data["score"] = calc_score(data)            # ETFs get no score
            log.info("  score " + str(data["score"]["group"] or "none") + " " + str(data["score"]["total"]) + "  (Q " +
                     str(data["score"]["quality"]) + " / V " + str(data["score"]["value"]) +
                     " / M " + str(data["score"]["momentum"]) + ")  average margin: " +
                     (str(data["margin_history"]["years"]) + " years" if data.get("margin_history")
                      else "not available, last 12 months used"))
        results.append(data)
        if "error" not in data and not data.get("skip"):
            total_eur += data.get("value_eur") or 0

    output = {
        "holdings":  results,
        "total_eur": round(total_eur, 2),
        "updated":   datetime.utcnow().isoformat(),
        "count":     len(results),
    }

    # public repo: no share counts / EUR position values in the saved file
    save_json(FUNDAMENTALS_F, public_fundamentals(output))
    update_health("fundamentals", fundamentals_issues(output), cfg)
    log.info("Saved " + str(len(results)) + " holdings -> " + str(FUNDAMENTALS_F))
    log.info("Fundamentals saved for " + str(len(results)) + " tickers")
    log.info("=== Done ===")


if __name__ == "__main__":
    main()
