from datetime import datetime
from datetime import timedelta
from .html_emails import _BASE


def saturday_summary_html(snapshot: dict, intel_data: dict,
                           week_movements: list) -> str:
    now        = datetime.utcnow().strftime("%A, %d %B %Y - %H:%M UTC")
    total_eur  = snapshot.get("total_eur", 0)
    week_start = snapshot.get("week_start_eur")
    week_chg   = ((total_eur - week_start) / week_start * 100) if week_start else None
    chg_color  = "#52d68a" if (week_chg or 0) >= 0 else "#f56565"

    week_chg_html = ""
    if week_chg is not None:
        week_chg_html = (
            "<div><div style='font-size:10px;color:#7d8fa8;text-transform:uppercase;"
            "letter-spacing:1px;margin-bottom:6px'>Week Change</div>"
            "<div style='font-size:22px;color:" + chg_color + ";font-weight:700'>"
            + ("+" if week_chg >= 0 else "") + "{:.2f}".format(week_chg) + "%</div></div>"
        )

    week_block = (
        "<div style='background:#1c2330;border-radius:10px;padding:20px 24px;"
        "margin-bottom:24px;display:flex;justify-content:space-between;"
        "align-items:center;flex-wrap:wrap;gap:12px'>"
        "<div><div style='font-size:10px;color:#7d8fa8;text-transform:uppercase;"
        "letter-spacing:1px;margin-bottom:6px'>Portfolio Value</div>"
        "<div style='font-size:28px;color:#52d68a;font-weight:700'>EUR "
        + "{:,.2f}".format(total_eur) + "</div></div>"
        + week_chg_html + "</div>"
    )

    # -- Holdings table with week change --
    def _week_chg_for(ticker: str) -> float:
        for m in week_movements:
            if m.get("ticker") == ticker:
                return m.get("move_pct", 0)
        return 0.0

    def _holding_row_weekly(s: dict) -> str:
        ticker   = s.get("ticker", "")
        name     = (s.get("name") or "")[:26]
        p_raw    = s.get("price_eur")
        v_raw    = s.get("value_eur")
        shares   = s.get("shares") or 0
        p_str    = "{:.2f}".format(float(p_raw)) if p_raw not in (None, "", "--") else "--"
        v_str    = "{:.2f}".format(float(v_raw)) if v_raw not in (None, "", "--") else "--"
        if v_str == "--" and p_str != "--" and shares:
            v_str = "{:.2f}".format(float(p_str) * float(shares))

        wchg     = _week_chg_for(ticker)
        wcolor   = "#1a7a3a" if wchg >= 0 else "#c0392b"
        warrow   = "+" if wchg >= 0 else "-"
        wchg_cell = (
            "<span style='color:" + wcolor + ";font-weight:600'>"
            + warrow + " " + "{:.2f}".format(abs(wchg)) + "%"
            + "</span>"
        )

        rec      = (s.get("recommendation") or "").replace("_", " ")
        ms_stars = s.get("star_rating")
        ms_ar    = s.get("analyst_rating") or ""
        ar_color = (
            "#b8860b" if ms_ar == "Gold"
            else "#707070" if ms_ar == "Silver"
            else "#8B4513" if ms_ar == "Bronze"
            else "#c0392b" if ms_ar == "Negative"
            else "#555555"
        )
        if ms_stars:
            stars_str    = ("★" * ms_stars) + ("☆" * (5 - ms_stars))
            analyst_html = (
                "<span style='color:#b8860b'>" + stars_str + "</span>"
                + (" <span style='color:" + ar_color + ";font-size:10px'>" + ms_ar + "</span>" if ms_ar else "")
            )
        elif rec:
            rc           = "#1a7a3a" if "buy" in rec else "#c0392b" if "sell" in rec else "#b8860b"
            analyst_html = "<span style='color:" + rc + ";font-size:10px;text-transform:uppercase'>" + rec + "</span>"
        else:
            analyst_html = "<span style='color:#555555'>--</span>"

        bd = "border-bottom:1px solid #21293a;background:#87CEFB;color:#0a0a0a"
        return (
            "<tr>"
            "<td style='padding:8px 12px;" + bd + ";color:#06402B;font-weight:700'>" + ticker + "</td>"
            "<td style='padding:8px 12px;" + bd + ";color:#06402B;font-weight:600'>" + name + "</td>"
            "<td style='padding:8px 12px;" + bd + "'>" + (("EUR " + p_str) if p_str != "--" else "--") + "</td>"
            "<td style='padding:8px 12px;" + bd + "'>" + wchg_cell + "</td>"
            "<td style='padding:8px 12px;" + bd + "'>" + (str(shares) if shares else "--") + "</td>"
            "<td style='padding:8px 12px;" + bd + ";font-weight:700'>" + (("EUR " + v_str) if v_str != "--" else "--") + "</td>"
            "<td style='padding:8px 12px;" + bd + "'>" + analyst_html + "</td>"
            "</tr>"
        )

    def _holdings_table(items: list) -> str:
        heads = "".join(
            "<th style='padding:8px 12px;text-align:left;background:#87CEFB;"
            "color:#0a0a0a;font-size:10px;text-transform:uppercase;letter-spacing:1px'>"
            + h + "</th>"
            for h in ["Ticker", "Name", "Price EUR", "Week Chg", "Shares", "Value EUR", "Analyst"]
        )
        rows = "".join(
            _holding_row_weekly(s)
            for s in items
            if "error" not in s
        )
        return (
            "<table style='width:100%;border-collapse:collapse;"
            "background:#87CEFB;border-radius:8px;overflow:hidden'>"
            "<thead><tr>" + heads + "</tr></thead><tbody>" + rows + "</tbody></table>"
        )

    stocks_table = (
        "<h2 style='font-size:14px;color:#f0f2f5;margin:0 0 10px'>Stocks</h2>"
        + _holdings_table(snapshot.get("stocks", []))
        + "<h2 style='font-size:14px;color:#f0f2f5;margin:24px 0 10px'>ETFs</h2>"
        + _holdings_table(snapshot.get("etfs", []))
    )

    # -- Top movers block --
    movers_block = ""
    if week_movements:
        top  = sorted(week_movements, key=lambda x: abs(x.get("move_pct", 0)), reverse=True)[:8]
        rows = ""
        for m in top:
            mp  = m.get("move_pct", 0)
            col = "#52d68a" if mp >= 0 else "#f56565"
            rows += (
                "<tr>"
                "<td style='padding:9px 14px;border-bottom:1px solid #21293a;"
                "color:#4f9ef8;font-weight:600'>" + m.get("ticker", "") + "</td>"
                "<td style='padding:9px 14px;border-bottom:1px solid #21293a;"
                "color:#7d8fa8'>" + m.get("name", "")[:24] + "</td>"
                "<td style='padding:9px 14px;border-bottom:1px solid #21293a'>EUR "
                + "{:.2f}".format(m.get("from_eur", 0)) + "</td>"
                "<td style='padding:9px 14px;border-bottom:1px solid #21293a'>EUR "
                + "{:.2f}".format(m.get("to_eur", 0)) + "</td>"
                "<td style='padding:9px 14px;border-bottom:1px solid #21293a;"
                "color:" + col + ";font-weight:700'>"
                + ("+" if mp >= 0 else "") + "{:.2f}".format(mp) + "%</td>"
                "</tr>"
            )
        heads = "".join(
            "<th style='padding:8px 14px;text-align:left;background:#1c2330;"
            "color:#7d8fa8;font-size:10px;text-transform:uppercase;letter-spacing:1px'>"
            + h + "</th>"
            for h in ["Ticker", "Name", "Mon Open", "Fri Close", "Week Chg"]
        )
        movers_block = (
            "<h2 style='font-size:14px;color:#f0f2f5;margin:24px 0 10px'>"
            "Top Movers This Week</h2>"
            "<table style='width:100%;border-collapse:collapse;background:#1c2330;"
            "border-radius:8px;overflow:hidden;margin-bottom:24px'>"
            "<thead><tr>" + heads + "</tr></thead><tbody>" + rows + "</tbody></table>"
        )

    # -- Rating changes block --
    cutoff      = (datetime.utcnow() - timedelta(days=6)).strftime("%Y-%m-%d")
    all_changes = []
    for h in (intel_data.get("holdings") or []):
        for r in (h.get("ratings") or []):
            if (r.get("date", "") >= cutoff
                    and r.get("to_grade")
                    and (r.get("from_grade", "") or "").lower() != r.get("to_grade", "").lower()):
                all_changes.append({**r, "ticker": h["ticker"], "name": h.get("name", "")})
    all_changes.sort(key=lambda x: x.get("date", ""), reverse=True)

    ratings_block = ""
    if all_changes:
        def _rcrow(c):
            to_g  = c.get("to_grade", "")
            col   = (
                "#52d68a" if any(w in to_g.lower() for w in ["buy", "outperform", "overweight"])
                else "#f56565" if any(w in to_g.lower() for w in ["sell", "underperform", "underweight"])
                else "#f6ad55"
            )
            act   = c.get("action", "").lower()
            a_lbl = {"up": "UPGRADE", "down": "DOWNGRADE", "init": "INIT", "reit": "--"}.get(act, act)
            a_col = {"up": "#52d68a", "down": "#f56565", "init": "#4f9ef8"}.get(act, "#7d8fa8")
            bd    = "1px solid #21293a"
            return (
                "<tr>"
                "<td style='padding:8px 12px;border-bottom:" + bd + ";"
                "color:#4f9ef8;font-weight:600'>" + c.get("ticker", "") + "</td>"
                "<td style='padding:8px 12px;border-bottom:" + bd + ";"
                "color:#7d8fa8'>" + c.get("date", "") + "</td>"
                "<td style='padding:8px 12px;border-bottom:" + bd + "'>"
                + c.get("firm", "") + "</td>"
                "<td style='padding:8px 12px;border-bottom:" + bd + ";"
                "color:#7d8fa8;text-decoration:line-through'>"
                + (c.get("from_grade") or "--") + "</td>"
                "<td style='padding:8px 12px;border-bottom:" + bd + "'>-></td>"
                "<td style='padding:8px 12px;border-bottom:" + bd + ";color:" + col + ";"
                "font-weight:700'>" + to_g + "</td>"
                "<td style='padding:8px 12px;border-bottom:" + bd + ";color:" + a_col + ";"
                "font-size:10px'>" + a_lbl + "</td>"
                "</tr>"
            )
        rc_heads = "".join(
            "<th style='padding:8px 12px;text-align:left;background:#1c2330;"
            "color:#7d8fa8;font-size:10px;text-transform:uppercase;letter-spacing:1px'>"
            + h + "</th>"
            for h in ["Ticker", "Date", "Firm", "From", "", "To", "Action"]
        )
        ratings_block = (
            "<h2 style='font-size:14px;color:#f0f2f5;margin:24px 0 10px'>"
            "Rating Changes This Week</h2>"
            "<table style='width:100%;border-collapse:collapse;background:#1c2330;"
            "border-radius:8px;overflow:hidden;margin-bottom:24px'>"
            "<thead><tr>" + rc_heads + "</tr></thead>"
            "<tbody>" + "".join(_rcrow(c) for c in all_changes) + "</tbody></table>"
        )

    # -- News block --
    news_sections = ""
    for h in (intel_data.get("holdings") or []):
        articles = [a for a in (h.get("news") or []) if a.get("date", "") >= cutoff]
        if not articles:
            continue
        rows = ""
        for a in articles[:4]:
            url   = a.get("url", "#")
            title = a.get("title", "")
            src   = a.get("source", "")
            dt    = a.get("date", "")
            summ  = (a.get("summary") or "")[:140]
            rows += (
                "<tr><td style='padding:11px 14px;border-bottom:1px solid #21293a;"
                "vertical-align:top'>"
                "<a href='" + url + "' style='color:#4f9ef8;text-decoration:none;"
                "font-weight:600;font-size:12px;display:block;margin-bottom:4px'>"
                + title + "</a>"
                "<span style='color:#52d68a;font-size:10px'>" + src + "</span>"
                "<span style='color:#7d8fa8;font-size:10px'>"
                + (" - " + dt if dt else "") + "</span>"
                + ("<div style='color:#7d8fa8;font-size:11px;margin-top:3px'>"
                   + summ + "...</div>" if summ else "")
                + "</td></tr>"
            )
        news_sections += (
            "<div style='margin-bottom:18px'>"
            "<span style='color:#4f9ef8;font-weight:600'>" + h.get("ticker", "") + "</span>"
            "<span style='color:#7d8fa8;font-size:11px;margin-left:8px'>"
            + h.get("name", "") + "</span>"
            "<table style='width:100%;border-collapse:collapse;background:#1c2330;"
            "border-radius:8px;overflow:hidden;margin-top:8px'>"
            "<tbody>" + rows + "</tbody></table></div>"
        )
    if news_sections:
        news_sections = (
            "<h2 style='font-size:14px;color:#f0f2f5;margin:24px 0 12px'>"
            "News This Week</h2>" + news_sections
        )

    return (
        "<div style='" + _BASE + "'>"
        "<h1 style='font-size:20px;color:#f6ad55;margin:0 0 4px'>Weekly Summary</h1>"
        "<p style='color:#7d8fa8;margin:0 0 24px'>" + now + "</p>"
        + week_block
        + stocks_table
        + movers_block
        + ratings_block
        + news_sections
        + "<p style='color:#4a5568;font-size:10px;margin-top:24px'>"
        "Portfolio Intelligence - GitHub Actions</p>"
        "</div>"
    )


