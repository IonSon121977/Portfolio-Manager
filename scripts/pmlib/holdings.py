"""
holdings.py -- share counts come from the HOLDINGS GitHub Secret, not from the public repo.

HOLDINGS is a JSON object {"TICKER": shares, ...}. Tickers in portfolio_config.json that
are not in it get 0 shares (watchlist). load_config() applies it; save_config() then never
writes share counts back to portfolio_config.json.

Safe migration: while the secret is missing (or not valid JSON), share counts are still
read from portfolio_config.json and NOT removed from it, so nothing breaks; a data-health
warning says that the share counts are still public.
"""

import json
import logging
import math

log = logging.getLogger("portfolio")

SOURCE_KEY = "_holdings_source"      # in-memory marker only, never saved


def apply_holdings(cfg: dict, raw) -> str:
    """Set every holding's shares from the secret. Returns "secret", "config" or "invalid-secret"."""
    if not raw or not str(raw).strip():
        cfg[SOURCE_KEY] = "config"
        return "config"
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
        clean = {}
        for i, (t, v) in enumerate(data.items(), 1):      # the log is public: no tickers, no values
            try:
                n = float(v)
            except (ValueError, TypeError):
                # not Python's message: it quotes the value
                raise ValueError("entry no. " + str(i) + " is not a plain number like 12.5") from None
            if not math.isfinite(n):
                raise ValueError("entry no. " + str(i) + " is not a finite number")
            if n < 0:
                raise ValueError("entry no. " + str(i) + " is negative")
            clean[str(t).strip()] = int(n) if n == int(n) else n
    except (ValueError, TypeError) as e:
        log.error("HOLDINGS secret is not valid (" + str(e) + ") - using shares from portfolio_config.json")
        cfg[SOURCE_KEY] = "invalid-secret"
        return "invalid-secret"

    known = set()
    for h in cfg.get("portfolio", {}).get("stocks", []) + cfg.get("portfolio", {}).get("etfs", []):
        t = (h.get("ticker") or "").strip()
        known.add(t)
        h["shares"] = clean.get(t, 0)
    unknown = sorted(set(clean) - known)
    if unknown:
        log.warning("HOLDINGS has " + str(len(unknown)) + " ticker(s) that are not in portfolio_config.json (ignored)")
    cfg[SOURCE_KEY] = "secret"
    return "secret"


def strip_for_saving(safe_cfg: dict, on_github: bool) -> None:
    """Remove the in-memory marker; on GitHub also drop share counts that came from the secret."""
    source = safe_cfg.pop(SOURCE_KEY, "config")
    if on_github and source == "secret":
        for h in safe_cfg.get("portfolio", {}).get("stocks", []) + safe_cfg.get("portfolio", {}).get("etfs", []):
            h.pop("shares", None)


def holdings_issues(cfg: dict, on_github: bool) -> list:
    """Data-health issues (same shape as pmlib.health._issue) about where the shares come from."""
    source = cfg.get(SOURCE_KEY, "config")
    if not on_github or source == "secret":
        return []
    if source == "invalid-secret":
        msg = ("HOLDINGS secret is not valid JSON - share counts are still read from "
               "portfolio_config.json, which is public.")
    else:
        msg = ("HOLDINGS secret is not set - share counts are still read from "
               "portfolio_config.json, which is public.")
    return [{"key": "holdings-secret", "scope": "snapshot", "message": msg}]
