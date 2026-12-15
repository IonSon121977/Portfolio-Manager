"""
fx_effect.py -- currency effect of an ETF, ESTIMATED from the currencies of its holdings.

SPYY, EUNK and QDVE trade in EUR, SEMI in USD; what moves their EUR value is the currencies of
the shares inside (USD, GBP, JPY, TWD ...). Estimate for 1W / 1M:
    fx = sum over currencies with >= MIN_WEIGHT % of the fund: weight x that currency's move vs EUR
EUR (no move), cash and the small currencies count as 0 effect; "fx_coverage_pct" = % of the fund
whose currency was priced (EUR included). The rest of the EUR change is the price part:
(1 + chg) = (1 + local) x (1 + fx). Currency = trading currency of each holding as the issuer
lists it (iShares / SSGA), not the company's reporting currency.
"""

from datetime import date

from .core import log
from .performance import _fx_history, close_on_or_before, reference_dates

MIN_WEIGHT = 0.5          # % of the fund; smaller currencies are not downloaded
PERIODS = ("1w", "1m")


def currency_move(ccy: str, ref: date, today: date):
    """Change of 1 unit of `ccy` in EUR from `ref` to the latest close (0.012 = +1.2 %)."""
    if ccy == "EUR":
        return 0.0
    hist = _fx_history(ccy).get(ccy) or {}
    now, then = close_on_or_before(hist, today), close_on_or_before(hist, ref)
    return (now / then - 1) if now and then else None


def etf_fx_split(row: dict, today: date = None, move=currency_move) -> dict:
    """{"fx_1w_pct", "local_1w_pct", ..., "fx_estimated": True, "fx_coverage_pct"} or {} when the
    ETF has no currency split (then the trading-currency split of performance.py stays)."""
    today = today or date.today()
    weights = ((row.get("breakdown") or {}).get("currencies") or {})
    weights = {c: w for c, w in weights.items() if len(c) == 3 and c.isupper() and (w or 0) >= MIN_WEIGHT}
    if not weights:
        return {}
    out = {"fx_estimated": True}
    covered = None
    for key, ref in reference_dates(today, PERIODS).items():
        fx, cov = 0.0, 0.0
        for ccy, w in weights.items():
            m = move(ccy, ref, today)
            if m is not None:
                fx += w / 100 * m
                cov += w
        chg = row.get("chg_" + key + "_pct")
        out["fx_" + key + "_pct"] = round(fx * 100, 2)
        out["local_" + key + "_pct"] = (round(((1 + chg / 100) / (1 + fx) - 1) * 100, 2)
                                        if chg is not None else None)
        covered = cov if covered is None else min(covered, cov)
    out["fx_coverage_pct"] = round(covered, 1)
    log.info("    currency effect (estimated, " + str(out["fx_coverage_pct"]) + " % of the fund priced): 1W " +
             str(out["fx_1w_pct"]) + " %, 1M " + str(out["fx_1m_pct"]) + " %")
    return out
