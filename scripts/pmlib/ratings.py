from datetime import date
from datetime import timedelta
import yfinance as yf
from .core import log


# -- ANALYST UPGRADES ---------------------------------------------------------
def _rec_oldest_to_newest(rec) -> list:
    """
    Normalise yfinance `recommendations` into [(YYYY-MM label, row), ...] ordered
    OLDEST -> NEWEST, regardless of yfinance version.

    Current yfinance returns a RangeIndex plus a `period` column ('0m' = this month,
    '-1m' = last month, ...) with the NEWEST row FIRST. Older versions returned a
    date index, oldest first. The old code assumed the latter, which made the
    "latest" consensus the 3-month-old row and stored dates like "3".
    """
    today = date.today()

    def _shift(months_back: int) -> str:
        y, m = today.year, today.month - months_back
        while m <= 0:
            m += 12
            y -= 1
        return "%04d-%02d" % (y, m)

    rows = []
    if "period" in rec.columns:
        for _, row in rec.iterrows():
            p = str(row.get("period", "")).strip().lower().replace("m", "")
            try:
                n = int(p)            # 0, -1, -2, -3
            except ValueError:
                continue
            rows.append((n, _shift(-n), row))
        rows.sort(key=lambda x: x[0])          # -3 ... 0  => oldest -> newest
        return [(lbl, row) for _, lbl, row in rows]

    for idx, row in rec.iterrows():            # legacy: date index, oldest first
        lbl = str(idx.date())[:7] if hasattr(idx, "date") else str(idx)[:7]
        rows.append((lbl, row))
    return rows


def _yahoo_action(raw: str, fg: str, tg: str) -> str:
    """Map Yahoo's Action column (up/down/main/init/reit) to up/down/reit/init."""
    a = (raw or "").strip().lower()
    if a in ("up", "down", "init"):
        return a
    if a in ("main", "reit"):
        return "reit"
    # Column missing -> infer from grades
    if fg and tg and fg.strip().lower() != tg.strip().lower():
        return _grade_action(tg)
    return "reit"


def get_analyst_upgrades(ticker: str, _ignored: str = "", days_back: int = 7,
                         finnhub_symbol: str = "") -> list:
    """
    Fetch broker upgrades/downgrades via yfinance.
    - US tickers: yfinance upgrades_downgrades (real broker-by-broker data).
    - European tickers: Yahoo has no broker data for .PA/.DE/.AS etc., so a single
      synthesised entry from the monthly consensus is returned (source="consensus").
      US tickers NEVER get the synthetic fallback - 'no broker changes' is a valid answer.
    """
    cutoff = (date.today() - timedelta(days=days_back)).isoformat()

    is_european = any(ticker.upper().endswith(x) for x in (
        ".PA", ".DE", ".AS", ".MI", ".L", ".ST", ".HE", ".CO",
        ".OL", ".VI", ".SW", ".MC", ".BR", ".LS", ".AT",
    ))

    import logging as _logging
    _yf_log     = _logging.getLogger("yfinance")
    _prev_level = _yf_log.level
    _yf_log.setLevel(_logging.CRITICAL)

    results = []

    # ── 1. yfinance upgrades_downgrades — US tickers only ────────────────────
    if not is_european:
        try:
            t  = yf.Ticker(ticker)
            df = t.upgrades_downgrades
            if df is None or df.empty:
                log.info("    " + ticker + ": upgrades_downgrades empty")
            else:
                newest = None
                for idx, row in df.iterrows():
                    d = str(idx.date()) if hasattr(idx, "date") else str(idx)[:10]
                    newest = d if newest is None or d > newest else newest
                    if d < cutoff:
                        continue
                    fg = str(row.get("FromGrade", "") or "")
                    tg = str(row.get("ToGrade",   "") or "")
                    results.append({
                        "date":       d,
                        "firm":       str(row.get("Firm", "") or ""),
                        "from_grade": fg,
                        "to_grade":   tg,
                        "action":     _yahoo_action(str(row.get("Action", "") or ""), fg, tg),
                        "source":     "broker",
                    })
                # Makes a stale Yahoo feed visible in the Actions log
                log.info("    " + ticker + ": Yahoo newest broker row " + str(newest) +
                         ", " + str(len(results)) + " within last " + str(days_back) + "d")
        except Exception as e:
            log.warning("  upgrades_downgrades failed for " + ticker + ": " + str(e))
        finally:
            _yf_log.setLevel(_prev_level)
        results.sort(key=lambda r: r["date"], reverse=True)
        return results[:30]

    # ── 2. European tickers: synthesise from monthly recommendations ──────────
    try:
        _yf_log.setLevel(_logging.CRITICAL)
        t   = yf.Ticker(ticker)
        rec = t.recommendations
        if rec is not None and not rec.empty:
            rows = _rec_oldest_to_newest(rec)
            if rows:
                def _counts(r):
                    g = lambda k: int(r.get(k, 0) or 0)
                    return g("strongBuy") + g("buy"), g("hold"), g("sell") + g("strongSell")
                _, last = rows[-1]
                prev = rows[-2][1] if len(rows) >= 2 else None
                lb, lh, ls = _counts(last)
                total = lb + lh + ls
                if total > 0:
                    if lb / total >= 0.60:   tg = "Buy"
                    elif ls / total >= 0.40: tg = "Sell"
                    else:                    tg = "Hold"
                    action = "reit"
                    if prev is not None:
                        pb, ph, ps = _counts(prev)
                        ptotal = pb + ph + ps
                        if ptotal > 0:
                            diff = lb / total - pb / ptotal
                            if diff >= 0.10:    action = "up"
                            elif diff <= -0.10: action = "down"
                    results.append({
                        # stable per month -> intelligence.py can de-duplicate it
                        "date":       rows[-1][0] + "-01",
                        "firm":       "%d Buy · %d Hold · %d Sell (%d analysts)" % (lb, lh, ls, total),
                        "from_grade": "",
                        "to_grade":   tg,
                        "action":     action,
                        "source":     "consensus",
                    })
    except Exception as e:
        log.warning("  recommendations fallback failed for " + ticker + ": " + str(e))
    finally:
        _yf_log.setLevel(_prev_level)

    return results[:20]