def next_week_calendar_html(calendar: dict, next_mon: str, next_fri: str) -> str:
    def _TH2(s):
        return (
            "<th style='padding:8px 12px;text-align:left;background:#87CEFB;"
            "color:#0a0a0a;font-size:10px;text-transform:uppercase;letter-spacing:1px'>"
            + s + "</th>"
        )

    def _td2(v, x=""):
        return (
            "<td style='padding:9px 12px;border-bottom:1px solid #21293a;"
            "background:#87CEFB;color:#0a0a0a;" + x + "'>"
            + str(v) + "</td>"
        )

    def _section(title, color, rows_html, cols):
        heads = "".join(_TH2(c) for c in cols)
        return (
            "<h2 style='font-size:14px;color:" + color + ";margin:0 0 10px'>"
            + title + "</h2>"
            "<table style='width:100%;border-collapse:collapse;background:#1c2330;"
            "border-radius:8px;overflow:hidden;margin-bottom:24px'>"
            "<thead><tr>" + heads + "</tr></thead><tbody>" + rows_html + "</tbody></table>"
        )

    earnings_block = ""
    if calendar.get("earnings"):
        rows = ""
        for e in calendar["earnings"]:
            eps = ("$" + "{:.2f}".format(e["eps_estimate"])) if e.get("eps_estimate") is not None else "--"
            rev = ("$" + "{:.1f}".format(e["revenue_est"] / 1e9) + "B") if (e.get("revenue_est") and e["revenue_est"] > 1e6) else "--"
            rows += (
                "<tr>"
                + _td2(e.get("date", ""),      "color:#7d8fa8")
                + _td2(e.get("ticker", ""),     "color:#4f9ef8;font-weight:600")
                + _td2(e.get("name", "")[:22],  "color:#7d8fa8")
                + _td2(eps,                      "color:#f6ad55")
                + _td2(rev,                      "color:#7d8fa8")
                + "</tr>"
            )
        earnings_block = _section(
            "Earnings Reports Next Week", "#f6ad55", rows,
            ["Date", "Ticker", "Company", "EPS Est.", "Rev Est."]
        )

    dividends_block = ""
    if calendar.get("dividends"):
        rows = ""
        for d in calendar["dividends"]:
            amt = ((d.get("currency", "") + " " + "{:.4f}".format(d["amount"]))
                   if d.get("amount") is not None else "--")
            rows += (
                "<tr>"
                + _td2(d.get("ex_date", ""),   "color:#7d8fa8")
                + _td2(d.get("ticker", ""),     "color:#4f9ef8;font-weight:600")
                + _td2(d.get("name", "")[:22],  "color:#7d8fa8")
                + _td2(amt,                      "color:#52d68a")
                + "</tr>"
            )
        dividends_block = _section(
            "Ex-Dividend Dates Next Week", "#52d68a", rows,
            ["Ex-Date", "Ticker", "Company", "Amount"]
        )

    splits_block = ""
    if calendar.get("splits"):
        rows = ""
        for s in calendar["splits"]:
            rows += (
                "<tr>"
                + _td2(s.get("date", ""),      "color:#7d8fa8")
                + _td2(s.get("ticker", ""),     "color:#4f9ef8;font-weight:600")
                + _td2(s.get("name", "")[:22],  "color:#7d8fa8")
                + _td2(s.get("ratio", "--"),     "color:#b794f4;font-weight:600")
                + "</tr>"
            )
        splits_block = _section(
            "Stock Splits Next Week", "#b794f4", rows,
            ["Date", "Ticker", "Company", "Ratio"]
        )

    if not earnings_block and not dividends_block and not splits_block:
        body = (
            "<div style='background:#1c2330;border-radius:8px;padding:18px 20px;"
            "color:#7d8fa8;font-size:12px;margin-bottom:24px'>"
            "No earnings, dividends, or splits scheduled for your holdings "
            "next week (" + next_mon + " - " + next_fri + ").</div>"
        )
    else:
        body = earnings_block + dividends_block + splits_block

    return (
        "<h2 style='font-size:15px;color:#f0f2f5;margin:0 0 4px'>"
        "Next Week's Important Dates</h2>"
        "<p style='color:#7d8fa8;font-size:11px;margin:0 0 16px'>"
        + next_mon + " - " + next_fri + "</p>"
        + body
    )
