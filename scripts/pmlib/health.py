"""
health.py -- tells you when a data source silently goes bad.

The Yahoo broker-rating feed was stale for weeks and nothing said so. After each run the
scripts call update_health(scope, issues, cfg): issues are written to docs/data/health.json
(shown as a banner on the dashboard) and e-mailed ONCE per problem, and only if it persists
for 2 consecutive runs, so a single Yahoo hiccup does not spam you. When a problem
disappears it is forgotten, so it alerts again if it comes back.
"""

from datetime import date, datetime, timezone

from .core import DATA_DIR, load_json, save_json, log
from .etf_common import ISHARES_PRODUCTS, SSGA_PRODUCTS
from .ratings_history import newest_broker_date

HEALTH_F = DATA_DIR / "health.json"

RATINGS_STALE_DAYS = 10       # newest broker rating anywhere older than this -> feed is stale
CACHE_STALE_DAYS = 14         # cached ETF holdings older than this -> warn
PERSIST_RUNS = 2              # a problem must be seen this many runs in a row before e-mailing


def _issue(key: str, scope: str, message: str) -> dict:
    return {"key": key, "scope": scope, "message": message}


def snapshot_issues(snapshot: dict, today: date = None) -> list:
    today = today or date.today()
    issues = []
    for item in snapshot.get("stocks", []) + snapshot.get("etfs", []):
        tk = item.get("ticker", "?")
        if item.get("error"):
            issues.append(_issue(f"price-error:{tk}", "snapshot", f"{tk}: no price ({item['error'][:80]})"))
        elif item.get("stale"):
            issues.append(_issue(f"price-stale:{tk}", "snapshot",
                                 f"{tk}: stale price - {item.get('stale_reason', 'unverified')}"))

    for etf in snapshot.get("etfs", []):
        tk, meta = etf.get("ticker", "?"), etf.get("holdings_meta") or {}
        if tk in ISHARES_PRODUCTS:
            provider = "iShares"
        elif tk in SSGA_PRODUCTS:
            provider = "SSGA"
        else:
            continue
        src = meta.get("source")
        if src in ("yfinance", "none"):
            issues.append(_issue(f"etf-fallback:{tk}", "snapshot",
                                 f"{tk}: {provider} download failed, showing only {len(etf.get('holdings', []))} "
                                 f"holdings from {src} and no sector / currency / country split"))
        elif src in ("ishares-cache", "ssga-cache"):
            try:
                age = (today - date.fromisoformat(meta.get("as_of", ""))).days
            except ValueError:
                age = None
            if age is None or age > CACHE_STALE_DAYS:
                issues.append(_issue(f"etf-cache-old:{tk}", "snapshot",
                                     f"{tk}: holdings are cached data from {meta.get('as_of', '?')}"))
    return issues


def intelligence_issues(intel: dict, today: date = None) -> list:
    today = today or date.today()
    newest = newest_broker_date(intel.get("holdings", []))
    if newest is None:
        return [_issue("ratings-feed-stale", "intelligence",
                       "Broker rating feed: no broker rating stored for any ticker")]
    age = (today - date.fromisoformat(newest)).days
    if age > RATINGS_STALE_DAYS:
        return [_issue("ratings-feed-stale", "intelligence",
                       f"Broker rating feed looks stale: newest rating is {newest} ({age} days old). "
                       f"Yahoo may have stopped updating it.")]
    return []


def fundamentals_issues(fund: dict) -> list:
    """Quarterly revenue missing for EVERY stock = Yahoo changed something (Dec 2026: no more
    "Total Revenue", yfinance issue #3095). Single stocks without revenue are normal."""
    trends = [h.get("revenue_earnings_trend") or [] for h in fund.get("holdings", [])
              if not h.get("error") and not h.get("skip")]
    trends = [t for t in trends if t]
    if trends and not any(q.get("revenue") is not None for t in trends for q in t):
        return [_issue("revenue-missing", "fundamentals",
                       f"Quarterly revenue: Yahoo gave no revenue for any of {len(trends)} stocks "
                       f"(net income still there). The Revenue/Earnings trend shows no revenue bars.")]
    return []


