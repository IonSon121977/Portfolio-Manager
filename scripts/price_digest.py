#!/usr/bin/env python3
"""
price_digest.py - Two modes, controlled by DIGEST_MODE env var

  DIGEST_MODE=full      - fetch all holdings, send digest email, check earnings dates
  DIGEST_MODE=movement  - fetch all holdings, check movements, 52W levels and earnings
                          dates, no digest email
"""

import os
import sys
from pathlib import Path
from datetime import datetime, date

sys.path.insert(0, str(Path(__file__).parent))
from pmlib.performance import get_period_changes   # noqa: E402
from shared import (
    load_config, save_config, save_json, load_json,
    SNAPSHOT_F, DATA_DIR,
    get_stock_data, get_company_news, to_eur,
    append_alert, send_email,
    digest_html, news_digest_html, _BASE, log
)
from pmlib.etf_holdings import get_etf_holdings_with_meta   # noqa: E402
from pmlib.health import snapshot_issues, update_health     # noqa: E402
from pmlib.prices import fx_issues, fx_rates_used        # noqa: E402
from pmlib.holdings import holdings_issues                  # noqa: E402
from pmlib.private_file import publish as publish_private   # noqa: E402
from pmlib.public_data import portfolio_view, split_private  # noqa: E402
from pmlib.earnings_alerts import check_earnings_alerts    # noqa: E402
from pmlib.etf_overlap import overlap_pairs                # noqa: E402
from pmlib.fx_effect import etf_fx_split                     # noqa: E402

ALERTED_52W_F  = DATA_DIR / "52w_alerted_today.json"


def _log_quote(data: dict, extra: str = "") -> None:
    """One log line per quote. A stale quote is a WARNING, never a plain 'OK'."""
    # No position value / share count here: Actions logs of a public repo are public.
    line = ("EUR " + str(data["price_eur"]) + "  (" + "{:+.2f}".format(data["change_pct"]) + "%)" +
            extra)
    if data.get("stale"):
        log.warning("    STALE " + line + "  <- " + data.get("stale_reason", ""))
    else:
        log.info("    OK  " + line)


def _value_eur(data: dict, shares) -> float:
    """
    Position value from the unrounded EUR price. Multiplying the cent-rounded price_eur by
    the share count made the total differ from fundamentals.py (e.g. 200 shares x 0.005).
    """
    if data.get("price_native") is not None and data.get("currency"):
        return round(to_eur(data["price_native"], data["currency"]) * shares, 2)
    return round((data.get("price_eur") or 0) * shares, 2)


def build_snapshot(cfg: dict) -> dict:
    snapshot = {
        "stocks":    [],
        "etfs":      [],
        "total_eur": 0.0,
        "timestamp": datetime.utcnow().isoformat()
    }

    log.info("--- Stocks ---")
    for holding in cfg["portfolio"]["stocks"]:
        if not holding.get("ticker"):
            continue
        data = get_stock_data(holding)
        data["shares"]    = holding.get("shares", 0)
        data["value_eur"] = _value_eur(data, data["shares"])
        data.update(get_period_changes(data))      # day / 1W / 1M change in EUR
        snapshot["stocks"].append(data)
        if "error" not in data:
            snapshot["total_eur"] += data["value_eur"]
            _log_quote(data)
        else:
            log.warning("    FAIL " + data["error"])

    log.info("--- ETFs ---")
    full_lists = {}                               # every holding, for the ETF overlap; not saved
    for holding in cfg["portfolio"]["etfs"]:
        if not holding.get("ticker"):
            continue
        data = get_stock_data(holding)
        data["shares"]    = holding.get("shares", 0)
        data["value_eur"] = _value_eur(data, data["shares"])
        data.update(get_period_changes(data))      # 1W / 1M change in EUR
        # Fetch top holdings for the ETF holdings tab
        data["holdings"], data["holdings_meta"] = get_etf_holdings_with_meta(data["ticker"])
        full_lists[data["ticker"]] = data["holdings_meta"].pop("all_holdings", None)
        data["breakdown"] = data["holdings_meta"].pop("breakdown", None)   # sector / currency split
        data.update(etf_fx_split(data))   # currency effect estimated from the holdings' currencies
        snapshot["etfs"].append(data)
        if "error" not in data:
            snapshot["total_eur"] += data["value_eur"]
            _log_quote(data, "  holdings=" + str(len(data["holdings"])) +
                       " (" + data["holdings_meta"]["source"] + ")")
        else:
            log.warning("    FAIL " + data["error"])

    snapshot["etf_overlap"] = overlap_pairs(full_lists, list(full_lists),
                                            load_json(SNAPSHOT_F, {}).get("etf_overlap"))
    snapshot["total_eur"] = round(snapshot["total_eur"], 2)
    return snapshot


