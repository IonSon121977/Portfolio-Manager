"""
consensus_alerts.py -- alert when a stock's analyst consensus grade changes.

Yahoo's broker-by-broker feed (upgrades_downgrades) went stale in Nov 2026; the monthly
Buy/Hold/Sell counts (t.recommendations) kept updating for every exchange. intelligence.py
remembers the previous grade in intelligence.json, so comparing old vs new needs no extra file.

Only a grade flip (Buy / Hold / Sell, as computed in ratings.get_analyst_consensus) alerts.
No alert on the first run for a ticker, or when the fetch returned nothing (the previous
consensus is kept then, so old == new).
"""

from datetime import datetime

from .html_emails import _BASE, _TH

_GRADE_RANK = {"Sell": 0, "Hold": 1, "Buy": 2}


def grade_of(consensus) -> str:
    """'Buy' | 'Hold' | 'Sell' from a stored consensus dict, '' if there is none."""
    return ((consensus or {}).get("latest") or {}).get("grade") or ""


def grade_change(ticker: str, name: str, old_grade: str, new_consensus) -> dict:
    """The change as a dict, or {} when there is nothing to alert."""
    new_grade = grade_of(new_consensus)
    if not old_grade or not new_grade or old_grade == new_grade:
        return {}
    latest = (new_consensus or {}).get("latest") or {}
    buy  = int(latest.get("strongBuy", 0) or 0) + int(latest.get("buy", 0) or 0)
    hold = int(latest.get("hold", 0) or 0)
    sell = int(latest.get("sell", 0) or 0) + int(latest.get("strongSell", 0) or 0)
    up = _GRADE_RANK.get(new_grade, 1) > _GRADE_RANK.get(old_grade, 1)
    return {
        "ticker":     ticker,
        "name":       name,
        "from_grade": old_grade,
        "to_grade":   new_grade,
        "direction":  "up" if up else "down",
        "counts":     "%d Buy · %d Hold · %d Sell (%d analysts)" % (buy, hold, sell, buy + hold + sell),
        "period":     latest.get("period", ""),
    }


def change_message(c: dict) -> str:
    """One line for the alert log and the log file."""
    return "Consensus " + c["from_grade"] + " -> " + c["to_grade"] + " | " + c["counts"]


def consensus_change_html(changes: list) -> str:
    bd = "1px solid #21293a"

    def _row(c):
        col = {"Buy": "#52d68a", "Sell": "#f56565"}.get(c["to_grade"], "#f6ad55")
        arrow = ("<span style='color:#52d68a;font-size:10px'>UPGRADE</span>" if c["direction"] == "up"
                 else "<span style='color:#f56565;font-size:10px'>DOWNGRADE</span>")
        return (
            "<tr>"
            "<td style='padding:9px 12px;border-bottom:" + bd + ";color:#4f9ef8;font-weight:700'>"
            + c["ticker"] + "</td>"
            "<td style='padding:9px 12px;border-bottom:" + bd + ";color:#7d8fa8'>"
            + c["name"][:24] + "</td>"
            "<td style='padding:9px 12px;border-bottom:" + bd + ";color:#7d8fa8;"
            "text-decoration:line-through'>" + c["from_grade"] + "</td>"
            "<td style='padding:9px 12px;border-bottom:" + bd + "'>-></td>"
            "<td style='padding:9px 12px;border-bottom:" + bd + ";color:" + col + ";font-weight:700'>"
            + c["to_grade"] + "</td>"
            "<td style='padding:9px 12px;border-bottom:" + bd + "'>" + arrow + "</td>"
            "<td style='padding:9px 12px;border-bottom:" + bd + ";font-size:11px'>" + c["counts"] + "</td>"
            "</tr>"
        )

    heads = "".join(_TH(h) for h in ["Ticker", "Name", "From", "", "To", "", "Analysts now"])
    now   = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    return (
        "<div style='" + _BASE + "'>"
        "<h1 style='font-size:20px;color:#b794f4;margin:0 0 4px'>Analyst Consensus Changes</h1>"
        "<p style='color:#7d8fa8;margin:0 0 24px'>" + now + " · Yahoo monthly Buy/Hold/Sell counts</p>"
        "<table style='width:100%;border-collapse:collapse;"
        "background:#1c2330;border-radius:8px;overflow:hidden'>"
        "<thead><tr>" + heads + "</tr></thead><tbody>" + "".join(_row(c) for c in changes) +
        "</tbody></table>"
        "<p style='color:#4a5568;font-size:10px;margin-top:20px'>"
        "Portfolio Intelligence - GitHub Actions</p></div>"
    )
