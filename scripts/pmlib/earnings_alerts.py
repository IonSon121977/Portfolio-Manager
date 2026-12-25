"""
earnings_alerts.py -- "report within 2 days" e-mail, sent once per report.

Runs in the morning digest and in every movement run. It needs (almost) no Yahoo calls:

  * the DATE comes from fundamentals.json -> "next_earnings", which fundamentals.py takes from
    Yahoo's company info it loads anyway (6 runs a day), so dates announced mid-week are seen;
  * EPS / revenue ESTIMATES come from weekly_report.json (Saturday job, next 4 weeks);
  * a stock whose fundamentals row has no usable date (field missing, Yahoo had none, the date
    is already past, or fundamentals.json is old) is asked directly, as before
    (events.get_earnings_calendar).

Sent alerts are remembered in docs/data/earnings_alerted.json (ticker -> report date, public:
tickers and dates only). One e-mail per report; if Yahoo moves the date, one more e-mail that
says "moved from ...".
"""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .assets import asset_kind, etf_tickers_from_config
from .core import DATA_DIR, load_json, save_json, log
from .events import get_earnings_calendar
from .html_emails import _BASE
from .notify import append_alert, send_email

FUND_F         = DATA_DIR / "fundamentals.json"
WEEKLY_F       = DATA_DIR / "weekly_report.json"
EARN_ALERTED_F = DATA_DIR / "earnings_alerted.json"

WINDOW_DAYS   = 2        # alert when the report is today, tomorrow or the day after
FUND_MAX_AGE  = 96       # hours; Monday morning still uses Friday evening's fundamentals
SAME_REPORT   = 30       # days; a date this close to the alerted one is the same report, moved
OWNER_TZ      = ZoneInfo("Europe/Vienna")

# Yahoo company-info fields with a report time (epoch seconds). Start = first day of the
# window Yahoo gives for a not yet confirmed date; earningsTimestamp can be the last report.
_INFO_FIELDS = ("earningsTimestampStart", "earningsTimestamp", "earningsCallTimestampStart")


def today_vienna() -> date:
    return datetime.now(OWNER_TZ).date()


# -- fundamentals.py side -------------------------------------------------------
def next_earnings_from_info(info: dict, today: date = None) -> dict:
    """
    Next report date from Yahoo's company info, in the exchange's own time zone (an
    after-close US report at 16:05 New York is 22:05 in Vienna: same day either way, but an
    Asian morning report would be the day before in UTC).
    Returns {"date": "YYYY-MM-DD", "estimated": bool}, or {"date": None} when Yahoo gives no
    date today or later (the earnings check then asks Yahoo directly for this stock).
    """
    today = today or today_vienna()
    try:
        tz = ZoneInfo(info.get("exchangeTimezoneName") or "UTC")
    except Exception:
        tz = timezone.utc
    days = []
    for key in _INFO_FIELDS:
        ts = info.get(key)
        try:
            if ts is not None and float(ts) > 0:
                days.append(datetime.fromtimestamp(float(ts), tz).date())
        except (TypeError, ValueError, OverflowError, OSError):
            continue
    future = sorted(d for d in days if d >= today)
    if not future:
        return {"date": None}
    return {"date": future[0].isoformat(), "estimated": bool(info.get("isEarningsDateEstimate"))}


# -- which stocks report soon -------------------------------------------------------
def _fund_rows(fund: dict, now: datetime) -> dict:
    """ticker -> fundamentals row, or {} when the file is older than FUND_MAX_AGE hours."""
    try:
        updated = datetime.fromisoformat(str(fund.get("updated", "")))
    except ValueError:
        return {}
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)      # fundamentals.py writes UTC
    if now - updated > timedelta(hours=FUND_MAX_AGE):
        log.warning("  fundamentals.json is from " + updated.isoformat()[:16] +
                    ": older than " + str(FUND_MAX_AGE) + " h, every stock is asked directly")
        return {}
    return {r.get("ticker"): r for r in fund.get("holdings", []) if r.get("ticker")}


