"""
etf_holdings.py -- picks the best available source for an ETF's holdings.

Order: iShares workbook -> last cached full list -> SSGA workbook -> yfinance top 10.
get_etf_holdings_with_meta() also reports WHERE the data came from, so the dashboard can
show "iShares, as of ..." / "cached, as of ..." / "yfinance (top 10 only)".
"""

from datetime import date

from .core import log
from .etf_common import (ISHARES_PRODUCTS, SSGA_PRODUCTS, _etf_cache_load, _etf_cache_store)
from .etf_ishares import get_ishares_holdings
from .etf_ssga import get_ssga_holdings
from .etf_yfinance import get_yfinance_holdings


def _meta(source: str, as_of: str = "", full: bool = True) -> dict:
    return {"source": source, "as_of": as_of or date.today().isoformat(), "full_list": full}


def get_etf_holdings_with_meta(ticker: str, max_holdings: int = 25,
                               use_cache: bool = True) -> tuple:
    """-> (holdings, meta) with meta = {source, as_of, full_list}."""
    if ticker in ISHARES_PRODUCTS:
        try:
            results = get_ishares_holdings(ticker, max_holdings)
            if results:
                log.info(f"    iShares: {len(results)} holdings for {ticker}")
                _etf_cache_store(ticker, results)
                return results, _meta("ishares")
            log.warning(f"    iShares returned 0 usable rows for {ticker}")
        except Exception as e:
            log.warning(f"    iShares failed for {ticker}: {e}")
        if use_cache:
            cached = _etf_cache_load().get(ticker)
            if cached and cached.get("holdings"):
                log.info(f"    using cached iShares holdings for {ticker} "
                         f"({len(cached['holdings'])} positions, as of {cached.get('as_of')})")
                return cached["holdings"][:max_holdings], _meta("ishares-cache", cached.get("as_of"))
        log.warning(f"    no cached holdings for {ticker} — falling back to yfinance")

    if ticker in SSGA_PRODUCTS:
        try:
            results = get_ssga_holdings(ticker, max_holdings)
            if results:
                log.info(f"    SSGA xlsx: {len(results)} holdings for {ticker}")
                return results, _meta("ssga")
            log.warning(f"    SSGA xlsx returned 0 usable rows for {ticker}")
        except Exception as e:
            log.warning(f"    SSGA xlsx failed for {ticker}: {e} — falling back to yfinance")

    results = get_yfinance_holdings(ticker, max_holdings)
    if results:
        return results, _meta("yfinance", full=len(results) > 10)
    log.warning(f"    No ETF holdings data found for {ticker}")
    return [], _meta("none", full=False)


def get_etf_holdings(ticker: str, max_holdings: int = 25, use_cache: bool = True) -> list:
    """Backward-compatible: holdings only."""
    return get_etf_holdings_with_meta(ticker, max_holdings, use_cache)[0]
