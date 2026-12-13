"""etf_yfinance.py -- last-resort ETF holdings from yfinance (usually only the top 10)."""

import yfinance as yf

from .core import log
from .etf_common import ETF_TOP_N, safe_str, safe_weight


def get_yfinance_holdings(ticker: str, max_holdings: int = ETF_TOP_N) -> list:
    """funds_data.top_holdings, then t.info['holdings']. Returns [] if neither has data."""
    # funds_data.top_holdings
    try:
        fd = yf.Ticker(ticker).funds_data
        th = getattr(fd, "top_holdings", None) if fd is not None else None
        if th is not None and not (hasattr(th, "empty") and th.empty):
            cols = list(th.columns)
            log.info(f"    top_holdings columns: {cols}")
            results = []
            for idx, row in th.head(max_holdings).iterrows():
                name = ""
                for c in ("Name", "holdingName", "name", "security"):
                    try:
                        name = safe_str(row[c])
                        if name:
                            break
                    except (KeyError, TypeError):
                        pass
                name = name or safe_str(idx)
                weight = 0.0
                for c in ("Holding Percent", "holdingPercent", "percent",
                          "weight", "Weight", "pct", "Percent"):
                    try:
                        weight = safe_weight(row[c])
                        if weight > 0:
                            break
                    except (KeyError, TypeError):
                        pass
                results.append({"ticker": safe_str(idx) or "—", "name": name[:40],
                                "weight_pct": weight})
            if results:
                log.info(f"    ETF holdings (funds_data): {len(results)} for {ticker}")
                return results
    except Exception as e:
        log.warning(f"    funds_data failed for {ticker}: {e}")

    # t.info["holdings"]
    try:
        holdings = yf.Ticker(ticker).info.get("holdings") or []
        results = []
        for h in holdings[:max_holdings]:
            raw_w = h.get("holdingPercent", 0)
            if isinstance(raw_w, dict):
                raw_w = raw_w.get("raw", 0)
            results.append({
                "ticker": safe_str(h.get("symbol") or h.get("ticker") or "—"),
                "name": safe_str(h.get("holdingName") or h.get("name") or "")[:40],
                "weight_pct": safe_weight(raw_w),
            })
        if results:
            log.info(f"    ETF holdings (t.info): {len(results)} for {ticker}")
            return results
    except Exception as e:
        log.warning(f"    t.info holdings failed for {ticker}: {e}")
    return []