MACRO_MIN_FUTURE_DATES = 2    # fewer future ECB / FOMC dates than this -> time to add next year


def macro_date_issues(ecb_dates: list, fomc_dates: list, today: date = None) -> list:
    """The hardcoded central-bank dates in macro_calendar.py are about to run out."""
    today_s = (today or date.today()).isoformat()
    issues = []
    for key, label, dates in (("macro-dates-ecb", "ECB", ecb_dates),
                              ("macro-dates-fomc", "FOMC", fomc_dates)):
        future = sorted(d for d in dates if d >= today_s)
        if len(future) < MACRO_MIN_FUTURE_DATES:
            last = future[-1] if future else (max(dates) if dates else "none")
            issues.append(_issue(key, "macro",
                                 f"{label} meeting dates in macro_calendar.py run out (last: {last}). "
                                 f"Add next year's dates from the official calendar."))
    return issues


def update_health(scope: str, issues: list, cfg: dict, sender=None, path=None,
                  today: date = None) -> list:
    """Record this run's issues for `scope`, e-mail newly persistent ones. Returns those alerted."""
    path = path or HEALTH_F
    today_s = (today or date.today()).isoformat()
    data = load_json(path, {})
    scopes = data.get("scopes", {})
    streak = data.get("streak", {})
    alerted = data.get("alerted", {})
    first_seen = data.get("first_seen", {})

    scopes[scope] = issues
    this_run = {i["key"] for i in issues}
    current = {i["key"] for lst in scopes.values() for i in lst}

    # consecutive-run counter: +1 for problems seen in THIS run, unchanged for the other
    # scope's problems, dropped (forgotten) for problems that no longer exist anywhere
    streak = {k: streak.get(k, 0) + (1 if k in this_run else 0) for k in current}
    alerted = {k: v for k, v in alerted.items() if k in current}
    first_seen = {k: first_seen.get(k, today_s) for k in current}

    newly = [i for i in issues if streak.get(i["key"], 0) >= PERSIST_RUNS and i["key"] not in alerted]
    if newly and _notify(newly, cfg, sender):       # not sent -> tried again on the next run
        for i in newly:
            alerted[i["key"]] = today_s

    for lst in scopes.values():
        for i in lst:
            i["since"] = first_seen[i["key"]]

    save_json(path, {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                     "scopes": scopes, "streak": streak, "alerted": alerted,
                     "first_seen": first_seen})
    if issues:
        log.warning(f"  HEALTH [{scope}]: {len(issues)} issue(s): " + "; ".join(i["message"] for i in issues))
    else:
        log.info(f"  HEALTH [{scope}]: ok")
    return newly


def _notify(issues: list, cfg: dict, sender=None) -> bool:
    """False only when e-mail is switched on but the message could not be sent."""
    from .html_emails import _BASE, esc
    from .notify import append_alert, send_email
    sender = sender or send_email
    rows = "".join(f"<li style='margin:6px 0'>{esc(i['message'])}</li>" for i in issues)
    html = (f"<div style='{_BASE}'><h1 style='font-size:20px;color:#FFBF00;margin:0 0 12px'>"
            f"Data health warning</h1><ul style='padding-left:18px;color:#f0f2f5'>{rows}</ul>"
            f"<p style='color:#7d8fa8;font-size:11px'>You get this once per problem; it re-arms "
            f"when the problem has gone away.</p></div>")
    sent = sender(f"[HEALTH] {len(issues)} data issue(s)", html, cfg)
    if sent is False and (cfg.get("alerts") or {}).get("email_enabled"):
        log.warning("  Health e-mail not sent - will try again next run")
        return False
    for i in issues:
        append_alert("health", "", i["message"])
    return True
