import math
from datetime import date
from .core import DATA_DIR, load_json, log, save_json


# Holdings kept per ETF (owner's choice, Dec 2026: 30). Shown on the ETF Holdings tab and used for
# the companies "via ETFs" in the exposure. The provider files have every holding; Yahoo's
# fallback gives at most 10.
ETF_TOP_N = 30
ALL_HOLDINGS = 100_000     # "no limit": the ETF overlap needs every holding

# iShares product ID map (module level so scripts/refresh_etf_holdings.py can use it).
# SXRV.DE (iShares NASDAQ 100) removed Dec 2026 (owner no longer follows it); to add it back:
#   "SXRV.DE": ("253741", "ishares-nasdaq-100-ucits-etf", "SXRV"),
ISHARES_PRODUCTS = {
    "EUNK.DE": ("251861", "ishares-core-msci-europe-ucits-etf-eur-acc",           "EUNK"),
    "IS3N.DE": ("264659", "ishares-core-msci-em-imi-ucits-etf",                   "IS3N"),
    "QDVE.DE": ("280510", "ishares-s-p-500-information-technology-sector-ucits-etf","QDVE"),
    "SEMI.AS": ("319084", "ishares-msci-global-semiconductors-ucits-etf",          "SEMI"),
}


ETF_CACHE_F = DATA_DIR / "etf_holdings_cache.json"


def _etf_cache_load() -> dict:
    return load_json(ETF_CACHE_F, {})


def _etf_cache_store(ticker: str, holdings: list, breakdown: dict = None) -> None:
    """Remember the last full holdings list (and sector / currency split) downloaded."""
    try:
        cache = _etf_cache_load()
        cache[ticker] = {"as_of": date.today().isoformat(), "holdings": holdings}
        if breakdown:
            cache[ticker]["breakdown"] = breakdown
        save_json(ETF_CACHE_F, cache)
    except Exception as e:
        log.warning(f"    could not write ETF holdings cache: {e}")


# SSGA/SPDR daily holdings workbooks
SSGA_PRODUCTS = {
    "SPYY.DE": "https://www.ssga.com/at/en_gb/intermediary/library-content/products/fund-data/etfs/emea/holdings-daily-emea-en-spyy-gy.xlsx",
}


def safe_weight(val) -> float:
    """Weight in percent. Strings are taken as-is (already percent); floats <= 1.0 are fractions."""
    try:
        if isinstance(val, dict):
            val = val.get("raw") or val.get("fmt", "0")
        if isinstance(val, str):
            val = val.strip().rstrip("%").replace(",", "")
            return round(float(val), 2)
        f = float(val)
        if math.isnan(f):
            return 0.0
        return round(f * 100, 2) if f <= 1.0 else round(f, 2)
    except (TypeError, ValueError):
        return 0.0


def safe_str(val, fallback: str = "") -> str:
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return fallback
    return str(val).strip()