def check_movements(snapshot: dict, cfg: dict) -> int:
    """
    Alert when a price is +- threshold % away from the PREVIOUS CLOSE (in EUR, incl. currency), so it
    does not matter when GitHub starts the runs. Again only after another 1 % since the last check.
    """
    threshold   = cfg["alerts"].get("movement_threshold_pct", 3.0)
    limit       = "{:g}%".format(threshold)
    last_prices = cfg.get("last_prices", {})
    last_closes = cfg.get("last_closes", {})      # previous close used at the last check: a new one = new day

    movement_alerts = []

    for item in snapshot["stocks"] + snapshot["etfs"]:
        if "error" in item or item.get("stale") or not item.get("price_eur"):
            continue
        ticker    = item["ticker"]
        price_now = item["price_eur"]
        day_pct   = item.get("chg_day_pct")
        if day_pct is None:                       # no exchange rate for the day before
            day_pct = item.get("change_pct")

        if day_pct is not None and day_pct > -100:
            close     = price_now / (1 + day_pct / 100)
            new_day   = last_closes.get(ticker) != item.get("prev_close")
            prev_call = last_prices.get(ticker) or close
            move_from_close = day_pct
            move_from_last  = ((price_now - prev_call) / prev_call) * 100
            # yesterday's distance from yesterday's close says nothing about today
            prev_from_close = 0.0 if new_day else ((prev_call - close) / close) * 100

            just_crossed_up   = prev_from_close <  threshold and move_from_close >=  threshold
            just_crossed_down = prev_from_close > -threshold and move_from_close <= -threshold

            up_alert   = move_from_close >=  threshold and (move_from_last >= 1.0  or just_crossed_up)
            down_alert = move_from_close <= -threshold and (move_from_last <= -1.0 or just_crossed_down)

            if up_alert or down_alert:
                direction    = "UP" if up_alert else "DOWN"
                just_crossed = just_crossed_up or just_crossed_down
                msg = (
                    ticker + " " + direction +
                    (" [CROSSED " + limit + "]" if just_crossed else "") +
                    " | vs previous close: " + "{:+.1f}".format(move_from_close) + "%" +
                    " | vs last check: " + "{:+.1f}".format(move_from_last) + "%" +
                    " (previous close EUR " + "{:.2f}".format(close) +
                    ", last EUR " + "{:.2f}".format(prev_call) +
                    ", now EUR " + "{:.2f}".format(price_now) + ")"
                )
                log.info("  MOVE ALERT: " + msg)
                append_alert("movement", ticker, msg)
                movement_alerts.append({
                    "ticker":            ticker,
                    "name":              item.get("name", ticker),
                    "price_now":         price_now,
                    "price_close":       close,
                    "price_prev":        prev_call,
                    "move_from_close": move_from_close,
                    "move_from_last":    move_from_last,
                    "direction":         direction,
                    "just_crossed":      just_crossed,
                })

        last_prices[ticker] = price_now
        last_closes[ticker] = item.get("prev_close")

    cfg["last_prices"] = last_prices
    cfg["last_closes"] = last_closes
    cfg.pop("morning_prices", None)               # baseline until Dec 2026, no longer used
    save_config(cfg)

    if not movement_alerts:
        log.info("  No movement alerts")
        return 0

    # Build movement alert email
    now  = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    html = "<div style='" + _BASE + "'>"
    html += (
        "<h1 style='font-size:20px;color:#FFBF00;margin:0 0 4px'>Price Movement Alerts</h1>"
        "<p style='color:#7d8fa8;margin:0 0 24px'>" + now + "</p>"
        "<table style='width:100%;border-collapse:collapse;"
        "background:#87CEFB;border-radius:8px;overflow:hidden;margin-bottom:24px'>"
        "<thead><tr>"
    )
    for h_txt in ["Ticker", "Name", "Prev. Close", "Last Check", "Now", "vs Close", "vs Last"]:
        html += (
            "<th style='padding:8px 12px;text-align:left;background:#87CEFB;"
            "color:#0a0a0a;font-size:10px;text-transform:uppercase;letter-spacing:1px'>"
            + h_txt + "</th>"
        )
    html += "</tr></thead><tbody>"
    for m in movement_alerts:
        col    = "#1a7a3a" if m["direction"] == "UP" else "#c0392b"
        bd     = "border-bottom:1px solid #21293a;background:#87CEFB;color:#0a0a0a"
        v_close = "{:+.2f}".format(m["move_from_close"]) + "%"
        v_last = "🔔 crossed " + limit if m["just_crossed"] else "{:+.2f}".format(m["move_from_last"]) + "%"
        html += (
            "<tr>"
            "<td style='padding:9px 12px;" + bd + ";color:#06402B;font-weight:700'>" + m["ticker"] + "</td>"
            "<td style='padding:9px 12px;" + bd + ";color:#06402B'>" + m["name"][:22] + "</td>"
            "<td style='padding:9px 12px;" + bd + "'>EUR " + "{:.2f}".format(m["price_close"]) + "</td>"
            "<td style='padding:9px 12px;" + bd + "'>EUR " + "{:.2f}".format(m["price_prev"]) + "</td>"
            "<td style='padding:9px 12px;" + bd + ";font-weight:600'>EUR " + "{:.2f}".format(m["price_now"]) + "</td>"
            "<td style='padding:9px 12px;" + bd + ";color:" + col + ";font-weight:700'>" + v_close + "</td>"
            "<td style='padding:9px 12px;" + bd + ";color:" + col + ";font-weight:700'>" + v_last + "</td>"
            "</tr>"
        )
    html += (
        "</tbody></table>"
        "<p style='color:#4a5568;font-size:10px;margin-top:24px'>"
        "Portfolio Intelligence - GitHub Actions</p></div>"
    )

    send_email(
        "[ALERT] " + str(len(movement_alerts)) + " movement(s) - " +
        datetime.utcnow().strftime("%H:%M UTC"),
        html, cfg
    )
    return len(movement_alerts)


