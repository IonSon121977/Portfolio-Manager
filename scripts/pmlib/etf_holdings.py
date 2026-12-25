"""
etf_holdings.py -- picks the best available source for an ETF's holdings.

Order: iShares workbook -> its last cached copy; SSGA workbook -> its last cached copy;
then yfinance top 10. The cache (etf_holdings_cache.json) keeps the last successful download
of each iShares / SSGA ETF: top holdings + sector / currency / country split.
get_etf_holdings_with_meta() also reports WHERE the data came from, so the dashboard can
show "iShares, as of ..." / "cached, as of ..." / "yfinance (top 10 only)".
For iShares and SSGA, meta also carries "breakdown": the sector / currency / country split
(price_digest moves it to the ETF row; compute_exposure uses it), and after a download
"all_holdings": every holding, for the ETF overlap only (never saved).
"""

from datetime import date

from .core import log
from .etf_common import (ALL_HOLDINGS, ETF_TOP_N, ISHARES_PRODUCTS, SSGA_PRODUCTS, _etf_cache_load,
                         _etf_cache_store)
from .etf_ishares import get_ishares_data
from .etf_ssga import get_ssga_data
from .etf_yfinance import get_yfinance_holdings


def _meta(source: str, as_of: str = "", full: bool = True) -> dict:
    return {"source": source, "as_of": as_of or date.today().isoformat(), "full_list": full}


def _from_cache(ticker: str, provider: str, max_holdings: int):
    """Last successful download (holdings + split) of an iShares / SSGA ETF, or None."""
    cached = _etf_cache_load().get(ticker)
    if not (cached and cached.get("holdings")):
        log.warning(f"    no cached holdings for {ticker} — falling back to yfinance")
        return None
    log.info(f"    using cached {provider} holdings for {ticker} "
             f"({len(cached['holdings'])} positions, as of {cached.get('as_of')})")
    return (cached["holdings"][:max_holdings],
            dict(_meta(provider.lower() + "-cache", cached.get("as_of")),
                 breakdown=cached.get("breakdown")))


def get_etf_holdings_with_meta(ticker: str, max_holdings: int = ETF_TOP_N,
                               use_cache: bool = True) -> tuple:
    """-> (holdings, meta) with meta = {source, as_of, full_list[, breakdown]}."""
    if ticker in ISHARES_PRODUCTS:
        try:
            every, breakdown = get_ishares_data(ticker, ALL_HOLDINGS)
            results = every[:max_holdings]
            if results:
                log.info(f"    iShares: {len(results)} holdings for {ticker}" +
                         (f", {len(breakdown.get('sectors') or {})} sectors / "
                          f"{len(breakdown.get('currencies') or {})} currencies / "
                          f"{len(breakdown.get('countries') or {})} countries" if breakdown
                          else ", no sector / currency split"))
                _etf_cache_store(ticker, results, breakdown)
                return results, dict(_meta("ishares"), breakdown=breakdown, all_holdings=every)
            log.warning(f"    iShares returned 0 usable rows for {ticker}")
        except Exception as e:
            log.warning(f"    iShares failed for {ticker}: {e}")
        got = _from_cache(ticker, "iShares", max_holdings) if use_cache else None
        if got:
            return got

    if ticker in SSGA_PRODUCTS:
        try:
            every, breakdown = get_ssga_data(ticker, ALL_HOLDINGS)
            results = every[:max_holdings]
            if results:
                log.info(f"    SSGA xlsx: {len(results)} holdings for {ticker}" +
                         (f", {len((breakdown or {}).get('countries') or {})} countries"
                          if breakdown else ", no sector / currency split"))
                _etf_cache_store(ticker, results, breakdown)
                return results, dict(_meta("ssga"), breakdown=breakdown, all_holdings=every)
            log.warning(f"    SSGA xlsx returned 0 usable rows for {ticker}")
        except Exception as e:
            log.warning(f"    SSGA xlsx failed for {ticker}: {e}")
        got = _from_cache(ticker, "SSGA", max_holdings) if use_cache else None
        if got:
            return got

    results = get_yfinance_holdings(ticker, max_holdings)
    if results:
        return results, _meta("yfinance", full=len(results) > 10)
    log.warning(f"    No ETF holdings data found for {ticker}")
    return [], _meta("none", full=False)


def get_etf_holdings(ticker: str, max_holdings: int = ETF_TOP_N, use_cache: bool = True) -> list:
    """Backward-compatible: holdings only."""
    return get_etf_holdings_with_meta(ticker, max_holdings, use_cache)[0]