def estimate_currency(row: dict) -> tuple:
    """(code, note). Yahoo's estimates carry no currency: certain only when the stock trades
    and reports in the same one (e.g. ALV.DE EUR). Otherwise no code and a note."""
    cur, fin = (row.get("currency") or ""), (row.get("financial_currency") or "")
    if cur and fin and cur != fin:
        return "", "currency not certain: trades in " + cur + ", reports in " + fin
    return (fin or cur), ""


def _estimates(weekly: dict, ticker: str, day: str) -> dict:
    """EPS / revenue estimate from the Saturday list, if it has the same report (+-7 days)."""
    d = date.fromisoformat(day)
    for e in weekly.get("earnings_calendar") or []:
        try:
            if e.get("ticker") == ticker and abs((date.fromisoformat(e.get("date", "")) - d).days) <= 7:
                return {"eps_estimate": e.get("eps_estimate"), "revenue_est": e.get("revenue_est")}
        except ValueError:
            continue
    return {}


def upcoming_reports(cfg: dict, fund: dict, weekly: dict, today: date, now: datetime = None,
                     fetch=None) -> tuple:
    """
    Stocks reporting from today to today + WINDOW_DAYS.
    Returns (events, asked_directly): events = list of dicts (ticker, name, date, estimated,
    eps_estimate, revenue_est, currency, currency_note, source).
    """
    now    = now or datetime.now(timezone.utc)
    fetch  = fetch or get_earnings_calendar
    rows   = _fund_rows(fund, now)
    etfs   = etf_tickers_from_config(cfg)
    last   = today + timedelta(days=WINDOW_DAYS)
    events, asked = [], []

    for h in cfg["portfolio"]["stocks"] + cfg["portfolio"]["etfs"]:
        ticker = (h.get("ticker") or "").strip()
        if not ticker or asset_kind(ticker, etfs) != "stock":
            continue
        row  = rows.get(ticker) or {}
        nxt  = row.get("next_earnings") or {}
        day  = nxt.get("date")
        usable = bool(day) and day >= today.isoformat()

        if usable:
            if day > last.isoformat():
                continue
            ev = {"date": day, "estimated": bool(nxt.get("estimated")), "source": "fundamentals"}
            ev.update(_estimates(weekly, ticker, day))
        else:
            asked.append(ticker)
            found = fetch(ticker, from_date=today.isoformat(), to_date=last.isoformat())
            if not found:
                continue
            f  = found[0]
            ev = {"date": f.get("date", ""), "estimated": False, "source": "yahoo",
                  "eps_estimate": f.get("eps_estimate"), "revenue_est": f.get("revenue_est")}
        code, note = estimate_currency(row)
        ev.update(ticker=ticker, name=h.get("name", ticker), currency=code, currency_note=note)
        events.append(ev)

    events.sort(key=lambda e: (e["date"], e["ticker"]))
    return events, asked


# -- once per report --------------------------------------------------------------
def new_alerts(events: list, alerted: dict) -> list:
    """Events not alerted yet. A different date within SAME_REPORT days of the alerted one is
    the same report moved ("moved_from"); further away it is the next quarter's report."""
    out = []
    for ev in events:
        prev = (alerted.get(ev["ticker"]) or {}).get("date")
        if prev == ev["date"]:
            continue
        ev = dict(ev, moved_from=None)
        if prev:
            try:
                if abs((date.fromisoformat(ev["date"]) - date.fromisoformat(prev)).days) <= SAME_REPORT:
                    ev["moved_from"] = prev
            except ValueError:
                pass
        out.append(ev)
    return out


# -- e-mail -------------------------------------------------------------------------
def _amount(val, code: str, big: bool = False) -> str:
    if val is None:
        return "--"
    try:
        v = float(val)
    except (TypeError, ValueError):
        return "--"
    if big:
        if abs(v) < 1e6:
            return "--"
        txt = "{:.1f}B".format(v / 1e9) if abs(v) >= 1e9 else "{:.0f}M".format(v / 1e6)
    else:
        txt = "{:.2f}".format(v)
    return (code + " " + txt) if code else txt