def check_52w_alerts(snapshot: dict, cfg: dict):
    """
    Send alert if any holding is near its 52-week high or low.
    Each ticker fires at most ONCE per calendar day.
    """
    today   = date.today().isoformat()
    alerted = load_json(ALERTED_52W_F, {})

    # Reset if it's a new day
    if alerted.get("date") != today:
        alerted = {"date": today, "tickers": [], "prices": alerted.get("prices") or {}}
    last_alert = alerted.setdefault("prices", {})     # ticker -> price of its last 52W alert

    alerts = []

    for item in snapshot["stocks"] + snapshot["etfs"]:
        if "error" in item or item.get("stale"):
            continue
        ticker   = item.get("ticker", "")
        price    = item.get("price_eur")
        high_52w = item.get("52w_high")
        low_52w  = item.get("52w_low")

        if not price or not high_52w or not low_52w:
            continue

        # Skip if already alerted today
        if ticker in alerted["tickers"]:
            log.info("  52W: " + ticker + " already alerted today, skipping")
            continue

        # Same price as in the last alert: nothing traded since (holiday, weekend, a run that
        # started after midnight), so it is the same event
        if last_alert.get(ticker) == price:
            log.info("  52W: " + ticker + " price unchanged since its last alert, skipping")
            continue

        hit_high = price >= high_52w * 0.995  # within 0.5% of 52w high
        hit_low  = price <= low_52w  * 1.005  # within 0.5% of 52w low

        if hit_high or hit_low:
            label = "52W HIGH" if hit_high else "52W LOW"
            color = "#1a7a3a" if hit_high else "#c0392b"
            alerts.append({
                "ticker":   ticker,
                "name":     item.get("name", ticker),
                "price":    price,
                "high":     high_52w,
                "low":      low_52w,
                "label":    label,
                "color":    color,
                "hit_high": hit_high,
            })
            log.info("  52W ALERT: " + ticker + " " + label +
                     " EUR " + "{:.2f}".format(price))

    if not alerts:
        save_json(ALERTED_52W_F, alerted)
        return

    now  = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    html = "<div style='" + _BASE + "'>"
    html += (
        "<h1 style='font-size:20px;color:#b794f4;margin:0 0 4px'>52-Week High/Low Alert</h1>"
        "<p style='color:#7d8fa8;margin:0 0 24px'>" + now + "</p>"
        "<table style='width:100%;border-collapse:collapse;"
        "background:#87CEFB;border-radius:8px;overflow:hidden;margin-bottom:24px'>"
        "<thead><tr>"
    )
    for h_txt in ["Ticker", "Name", "Price EUR", "52W High", "52W Low", "Signal"]:
        html += (
            "<th style='padding:8px 12px;text-align:left;background:#87CEFB;"
            "color:#0a0a0a;font-size:10px;text-transform:uppercase;letter-spacing:1px'>"
            + h_txt + "</th>"
        )
    html += "</tr></thead><tbody>"
    for a in alerts:
        bd = "border-bottom:1px solid #21293a;background:#87CEFB;color:#0a0a0a"
        html += (
            "<tr>"
            "<td style='padding:9px 12px;" + bd + ";color:#06402B;font-weight:700'>" + a["ticker"] + "</td>"
            "<td style='padding:9px 12px;" + bd + ";color:#06402B'>" + a["name"][:24] + "</td>"
            "<td style='padding:9px 12px;" + bd + ";font-weight:600'>EUR " + "{:.2f}".format(a["price"]) + "</td>"
            "<td style='padding:9px 12px;" + bd + ";color:#1a7a3a'>EUR " + "{:.2f}".format(a["high"]) + "</td>"
            "<td style='padding:9px 12px;" + bd + ";color:#c0392b'>EUR " + "{:.2f}".format(a["low"]) + "</td>"
            "<td style='padding:9px 12px;" + bd + ";color:" + a["color"] + ";font-weight:700;font-size:12px'>" + a["label"] + "</td>"
            "</tr>"
        )
    html += (
        "</tbody></table>"
        "<p style='color:#4a5568;font-size:10px;margin-top:24px'>"
        "Portfolio Intelligence - GitHub Actions</p></div>"
    )

    highs = [a["ticker"] for a in alerts if a["hit_high"]]
    lows  = [a["ticker"] for a in alerts if not a["hit_high"]]
    parts = []
    if highs:
        parts.append(", ".join(highs) + " near 52W HIGH")
    if lows:
        parts.append(", ".join(lows) + " near 52W LOW")

    sent = send_email("[52W] " + " | ".join(parts), html, cfg)
    if sent is False and cfg["alerts"].get("email_enabled"):
        log.warning("  52W e-mail not sent - will try again next run")
        return
    for a in alerts:
        alerted["tickers"].append(a["ticker"])
        last_alert[a["ticker"]] = a["price"]
    save_json(ALERTED_52W_F, alerted)
    for a in alerts:
        append_alert(
            "52w_" + ("high" if a["hit_high"] else "low"),
            a["ticker"],
            a["ticker"] + " " + a["label"] + " EUR " + "{:.2f}".format(a["price"])
        )


