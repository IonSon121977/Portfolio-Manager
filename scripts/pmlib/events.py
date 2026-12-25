from datetime import date
from datetime import datetime
from datetime import timedelta
from datetime import timezone
import math
import yfinance as yf
from .core import log


def _current_quarter_avg(df):
    """"avg" of the "0q" row of yfinance's earnings_estimate / revenue_estimate, or None."""
    if df is None or df.empty or "0q" not in df.index:
        return None
    val = float(df.loc["0q"].get("avg"))
    return val if math.isfinite(val) else None


def _epoch_day(ts):
    try:
        return datetime.fromtimestamp(float(ts), timezone.utc).date()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def reported_quarter(report_date: str, info: dict) -> tuple:
    """
    (fiscal quarter, fiscal year) that a report on `report_date` covers: the quarter after
    Yahoo's mostRecentQuarter, counted from the company's fiscal year end. Without these fields:
    the last calendar quarter that ended before the report (a report in January is about Q4).
    """
    last_q, fy_end = _epoch_day(info.get("mostRecentQuarter")), _epoch_day(info.get("lastFiscalYearEnd"))
    if last_q and fy_end:
        y, m = last_q.year + (last_q.month + 2) // 12, (last_q.month + 2) % 12 + 1
        quarter = round(((m - fy_end.month) % 12) / 3) % 4 or 4
        # fiscal year = the year in which it ends
        months_left = (4 - quarter) * 3
        return quarter, y + (m + months_left - 1) // 12
    y, m = int(report_date[:4]), int(report_date[5:7])
    q = (m - 1) // 3
    return (q, y) if q else (4, y - 1)


# -- CALENDAR -----------------------------------------------------------------
def get_earnings_calendar(ticker: str, _ignored: str = "",
                           from_date: str = "", to_date: str = "") -> list:
    """
    Return next scheduled earnings date for ticker, with EPS and revenue estimates.

    yfinance data sources tried in order of reliability:
      1. t.earnings_dates  — DataFrame with upcoming + recent dates, has 'EPS Estimate'
                             column for future dates. Most reliable for US stocks.
      2. t.calendar        — dict with 'Earnings Date' list; sometimes has EPS/Rev est.
      3. t.earnings_estimate / t.revenue_estimate — average for the current quarter ("0q")
    """
    try:
        t = yf.Ticker(ticker)

        # ── Step 1: find the earnings date ───────────────────────────────────
        target_date = None
        eps_est     = None
        rev_est     = None

        # Try earnings_dates first — most complete source
        try:
            ed_df = t.earnings_dates
            if ed_df is not None and not ed_df.empty:
                # Filter to future (or very recent — within 7 days past)
                cutoff_past = (date.today() - timedelta(days=7)).isoformat()
                for idx in ed_df.index:
                    d_str = str(idx.date()) if hasattr(idx, "date") else str(idx)[:10]
                    if d_str < cutoff_past:
                        continue
                    # Check date window
                    if (not from_date or from_date <= d_str) and (not to_date or d_str <= to_date):
                        target_date = d_str
                        # EPS Estimate column
                        row = ed_df.loc[idx]
                        for col in ["EPS Estimate", "epsEstimate", "Eps Estimate"]:
                            val = row.get(col) if hasattr(row, "get") else (
                                row[col] if col in row.index else None
                            )
                            if val is not None and str(val) not in ("nan", "None", ""):
                                try:
                                    eps_est = float(val)
                                except Exception:
                                    pass
                            if eps_est is not None:
                                break
                        break
        except Exception as e:
            log.warning("  earnings_dates failed for " + ticker + ": " + str(e))

        # Fallback to t.calendar for the date
        if target_date is None:
            try:
                cal = t.calendar
                if cal:
                    ed = cal.get("Earnings Date")
                    if ed:
                        d_str = str(ed[0].date()) if hasattr(ed[0], "date") else str(ed[0])[:10]
                        if (not from_date or from_date <= d_str) and (not to_date or d_str <= to_date):
                            target_date = d_str
                            # Try calendar EPS/Rev estimates
                            # (yfinance: "Earnings Average" / "Revenue Average" of the next report)
                            raw_eps = cal.get("Earnings Average", cal.get("EPS Estimate"))
                            raw_rev = cal.get("Revenue Average", cal.get("Revenue Estimate"))
                            if raw_eps is not None and str(raw_eps) not in ("nan","None",""):
                                try: eps_est = float(raw_eps)
                                except Exception: pass
                            if raw_rev is not None and str(raw_rev) not in ("nan","None",""):
                                try: rev_est = float(raw_rev)
                                except Exception: pass
            except Exception as e:
                log.warning("  t.calendar failed for " + ticker + ": " + str(e))

        if target_date is None:
            return []

        # ── Step 2: EPS fallback — average estimate for the current quarter ──
        # NOT info["forwardEps"]: that is a whole year's EPS, about 4x a quarter's.
        if eps_est is None:
            try:
                eps_est = _current_quarter_avg(t.earnings_estimate)
            except Exception:
                pass

        # ── Step 3: Revenue estimate — t.revenue_estimate DataFrame ─────────
        # t.info does NOT have a reliable revenueEstimate key.
        # t.revenue_estimate has rows like "0q" (current quarter), "+1q", "+1y" etc.; only "0q"
        # is the report asked about.
        if rev_est is None:
            try:
                rev_est = _current_quarter_avg(t.revenue_estimate)
            except Exception:
                pass

        # ── Step 4: Quarter derivation ────────────────────────────────────────
        try:
            info = t.info or {}
        except Exception:
            info = {}
        quarter, year = reported_quarter(target_date, info)

        return [{
            "date":         target_date,
            "hour":         "",
            "eps_estimate": eps_est,
            "eps_actual":   None,
            "revenue_est":  rev_est,
            "revenue_act":  None,
            "quarter":      quarter,
            "year":         year,
        }]

    except Exception as e:
        log.warning("  earnings_calendar failed for " + ticker + ": " + str(e))
    return []


