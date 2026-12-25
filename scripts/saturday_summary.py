#!/usr/bin/env python3
"""
saturday_summary.py - Triggered every Saturday at 10:00 CET

Sends weekly roundup email:
  - Portfolio total + week-over-week change
  - What changed this week (grades, targets, new dates, movers, data problems)
  - 1-week / 1-month change per stock and ETF
  - Top movers of the week (by 1-week change in EUR)
  - Analyst rating changes from past 5 days
  - News from past 5 days
  - Next week: earnings, dividends, splits
"""

import sys
from pathlib import Path
from datetime import datetime, timedelta, date

sys.path.insert(0, str(Path(__file__).parent))
from shared import (
    load_config, load_json, save_json, append_alert, send_email,
    SNAPSHOT_F, INTEL_F, DATA_DIR,
    get_earnings_calendar, get_dividends, get_stock_splits,
    saturday_summary_html, next_week_calendar_html,
    log
)
from pmlib.assets import asset_kind, etf_tickers_from_config   # noqa: E402
from pmlib.earnings_alerts import estimate_currency        # noqa: E402
from pmlib.public_data import restore_values                    # noqa: E402
from pmlib.weekly_changes import (                              # noqa: E402
    build_state, pick_previous, compare, what_changed_html,
)

WEEKLY_STATE_F = DATA_DIR / "weekly_state.json"
FUND_F         = DATA_DIR / "fundamentals.json"
HEALTH_F       = DATA_DIR / "health.json"


def what_changed(cfg: dict, snapshot: dict, intel_data: dict,
                 earnings_4w: list, dividends_4w: list) -> dict:
    """Compare this Saturday with the previous one and store this week's state."""
    today  = date.today()
    names  = {h["ticker"]: h.get("name", h["ticker"])
              for h in cfg["portfolio"]["stocks"] + cfg["portfolio"]["etfs"] if h.get("ticker")}
    stored = load_json(WEEKLY_STATE_F, {})
    prev   = pick_previous(stored, today)
    cur    = build_state(intel_data, load_json(FUND_F, {"holdings": []}),
                         earnings_4w, dividends_4w, today)
    result = compare(prev, cur, earnings_4w, dividends_4w, snapshot,
                     load_json(HEALTH_F, {}), names)
    save_json(WEEKLY_STATE_F, {"current": cur, "previous": prev})
    log.info("  What changed: " + ("baseline saved" if result["baseline"] else
             str(len(result["grade_changes"])) + " grade, " + str(len(result["target_changes"])) +
             " target, " + str(len(result["new_dates"])) + " new date(s)"))
    return result


def next_weekday_range():
    today       = date.today()
    days_to_mon = (7 - today.weekday()) % 7 or 7
    next_mon    = today + timedelta(days=days_to_mon)
    next_fri    = next_mon + timedelta(days=4)
    return next_mon.isoformat(), next_fri.isoformat()


def fmt_date(d: str) -> str:
    try:
        return datetime.strptime(d, "%Y-%m-%d").strftime("%a %d %b")
    except Exception:
        return d


def build_week_movements(snapshot: dict) -> list:
    """
    Movers by 1-week change in EUR (chg_1w_pct, the same number as the dashboard and the
    1W column). The price a week ago is derived from it, so it includes the currency effect.
    """
    moves = []
    for s in snapshot.get("stocks", []) + snapshot.get("etfs", []):
        chg, p_now = s.get("chg_1w_pct"), s.get("price_eur")
        if "error" in s or s.get("stale") or chg is None or not p_now or chg <= -100:
            continue
        moves.append({
            "ticker":   s["ticker"],
            "name":     s.get("name", s["ticker"]),
            "from_eur": round(p_now / (1 + chg / 100), 2),
            "to_eur":   round(p_now, 2),
            "move_pct": round(chg, 2),
        })
    return sorted(moves, key=lambda x: abs(x["move_pct"]), reverse=True)