def main():
    mode = os.environ.get("DIGEST_MODE", "full").strip().lower()
    log.info("=== Price Digest  mode=" + mode + " ===")
    cfg = load_config()
    log.info(
        "Portfolio: " + str(len(cfg["portfolio"]["stocks"])) + " stocks, " +
        str(len(cfg["portfolio"]["etfs"])) + " ETFs"
    )
    snapshot = build_snapshot(cfg)
    # public repo: nothing readable may show what is owned; that part is written encrypted
    public, private = split_private(portfolio_view(snapshot, cfg))
    private_issues  = publish_private(private)
    public["fx_rates"] = fx_rates_used()             # fallback when Yahoo has no rate next time
    save_json(SNAPSHOT_F, public)
    log.info("Snapshot saved -> " + str(SNAPSHOT_F))
    update_health("snapshot", snapshot_issues(snapshot) + fx_issues() +
                  (private_issues if os.environ.get("GITHUB_ACTIONS") else []) +
                  holdings_issues(cfg, bool(os.environ.get("GITHUB_ACTIONS"))), cfg)

    if mode == "full":
        # last_prices is left alone: a move at the open before a late digest must still alert

        log.info("--- Fetching news for morning digest ---")
        news_days_back = cfg.get("finnhub", {}).get("news_days_back", 1)
        max_news       = cfg.get("finnhub", {}).get("max_news_per_stock", 3)
        all_holdings   = cfg["portfolio"]["stocks"] + cfg["portfolio"]["etfs"]
        holdings_with_news = []
        for h in all_holdings:
            ticker = (h.get("ticker") or "").strip()
            name   = h.get("name", ticker)
            if not ticker:
                continue
            news = get_company_news(ticker, days_back=news_days_back,
                        max_articles=max_news, holding_name=name)
            log.info("  " + ticker + ": " + str(len(news)) + " article(s)")
            if news:
                holdings_with_news.append({"ticker": ticker, "name": name, "news": news})

        log.info("--- Sending full morning digest ---")
        label = datetime.utcnow().strftime("%H:%M UTC")
        html  = digest_html(snapshot, label)
        if holdings_with_news:
            html = html.replace(
                "<p style='color:#4a5568;font-size:10px;margin-top:24px'>",
                news_digest_html(holdings_with_news, label) +
                "<p style='color:#4a5568;font-size:10px;margin-top:24px'>"
            )
        send_email("Portfolio Digest - " + label, html, cfg)
        append_alert("digest", "", "Morning digest sent at " + label)

        log.info("--- Earnings alert check ---")
        check_earnings_alerts(cfg)

    elif mode == "movement":
        log.info("--- Movement check ---")
        alerts_triggered = check_movements(snapshot, cfg)
        log.info(str(alerts_triggered) + " movement alert(s) sent")

        log.info("--- 52-week high/low alert check ---")
        check_52w_alerts(snapshot, cfg)

        # also here: a report date announced during the day reaches you the same day;
        # dates are read from files (no Yahoo calls) and each report is alerted only once
        log.info("--- Earnings alert check ---")
        check_earnings_alerts(cfg)

    log.info("=== Done ===")


if __name__ == "__main__":
    main()
