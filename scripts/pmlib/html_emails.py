from datetime import datetime


# -- EMAIL HTML TEMPLATES -----------------------------------------------------
_BASE = (
    "font-family:'Arial',sans-serif;background:#161b22;"
    "color:#f0f2f5;padding:32px;max-width:680px;margin:auto;border-radius:12px"
)


def _TH(s):
    return (
        "<th style='padding:8px 12px;text-align:left;background:#87CEFB;"
        "color:#0a0a0a;font-size:10px;text-transform:uppercase;"
        "letter-spacing:1px'>" + s + "</th>"
    )


def _td(v, x=""):
    return (
        "<td style='padding:8px 12px;border-bottom:1px solid #21293a;"
        "background:#87CEFB;color:#0a0a0a;" + x + "'>"
        + str(v) + "</td>"
    )


def _holding_row(s: dict) -> str:
    chg          = s.get("change_pct") or 0
    price_native = s.get("price_native") or 0
    prev_close   = s.get("prev_close")   or 0
    market_closed = (abs(chg) < 0.001 and price_native > 0
                     and abs(price_native - prev_close) < 0.001)
    color = "#7d8fa8" if market_closed else ("#1a7a3a" if chg >= 0 else "#c0392b")
    arrow = "+" if chg >= 0 else "-"

    # Analyst cell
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
        stars_str = ("★" * ms_stars) + ("☆" * (5 - ms_stars))
        if ms_ar:
            analyst_html = (
                "<span style='color:#b8860b'>" + stars_str + "</span>"
                " <span style='color:" + ar_color + ";font-size:10px'>" + ms_ar + "</span>"
            )
        else:
            analyst_html = "<span style='color:#b8860b'>" + stars_str + "</span>"
    elif rec:
        rc           = "#1a7a3a" if "buy" in rec else "#c0392b" if "sell" in rec else "#b8860b"
        analyst_html = (
            "<span style='color:" + rc + ";font-size:10px;text-transform:uppercase'>"
            + rec + "</span>"
        )
    else:
        analyst_html = "<span style='color:#555555'>--</span>"

    p_raw  = s.get("price_eur")
    v_raw  = s.get("value_eur")
    shares = s.get("shares") or 0
    p_str  = "{:.2f}".format(float(p_raw)) if p_raw not in (None, "", "--") else "--"
    v_str  = "{:.2f}".format(float(v_raw)) if v_raw not in (None, "", "--") else "--"
    if v_str == "--" and p_str != "--" and shares:
        v_str = "{:.2f}".format(float(p_str) * float(shares))

    closed_badge = (
        "<span style='color:#555555;font-size:9px'> mkt closed</span>"
        if market_closed else ""
    )
    chg_cell = (
        "<span style='color:" + color + ";font-weight:600'>"
        + arrow + " " + "{:.2f}".format(abs(chg)) + "%"
        + "</span>" + closed_badge
    )

    return (
        "<tr>"
        + _td(s.get("ticker", "") + (" ⚠" if s.get("stale") else ""), "color:#06402B;font-weight:700")
        + _td((s.get("name") or "")[:26], "color:#06402B;font-weight:600")
        + _td(("EUR " + p_str) if p_str != "--" else "--", "color:#0a0a0a")
        + _td(chg_cell)
        + _td(str(shares) if shares else "--", "color:#0a0a0a")
        + _td(("EUR " + v_str) if v_str != "--" else "--", "color:#0a0a0a;font-weight:700")
        + _td(analyst_html)
        + "</tr>"
    )


def _table(rows: str) -> str:
    heads = "".join(_TH(h) for h in
                    ["Ticker", "Name", "Price EUR", "Day Chg", "Shares", "Value EUR", "Analyst"])
    return (
        "<table style='width:100%;border-collapse:collapse;"
        "background:#87CEFB;border-radius:8px;overflow:hidden'>"
        "<thead><tr>" + heads + "</tr></thead><tbody>" + rows + "</tbody></table>"
    )