def get_dividends(ticker: str, _ignored: str = "",
                  from_date: str = "", to_date: str = "") -> list:
    """
    Return upcoming dividend events within the date window.

    t.dividends only contains historical ex-dates so it will never match a
    future window.  The upcoming ex-date lives in t.calendar under the key
    'Ex-Dividend Date'; the pay date is 'Dividend Date'.  We use that first,
    then fall back to historical data only when no date filter is applied.
    """
    results = []
    try:
        t   = yf.Ticker(ticker)

        # t.calendar internally accesses t.dividends which triggers the
        # 'PriceHistory has no attribute _dividends' yfinance regression
        # for some Euronext tickers. Isolate it.
        cal = {}
        try:
            cal = t.calendar or {}
        except Exception as cal_err:
            log.warning("  t.calendar failed for " + ticker + " (" + str(cal_err) + ")")

        # ── Upcoming ex-date from calendar ───────────────────────────────────
        ex_raw  = cal.get("Ex-Dividend Date") or cal.get("exDividendDate")
        pay_raw = cal.get("Dividend Date")    or cal.get("dividendDate")

        if ex_raw is not None:
            try:
                ex_d  = str(ex_raw.date())  if hasattr(ex_raw,  "date") else str(ex_raw)[:10]
            except Exception:
                ex_d  = str(ex_raw)[:10]
            try:
                pay_d = str(pay_raw.date()) if hasattr(pay_raw, "date") else str(pay_raw)[:10]
            except Exception:
                pay_d = ""
            if pay_raw is None or pay_d < ex_d:
                pay_d = ""          # Yahoo still shows the previous dividend's payment date

            if (not from_date or from_date <= ex_d) and (not to_date or ex_d <= to_date):
                # Amount: prefer lastDividendValue from info
                amount   = None
                currency = "USD"
                try:
                    info     = t.info
                    amount   = (info.get("lastDividendValue")
                                or info.get("dividendRate"))
                    currency = info.get("currency", "USD")
                    # dividendRate is annual; lastDividendValue is per-payment
                    # if only annual rate is available, divide by typical freq
                    if amount and not info.get("lastDividendValue"):
                        freq = info.get("dividendFrequency") or 4
                        amount = round(amount / freq, 6)
                except Exception:
                    pass
                results.append({
                    "ex_date":     ex_d,
                    "pay_date":    pay_d,
                    "record_date": "",
                    "amount":      float(amount) if amount else None,
                    "currency":    currency,
                    "freq":        "",
                })
                return results

        # ── Fallback: historical dividends (only useful without date filter) ──
        if not from_date and not to_date:
            df = t.dividends
            if df is not None and not df.empty:
                for idx, val in df.items():
                    d = str(idx.date()) if hasattr(idx, "date") else str(idx)[:10]
                    results.append({
                        "ex_date":     d,
                        "pay_date":    "",
                        "record_date": "",
                        "amount":      float(val),
                        "currency":    "USD",
                        "freq":        "",
                    })

    except Exception as e:
        log.warning("  dividends failed for " + ticker + ": " + str(e))
    return results


def get_stock_splits(ticker: str, _ignored: str = "",
                     from_date: str = "", to_date: str = "") -> list:
    try:
        t  = yf.Ticker(ticker)
        df = t.splits
        if df is None or df.empty:
            return []
        results = []
        for idx, val in df.items():
            d = str(idx.date()) if hasattr(idx, "date") else str(idx)[:10]
            if (not from_date or from_date <= d) and (not to_date or d <= to_date):
                results.append({"date": d, "ratio": str(val) + ":1"})
        return results
    except Exception:
        return []