def earnings_alert_html(alerts: list, now_label: str) -> str:
    th = ("padding:8px 12px;text-align:left;background:#87CEFB;color:#0a0a0a;font-size:10px;"
          "text-transform:uppercase;letter-spacing:1px")
    bd = "padding:9px 12px;border-bottom:1px solid #21293a;background:#87CEFB;color:#0a0a0a"
    html = ("<div style='" + _BASE + "'>"
            "<h1 style='font-size:20px;color:#f6ad55;margin:0 0 4px'>Earnings Alert</h1>"
            "<p style='color:#7d8fa8;margin:0 0 24px'>" + now_label + "</p>"
            "<table style='width:100%;border-collapse:collapse;background:#87CEFB;"
            "border-radius:8px;overflow:hidden;margin-bottom:24px'><thead><tr>")
    for h in ("Ticker", "Name", "Date", "EPS Est.", "Rev Est.", "Note"):
        html += "<th style='" + th + "'>" + h + "</th>"
    html += "</tr></thead><tbody>"
    for a in alerts:
        notes = []
        if a.get("moved_from"):
            notes.append("date moved from " + a["moved_from"])
        if a.get("estimated"):
            notes.append("date estimated by Yahoo")
        if a.get("currency_note"):
            notes.append(a["currency_note"])
        html += ("<tr>"
                 "<td style='" + bd + ";color:#06402B;font-weight:700'>" + a["ticker"] + "</td>"
                 "<td style='" + bd + ";color:#06402B'>" + a["name"][:24] + "</td>"
                 "<td style='" + bd + ";color:#f6ad55;font-weight:600'>" + a["date"] + "</td>"
                 "<td style='" + bd + "'>" + _amount(a.get("eps_estimate"), a.get("currency", "")) + "</td>"
                 "<td style='" + bd + "'>" + _amount(a.get("revenue_est"), a.get("currency", ""), big=True) + "</td>"
                 "<td style='" + bd + "'>" + "; ".join(notes) + "</td>"
                 "</tr>")
    html += ("</tbody></table><p style='color:#4a5568;font-size:10px;margin-top:24px'>"
             "Portfolio Intelligence - GitHub Actions</p></div>")
    return html


def check_earnings_alerts(cfg: dict, today: date = None, now: datetime = None) -> int:
    """Send one e-mail for reports due within WINDOW_DAYS not alerted yet. Returns the count."""
    today   = today or today_vienna()
    now     = now or datetime.now(timezone.utc)
    events, asked = upcoming_reports(cfg, load_json(FUND_F, {}), load_json(WEEKLY_F, {}), today, now)
    log.info("  Dates from fundamentals.json; asked Yahoo directly for " + str(len(asked)) +
             " stock(s)" + (": " + ", ".join(asked) if asked else ""))
    alerted = load_json(EARN_ALERTED_F, {})
    todo    = new_alerts(events, alerted)
    new     = {a["ticker"] for a in todo}
    for ev in events:
        log.info("  EARNINGS SOON: " + ev["ticker"] + " on " + ev["date"] + " (" + ev["source"] + ")" +
                 ("" if ev["ticker"] in new else ", already alerted"))
    if not todo:
        log.info("  No new earnings alert")
        return 0

    label   = datetime.now(OWNER_TZ).strftime("%Y-%m-%d %H:%M %Z")
    subject = "[EARNINGS] " + ", ".join(a["ticker"] for a in todo) + " report within 2 days"
    sent    = send_email(subject, earnings_alert_html(todo, label), cfg)
    if not sent and cfg.get("alerts", {}).get("email_enabled"):
        log.warning("  Earnings e-mail not sent - will try again next run")
        return 0
    for a in todo:
        alerted[a["ticker"]] = {"date": a["date"], "alerted": now.isoformat()[:16]}
        append_alert("earnings", a["ticker"], a["ticker"] + " earnings on " + a["date"] +
                     (" (moved from " + a["moved_from"] + ")" if a.get("moved_from") else ""))
    save_json(EARN_ALERTED_F, alerted)
    return len(todo)