def digest_html(snapshot: dict, label: str) -> str:
    total    = snapshot.get("total_eur", 0)
    stk_rows = "".join(_holding_row(s) for s in snapshot.get("stocks", []) if "error" not in s)
    etf_rows = "".join(_holding_row(e) for e in snapshot.get("etfs",   []) if "error" not in e)
    now      = datetime.utcnow().strftime("%A, %d %B %Y - %H:%M UTC")
    return (
        "<div style='" + _BASE + "'>"
        "<div style='font-size:10px;color:#7d8fa8;text-transform:uppercase;"
        "letter-spacing:2px;margin-bottom:6px'>Portfolio Digest</div>"
        "<h1 style='font-size:20px;color:#4f9ef8;margin:0 0 4px'>Portfolio Digest - " + label + "</h1>"
        "<p style='color:#7d8fa8;margin:0 0 20px'>" + now + "</p>"
        "<p style='font-size:24px;color:#52d68a;margin:0 0 24px'>Total: <strong>EUR "
        + "{:,.2f}".format(total) + "</strong></p>"
        "<h2 style='font-size:14px;color:#f0f2f5;margin:0 0 10px'>Stocks</h2>"
        + _table(stk_rows)
        + "<h2 style='font-size:14px;color:#f0f2f5;margin:24px 0 10px'>ETFs</h2>"
        + _table(etf_rows)
        + "<p style='color:#4a5568;font-size:10px;margin-top:24px'>"
        "Portfolio Intelligence - GitHub Actions - Yahoo Finance</p>"
        "</div>"
    )


def movement_html(ticker: str, name: str, price_now: float,
                  price_prev: float, move_pct: float) -> str:
    color = "#52d68a" if move_pct > 0 else "#f56565"
    arrow = "UP" if move_pct > 0 else "DOWN"
    now   = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    return (
        "<div style='" + _BASE + "'>"
        "<h1 style='font-size:26px;color:" + color + ";margin:0 0 8px'>"
        + arrow + " " + ticker + "</h1>"
        "<p style='color:#7d8fa8;margin:0 0 20px'>" + name + "</p>"
        "<table style='width:100%;border-collapse:collapse;"
        "background:#1c2330;border-radius:8px;overflow:hidden'>"
        "<tr><td style='padding:12px 16px;color:#7d8fa8'>Previous close</td>"
        "<td style='padding:12px 16px;font-weight:600'>EUR "
        + "{:.2f}".format(price_prev) + "</td></tr>"
        "<tr><td style='padding:12px 16px;color:#7d8fa8'>Current price</td>"
        "<td style='padding:12px 16px;font-weight:600;color:" + color + "'>EUR "
        + "{:.2f}".format(price_now) + "</td></tr>"
        "<tr><td style='padding:12px 16px;color:#7d8fa8'>Change</td>"
        "<td style='padding:12px 16px;font-size:22px;font-weight:700;color:" + color + "'>"
        + arrow + " " + "{:.2f}".format(abs(move_pct)) + "%</td></tr>"
        "</table>"
        "<p style='color:#4a5568;font-size:10px;margin-top:20px'>" + now + "</p>"
        "</div>"
    )