def _grade_action(tg: str) -> str:
    """Map a grade string to up/down/reit."""
    tl = (tg or "").lower()
    if any(w in tl for w in ["buy", "outperform", "overweight", "strong buy",
                               "accumulate", "add", "positive"]):
        return "up"
    if any(w in tl for w in ["sell", "underperform", "underweight", "strong sell",
                               "reduce", "negative"]):
        return "down"
    return "reit"


def get_analyst_consensus(ticker: str) -> dict:
    """
    Fetch monthly analyst consensus counts (strongBuy/buy/hold/sell/strongSell)
    from yfinance recommendations. Works reliably for both US and European tickers.

    Returns a dict with:
      - months: list of {period, strongBuy, buy, hold, sell, strongSell, total, grade}
      - latest: the most recent month's data
      - trend:  'improving' | 'deteriorating' | 'stable' | 'unknown'
    """
    try:
        t   = yf.Ticker(ticker)
        rec = t.recommendations
        if rec is None or rec.empty:
            return {}

        months = []
        for label, row in _rec_oldest_to_newest(rec)[-6:]:
            sb = int(row.get("strongBuy",  0) or 0)
            b  = int(row.get("buy",        0) or 0)
            h  = int(row.get("hold",       0) or 0)
            s  = int(row.get("sell",       0) or 0)
            ss = int(row.get("strongSell", 0) or 0)
            total = sb + b + h + s + ss
            if total == 0:
                continue
            buy_pct = (sb + b) / total
            if buy_pct >= 0.60:   grade = "Buy"
            elif (s + ss) / total >= 0.40: grade = "Sell"
            else:                  grade = "Hold"
            months.append({
                "period":     label,
                "strongBuy":  sb,
                "buy":        b,
                "hold":       h,
                "sell":       s,
                "strongSell": ss,
                "total":      total,
                "buy_pct":    round(buy_pct * 100, 1),
                "grade":      grade,
            })

        if not months:
            return {}

        latest = months[-1]

        # Trend: compare last vs second-last buy_pct
        trend = "unknown"
        if len(months) >= 2:
            delta = months[-1]["buy_pct"] - months[-2]["buy_pct"]
            if delta >= 5:   trend = "improving"
            elif delta <= -5: trend = "deteriorating"
            else:             trend = "stable"

        return {"months": months, "latest": latest, "trend": trend}

    except Exception as e:
        log.warning("  consensus fetch failed for " + ticker + ": " + str(e))
        return {}