def fetch_calendars(cfg: dict) -> tuple:
    """
    One pass over all tickers (this used to be three passes, ~65 s).

    Earnings and dividends are fetched for the next 4 weeks; the next-week lists are
    filtered from those. Only single stocks are asked for earnings / dividends: Yahoo has
    none for ETFs, crypto or futures and answered every such request with a 404.
    Splits (next week) are still checked for every ticker - that call never 404s.

    Returns (next_week_calendar, earnings_4w, dividends_4w).
    """
    next_mon, next_fri = next_weekday_range()
    from_4w = date.today().isoformat()
    to_4w   = (date.today() + timedelta(weeks=4)).isoformat()
    etfs    = etf_tickers_from_config(cfg)
    fund    = {r.get("ticker"): r for r in load_json(FUND_F, {}).get("holdings", [])}

    earnings_4w  = []
    dividends_4w = []
    splits_all   = []

    log.info("  Next week: " + next_mon + " -> " + next_fri +
             "   4 weeks: " + from_4w + " -> " + to_4w)

    for h in cfg["portfolio"]["stocks"] + cfg["portfolio"]["etfs"]:
        ticker = (h.get("ticker") or "").strip()
        name   = h.get("name", ticker)
        if not ticker:
            continue

        kind = asset_kind(ticker, etfs)
        if kind == "stock":
            log.info("    " + ticker)
            for e in get_earnings_calendar(ticker, from_date=from_4w, to_date=to_4w):
                code, note = estimate_currency(fund.get(ticker) or {})
                earnings_4w.append(dict(e, ticker=ticker, name=name, currency=code,
                                        currency_note=note))
            for d in get_dividends(ticker, from_date=from_4w, to_date=to_4w):
                dividends_4w.append(dict(d, ticker=ticker, name=name))
        else:
            log.info("    " + ticker + " (" + kind + ": splits only)")

        for sp in get_stock_splits(ticker, from_date=next_mon, to_date=next_fri):
            splits_all.append(dict(sp, ticker=ticker, name=name))

    earnings_4w.sort(key=lambda x: x.get("date", ""))
    dividends_4w.sort(key=lambda x: x.get("ex_date", ""))
    splits_all.sort(key=lambda x: x.get("date", ""))

    def _next_week(rows, key):
        return [r for r in rows if next_mon <= (r.get(key) or "") <= next_fri]

    calendar = {
        "earnings":  _next_week(earnings_4w, "date"),
        "dividends": _next_week(dividends_4w, "ex_date"),
        "splits":    splits_all,
        "next_mon":  next_mon,
        "next_fri":  next_fri,
    }
    log.info(
        "  Next week: " + str(len(calendar["earnings"])) + " earnings, " +
        str(len(calendar["dividends"])) + " dividends, " +
        str(len(splits_all)) + " splits"
    )
    log.info("  4 weeks:   " + str(len(earnings_4w)) + " earnings, " +
             str(len(dividends_4w)) + " dividends")
    return calendar, earnings_4w, dividends_4w


def main():
    log.info("=== Saturday Weekly Summary ===")
    cfg = load_config()
    snapshot   = load_json(SNAPSHOT_F, {"stocks": [], "etfs": []})
    intel_data = load_json(INTEL_F, {"holdings": []})
    # snapshot.json is public (no shares / EUR values): rebuild them from the HOLDINGS secret.
    # The portfolio week change now comes from each position's 1-week change.
    restore_values(snapshot, cfg)
    log.info("  Portfolio 1W change available: " + ("yes" if snapshot.get("week_start_eur") else "no"))

    week_movements = build_week_movements(snapshot)
    log.info(str(len(week_movements)) + " movers computed")

    log.info("--- Fetching earnings / dividend / split calendar ---")
    calendar, earnings_calendar_4w, dividend_calendar_4w = fetch_calendars(cfg)
    next_mon = calendar["next_mon"]
    next_fri = calendar["next_fri"]



    log.info("--- What changed this week ---")
    changes = what_changed(cfg, snapshot, intel_data, earnings_calendar_4w, dividend_calendar_4w)

    log.info("--- Building and sending Saturday email ---")
    past_html = saturday_summary_html(snapshot, intel_data, week_movements)
    stocks_marker = "<h2 style='font-size:14px;color:#f0f2f5;margin:0 0 10px'>Stocks</h2>"
    past_html = past_html.replace(stocks_marker, what_changed_html(changes) + stocks_marker, 1)
    cal_html  = next_week_calendar_html(calendar, fmt_date(next_mon), fmt_date(next_fri))

    news_marker   = "<h2 style='font-size:14px;color:#f0f2f5;margin:24px 0 12px'>News This Week</h2>"
    footer_marker = "<p style='color:#4a5568;font-size:10px;margin-top:24px'>"

    if news_marker in past_html:
        combined_html = past_html.replace(news_marker, cal_html + news_marker, 1)
    else:
        combined_html = past_html.replace(footer_marker, cal_html + footer_marker, 1)

    now_label = datetime.utcnow().strftime("%d %b %Y")
    sent = send_email(
        "Weekly Summary - " + now_label,
        combined_html,
        cfg
    )
    if sent:
        append_alert(
            "weekly_summary", "",
            "Weekly summary sent - " +
            str(len(calendar["earnings"])) + " earnings, " +
            str(len(calendar["dividends"])) + " dividends, " +
            str(len(calendar["splits"])) + " splits next week"
        )

   # Save weekly_report.json for the dashboard
    WEEKLY_F = DATA_DIR / "weekly_report.json"

    # Deduplicate by ticker — keep all events per ticker (bug fix: dict overwrite)
    earn_map = {}
    for e in calendar["earnings"]:
        earn_map.setdefault(e["ticker"], []).append(e)

    div_map = {}
    for d in calendar["dividends"]:
        div_map.setdefault(d["ticker"], []).append(d)

    split_map = {}
    for s in calendar["splits"]:
        split_map.setdefault(s["ticker"], []).append(s)

    save_json(WEEKLY_F, {
      "week_from":          fmt_date(next_mon),
      "week_to":            fmt_date(next_fri),
      "week_from_iso":      next_mon,
      "week_to_iso":        next_fri,
      "earnings":           earn_map,
      "dividends":          div_map,
      "splits":             split_map,
      "ipos":               [],
      "earnings_calendar":  earnings_calendar_4w,
      "dividend_calendar":  dividend_calendar_4w,
      "what_changed":       changes,
      "generated":          datetime.utcnow().isoformat(),
    })
    log.info("Weekly report JSON saved -> " + str(WEEKLY_F))
    log.info("=== Done ===")


if __name__ == "__main__":
    main()

