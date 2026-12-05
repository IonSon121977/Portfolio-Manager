"""
assets.py -- what kind of instrument is a ticker?

Yahoo has no analyst ratings for ETFs, crypto, commodities or indices; asking anyway just
produces 404s in the log and slows every run down.
"""

import re

_CRYPTO = re.compile(r"^[A-Z0-9]{2,10}-(USD|EUR|USDT|GBP)$")


def asset_kind(ticker: str, etf_tickers=()) -> str:
    """'stock' | 'etf' | 'crypto' | 'commodity' | 'index'."""
    t = (ticker or "").strip().upper()
    if t in {e.upper() for e in etf_tickers}:
        return "etf"
    if t.endswith("=F"):                 # futures: GC=F, SI=F, CL=F ...
        return "commodity"
    if t.endswith("=X"):                 # currency pairs
        return "commodity"
    if t.startswith("^"):
        return "index"
    if _CRYPTO.match(t):
        return "crypto"
    return "stock"


def has_analyst_coverage(kind: str) -> bool:
    """Only single stocks have broker ratings / analyst consensus on Yahoo."""
    return kind == "stock"


def etf_tickers_from_config(cfg: dict) -> list:
    return [h.get("ticker", "") for h in cfg.get("portfolio", {}).get("etfs", []) if h.get("ticker")]
