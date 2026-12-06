"""
weekly_changes.py -- "What changed this week" for the Saturday e-mail and the dashboard.

Each Saturday run stores a small state (consensus grade, mean analyst target, known
earnings / ex-dividend dates) in docs/data/weekly_state.json and compares it with the
previous Saturday's state:

  - consensus grade changes          (Buy / Hold / Sell)
  - mean analyst target changes      (|change| >= TARGET_CHANGE_PCT, in EUR)
  - new earnings / ex-dividend dates (in the next 4 weeks, not known last week)
  - top movers by 1-week change      (snapshot chg_1w_pct, needs no previous state)
  - open data problems               (health.json, needs no previous state)

The first Saturday has nothing to compare with: those three sections say so ("baseline").
A second run on the same day compares with the same previous week again, not with itself.
"""

from datetime import date

TARGET_CHANGE_PCT = 5.0
TOP_MOVERS        = 5


def _grade(entry: dict) -> str:
    return (((entry.get("consensus") or {}).get("latest")) or {}).get("grade") or ""


def build_state(intel: dict, fundamentals: dict, earnings_4w: list, dividends_4w: list,
                today: date) -> dict:
    grades = {h["ticker"]: _grade(h) for h in intel.get("holdings", []) if _grade(h)}
    targets = {h["ticker"]: h["analyst_target_mean"] for h in fundamentals.get("holdings", [])
               if h.get("analyst_target_mean")}
    events = sorted({"E|" + e["ticker"] + "|" + (e.get("date") or "") for e in earnings_4w} |
                    {"D|" + d["ticker"] + "|" + (d.get("ex_date") or "") for d in dividends_4w})
    return {"date": today.isoformat(), "grades": grades, "targets": targets, "events": events}


def pick_previous(stored: dict, today: date) -> dict:
    """The state to compare with: last week's, even when today's run is repeated."""
    cur = (stored or {}).get("current") or {}
    if cur.get("date") == today.isoformat():
        return (stored or {}).get("previous") or {}
    return cur


def compare(prev: dict, cur: dict, earnings_4w: list, dividends_4w: list,
            snapshot: dict, health: dict, names: dict) -> dict:
    result = {
        "since":          prev.get("date") if prev else None,
        "baseline":       not prev,
        "grade_changes":  [],
        "target_changes": [],
        "new_dates":      [],
        "movers":         [],
        "health":         [i.get("message", "") for lst in (health.get("scopes") or {}).values()
                           for i in lst],
    }

    rows = [s for s in snapshot.get("stocks", []) + snapshot.get("etfs", [])
            if s.get("chg_1w_pct") is not None]
    rows.sort(key=lambda s: abs(s["chg_1w_pct"]), reverse=True)
    result["movers"] = [{"ticker": s["ticker"], "name": names.get(s["ticker"], s.get("name", "")),
                         "chg_1w_pct": s["chg_1w_pct"]} for s in rows[:TOP_MOVERS]]

    if not prev:
        return result

    for t, g in sorted(cur["grades"].items()):
        old = prev.get("grades", {}).get(t)
        if old and old != g:
            result["grade_changes"].append({"ticker": t, "name": names.get(t, ""), "from": old, "to": g})

    for t, new in sorted(cur["targets"].items()):
        old = prev.get("targets", {}).get(t)
        if old:
            pct = round((new - old) / old * 100, 1)
            if abs(pct) >= TARGET_CHANGE_PCT:
                result["target_changes"].append({"ticker": t, "name": names.get(t, ""),
                                                 "from": round(old, 2), "to": round(new, 2), "pct": pct})

    known = set(prev.get("events", []))
    for e in earnings_4w:
        if "E|" + e["ticker"] + "|" + (e.get("date") or "") not in known:
            result["new_dates"].append({"type": "Earnings", "ticker": e["ticker"],
                                        "name": names.get(e["ticker"], ""), "date": e.get("date", ""),
                                        "detail": ""})
    for d in dividends_4w:
        if "D|" + d["ticker"] + "|" + (d.get("ex_date") or "") not in known:
            amount = d.get("amount")
            detail = ((str(d.get("currency") or "") + " " + "{:.2f}".format(float(amount))).strip()
                      if amount not in (None, "") else "")
            result["new_dates"].append({"type": "Ex-dividend", "ticker": d["ticker"],
                                        "name": names.get(d["ticker"], ""),
                                        "date": d.get("ex_date", ""), "detail": detail})
    result["new_dates"].sort(key=lambda x: x["date"])
    return result


# ── e-mail HTML ──────────────────────────────────────────────────────────────
def _pct(v) -> str:
    col = "#52d68a" if v >= 0 else "#f56565"
    return "<span style='color:" + col + ";font-weight:600'>" + ("+" if v >= 0 else "") + \
           "{:.1f}".format(v) + "%</span>"


def _section(title: str, lines: list, empty: str) -> str:
    body = "".join("<div style='padding:4px 0'>" + ln + "</div>" for ln in lines) if lines else \
           "<div style='color:#7d8fa8;padding:4px 0'>" + empty + "</div>"
    return ("<div style='margin:0 0 14px'><div style='font-size:10px;color:#7d8fa8;"
            "text-transform:uppercase;letter-spacing:1px;margin-bottom:4px'>" + title + "</div>"
            + body + "</div>")


def what_changed_html(ch: dict) -> str:
    tk = lambda t: "<b style='color:#4f9ef8'>" + t + "</b>"          # noqa: E731
    base_msg = "Comparison starts next Saturday (this week's values are saved as the starting point)."
    no = base_msg if ch["baseline"] else "No changes"

    grades = [tk(c["ticker"]) + " " + c["from"] + " &rarr; <b>" + c["to"] + "</b>"
              for c in ch["grade_changes"]]
    targets = [tk(c["ticker"]) + " &euro;" + "{:,.2f}".format(c["from"]) + " &rarr; &euro;"
               + "{:,.2f}".format(c["to"]) + " (" + _pct(c["pct"]) + ")" for c in ch["target_changes"]]
    dates = [tk(d["ticker"]) + " " + d["type"] + " " + d["date"] + ((" " + d["detail"]) if d["detail"] else "")
             for d in ch["new_dates"]]
    movers = [tk(m["ticker"]) + " " + _pct(m["chg_1w_pct"]) for m in ch["movers"]]

    since = (" (since " + ch["since"] + ")") if ch.get("since") else ""
    return (
        "<div style='font-family:Arial,sans-serif;color:#f0f2f5;padding:20px 24px;"
        "background:#1c2330;border-radius:10px;margin-bottom:24px'>"
        "<h2 style='font-size:15px;color:#f0f2f5;margin:0 0 14px'>What changed this week" + since + "</h2>"
        + _section("Analyst consensus grade", grades, no)
        + _section("Analyst target (mean), change &ge; " + "{:.0f}".format(TARGET_CHANGE_PCT) + "%",
                   targets, no)
        + _section("New earnings / ex-dividend dates (next 4 weeks)", dates, no)
        + _section("Biggest movers (1 week)", movers, "No 1-week data yet")
        + _section("Open data problems", ch["health"], "None")
        + "</div>"
    )
