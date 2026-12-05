"""
ratings_history.py -- pure functions that maintain the per-ticker rating history.
(No network, no file access -> easy to test.)
"""

import re
from datetime import datetime, timedelta

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def rating_key(r: dict) -> tuple:
    return (r.get("date"), r.get("firm"), r.get("to_grade"))


def clean_history(ratings: list) -> list:
    """Drop corrupt legacy entries (date like "3") and exact duplicates; newest first."""
    seen, out = set(), []
    for r in ratings:
        if not _DATE_RE.match(str(r.get("date", ""))):
            continue
        k = rating_key(r)
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    out.sort(key=lambda r: r["date"], reverse=True)
    return out


def is_alertable(r: dict) -> bool:
    """A real broker change worth an email: grade actually changed, not a plain reiteration."""
    return (
        r.get("source", "broker") == "broker"
        and bool(r.get("to_grade"))
        and (r.get("from_grade") or "").strip().lower() != (r.get("to_grade") or "").strip().lower()
        and (r.get("action") or "").lower() != "reit"
    )


def merge_ratings(history: list, fetched: list, now: datetime,
                  alert_days: int = 2, cap: int = 50) -> tuple:
    """
    Merge freshly fetched rating rows into the stored history.

    Returns (new_history, alerts):
      * new_history  - cleaned, de-duplicated, newest first, at most `cap` rows
      * alerts       - rows never seen before AND dated within `alert_days` AND alertable.
                       (Yahoo often publishes a rating a day late, so "dated today" is too strict.)
    """
    history = clean_history(history)
    seen = {rating_key(r) for r in history}
    alert_from = (now - timedelta(days=alert_days)).strftime("%Y-%m-%d")
    alerts = [r for r in fetched
              if rating_key(r) not in seen
              and str(r.get("date", "")) >= alert_from
              and is_alertable(r)]
    return clean_history(fetched + history)[:cap], alerts


def newest_broker_date(holdings: list):
    """Newest real-broker rating date found anywhere in the intelligence data (or None)."""
    dates = [r["date"] for h in holdings for r in h.get("ratings", [])
             if r.get("source", "broker") == "broker" and _DATE_RE.match(str(r.get("date", "")))]
    return max(dates) if dates else None
