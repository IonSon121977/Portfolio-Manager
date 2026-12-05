#!/usr/bin/env python3
"""
intelligence.py - Triggered multiple times daily by GitHub Actions

For every holding in the portfolio (stocks + ETFs):
  1. Analyst rating changes (last 7 days) — broker-by-broker upgrades/downgrades
     Works for US tickers and major European names via Yahoo Finance.
     Falls back to synthesised entries from monthly consensus for EU mid-caps.
  2. Analyst consensus — monthly buy/hold/sell counts (works for all exchanges)
  3. Sends immediate email on new rating changes today
  4. Sends ONE email per run when a consensus grade flips (Buy / Hold / Sell)
"""

import sys
from pathlib import Path
from datetime import datetime

sys.path.insert(0, str(Path(__file__).parent))
from shared import (                                   # noqa: E402
    load_config, save_json, load_json, INTEL_F,
    get_analyst_upgrades, get_analyst_consensus, get_company_news,
    append_alert, send_email, rating_change_html, log,
)
from pmlib.assets import asset_kind, etf_tickers_from_config, has_analyst_coverage   # noqa: E402
from pmlib.health import intelligence_issues, update_health                          # noqa: E402
from pmlib.ratings_history import merge_ratings                                       # noqa: E402
from pmlib.consensus_alerts import (                                                  # noqa: E402
    grade_of, grade_change, change_message, consensus_change_html,
)

RATINGS_DAYS_BACK = 7


def update_ratings(entry: dict, ticker: str, now: datetime) -> list:
    """Fetch broker rating rows, merge them into entry['ratings'], return rows worth an alert."""
    fetched = get_analyst_upgrades(ticker, days_back=RATINGS_DAYS_BACK)
    entry["ratings"], alerts = merge_ratings(entry.get("ratings", []), fetched, now)
    entry["new_ratings"] = alerts
    return alerts


def send_rating_alerts(ticker: str, name: str, alerts: list, cfg: dict) -> None:
    for r in alerts:
        log.info("  NEW RATING: " + ticker + " " + r.get("firm", "") + " -> " + r.get("to_grade", ""))
        append_alert("rating_change", ticker,
                     r.get("firm", "") + ": " + (r.get("from_grade") or "--") + " -> " + r.get("to_grade", ""))
        send_email("[RATING] " + ticker + " " + r.get("action", "").upper() + " -> " + r.get("to_grade", ""),
                   rating_change_html(ticker, name, [r]), cfg)


def update_consensus(entry: dict, ticker: str) -> None:
    consensus = get_analyst_consensus(ticker)
    if consensus:
        entry["consensus"] = consensus
        log.info("    " + ticker + " consensus: " + str(consensus.get("latest", {}).get("grade", "?")) +
                 " trend=" + str(consensus.get("trend", "?")))
    elif "consensus" not in entry:
        entry["consensus"] = {}              # keep the previous consensus if the fetch returned nothing


def send_consensus_alerts(changes: list, cfg: dict) -> None:
    """All consensus grade changes of one run -> alert log entries + ONE e-mail."""
    if not changes:
        return
    for c in changes:
        log.info("  CONSENSUS CHANGE: " + c["ticker"] + " " + c["from_grade"] + " -> " + c["to_grade"])
        append_alert("consensus_change", c["ticker"], change_message(c))
    names = ", ".join(c["ticker"] + " " + c["to_grade"] for c in changes)
    send_email("[CONSENSUS] " + str(len(changes)) + " grade change(s): " + names,
               consensus_change_html(changes), cfg)


def main():
    log.info("=== Intelligence run ===")
    cfg        = load_config()
    intel_data = load_json(INTEL_F, {"holdings": []})
    existing   = {h["ticker"]: h for h in intel_data.get("holdings", [])}
    now        = datetime.utcnow()
    etfs       = etf_tickers_from_config(cfg)

    updated = []
    consensus_changes = []
    for h in cfg["portfolio"]["stocks"] + cfg["portfolio"]["etfs"]:
        ticker = (h.get("ticker") or "").strip()
        name   = h.get("name", ticker)
        if not ticker:
            continue
        entry = existing.get(ticker, {"ticker": ticker, "name": name, "ratings": []})
        entry["name"] = name

        # Broker ratings and consensus exist only for single stocks; ETFs, crypto, futures
        # and indices would just produce 404s.
        kind = asset_kind(ticker, etfs)
        if has_analyst_coverage(kind):
            log.info("  Broker ratings: " + ticker)
            send_rating_alerts(ticker, name, update_ratings(entry, ticker, now), cfg)
            log.info("  Analyst consensus: " + ticker)
            old_grade = grade_of(entry.get("consensus"))
            update_consensus(entry, ticker)
            change = grade_change(ticker, name, old_grade, entry.get("consensus"))
            if change:
                consensus_changes.append(change)
        else:
            log.info("  " + ticker + ": " + kind + " - no analyst ratings, skipped")
            entry["new_ratings"] = []
            entry.setdefault("consensus", {})

        log.info("  News: " + ticker)
        entry["news"] = get_company_news(ticker, days_back=3, max_articles=6, holding_name=name)
        log.info("    " + ticker + ": " + str(len(entry["news"])) + " article(s)")
        updated.append(entry)

    send_consensus_alerts(consensus_changes, cfg)

    result = {"holdings": updated, "updated": now.strftime("%Y-%m-%d")}
    save_json(INTEL_F, result)
    log.info("Intelligence saved -> " + str(INTEL_F))

    update_health("intelligence", intelligence_issues(result), cfg)
    log.info("=== Done ===")


if __name__ == "__main__":
    main()