def rating_change_html(ticker: str, name: str, changes: list) -> str:
    def _row(c):
        to_g   = c.get("to_grade", "")
        tl     = to_g.lower()
        col    = (
            "#52d68a" if any(w in tl for w in ["buy", "outperform", "overweight", "positive"])
            else "#f56565" if any(w in tl for w in ["sell", "underperform", "underweight", "negative"])
            else "#f6ad55"
        )
        action = c.get("action", "").lower()
        badge_map = {
            "up":   "<span style='color:#52d68a;font-size:10px'>UPGRADE</span>",
            "down": "<span style='color:#f56565;font-size:10px'>DOWNGRADE</span>",
            "init": "<span style='color:#4f9ef8;font-size:10px'>INITIATION</span>",
            "reit": "<span style='color:#7d8fa8;font-size:10px'>REITERATE</span>",
        }
        bd = "1px solid #21293a"
        return (
            "<tr>"
            "<td style='padding:9px 12px;border-bottom:" + bd + ";color:#7d8fa8'>"
            + c.get("date", "") + "</td>"
            "<td style='padding:9px 12px;border-bottom:" + bd + ";font-weight:600'>"
            + c.get("firm", "") + "</td>"
            "<td style='padding:9px 12px;border-bottom:" + bd + ";"
            "color:#7d8fa8;text-decoration:line-through'>"
            + (c.get("from_grade") or "--") + "</td>"
            "<td style='padding:9px 12px;border-bottom:" + bd + "'>-></td>"
            "<td style='padding:9px 12px;border-bottom:" + bd + ";color:" + col + ";"
            "font-weight:700'>" + to_g + "</td>"
            "<td style='padding:9px 12px;border-bottom:" + bd + "'>"
            + badge_map.get(action, "") + "</td>"
            "</tr>"
        )

    rows  = "".join(_row(c) for c in changes)
    heads = "".join(_TH(h) for h in ["Date", "Firm", "From", "", "To", "Action"])
    now   = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    return (
        "<div style='" + _BASE + "'>"
        "<h1 style='font-size:24px;color:#b794f4;margin:0 0 6px'>" + ticker + "</h1>"
        "<p style='color:#7d8fa8;margin:0 0 24px'>" + name + "</p>"
        "<table style='width:100%;border-collapse:collapse;"
        "background:#1c2330;border-radius:8px;overflow:hidden'>"
        "<thead><tr>" + heads + "</tr></thead><tbody>" + rows + "</tbody></table>"
        "<p style='color:#4a5568;font-size:10px;margin-top:20px'>" + now + "</p>"
        "</div>"
    )


def news_digest_html(holdings_with_news: list, run_label: str) -> str:
    now = datetime.utcnow().strftime("%A, %d %B %Y - %H:%M UTC")

    def _section(h):
        articles = h.get("news", [])
        if not articles:
            return ""
        rows = ""
        for a in articles:
            src   = a.get("source", "")
            d     = a.get("date", "")
            summ  = (a.get("summary") or "")[:160]
            if summ and not summ.endswith((".", "...")):
                summ += "..."
            url   = a.get("url", "#")
            title = a.get("title", "")
            rows += (
                "<tr><td style='padding:12px 14px;border-bottom:1px solid #21293a;"
                "vertical-align:top'>"
                "<a href='" + url + "' style='color:#4f9ef8;text-decoration:none;"
                "font-weight:600;font-size:12.5px;display:block;margin-bottom:5px'>"
                + title + "</a>"
                "<span style='color:#52d68a;font-size:11px'>" + src + "</span>"
                "<span style='color:#7d8fa8;font-size:11px'>"
                + (" - " + d if d else "") + "</span>"
                + ("<div style='color:#7d8fa8;font-size:11px;margin-top:4px'>"
                   + summ + "</div>" if summ else "")
                + "</td></tr>"
            )
        return (
            "<div style='margin-bottom:20px'>"
            "<span style='color:#4f9ef8;font-weight:600'>" + h["ticker"] + "</span>"
            " <span style='color:#7d8fa8;font-size:11px'>" + h.get("name", "") + "</span>"
            "<table style='width:100%;border-collapse:collapse;background:#1c2330;"
            "border-radius:8px;overflow:hidden;margin-top:8px'>"
            "<tbody>" + rows + "</tbody></table></div>"
        )

    sections = "".join(_section(h) for h in holdings_with_news)
    total    = sum(len(h.get("news", [])) for h in holdings_with_news)
    return (
        "<div style='" + _BASE + "'>"
        "<h1 style='font-size:20px;color:#52d68a;margin:0 0 4px'>"
        "News Digest - " + run_label + "</h1>"
        "<p style='color:#7d8fa8;margin:0 0 6px'>" + now + "</p>"
        "<p style='color:#7d8fa8;font-size:11px;margin:0 0 24px'>"
        + str(total) + " article(s) across "
        + str(len(holdings_with_news)) + " holding(s)</p>"
        + sections
        + "<p style='color:#4a5568;font-size:10px;margin-top:16px'>"
        "Portfolio Intelligence - GitHub Actions</p>"
        "</div>"
    )
