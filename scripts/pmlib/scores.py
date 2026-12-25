"""
scores.py -- QVM stock score (0-100): Quality 40 %, Value 35 %, Momentum 25 %.

Computed in Python when fundamentals.json is written (the dashboard only displays it), so
the tests cover it. Single stocks only: ETFs get no score.

Each metric gives points within its bands (unchanged from the former dashboard version,
except where noted). Rules:
  - Yahoo's debtToEquity is in PERCENT (28.5 = 0.285); it is divided by 100 here.
  - A missing value is left out of the pillar (not counted as 0 points).
  - An implausible value (PLAUSIBLE below; e.g. a currency mismatch on Yahoo's side) is
    treated like a missing one and flagged "implausible".
  - Banks / insurers (Yahoo sector "Financial Services"): debt/equity, current ratio and
    gross margin do not apply and are left out ("n/a").
  - A pillar needs at least half of its applicable weight in usable values, otherwise it is
    None ("-"). The total uses the available pillars with their weights rescaled, and needs
    at least 2 of the 3 pillars.
  - "warnings": implausible values that were left out, and a currency mismatch (Yahoo
    quotes the stock in one currency but the company reports in another, e.g. a GDR / ADR;
    that is where Yahoo's ratios have been seen to go wrong). Shown as a data warning.
  - P/E: Yahoo's trailing P/E, else its forward P/E (there is no trailing one after a loss
    year); a forward P/E is labelled "P/E Ratio (forward)" in the breakdown.
  - Profit margin and P/E use the average net margin of the last 3-5 full years when Yahoo has
    them (fundamentals.fetch_margin_history), otherwise the last 12 months.
  - No score at all when Yahoo's P/E contradicts price / earnings per share (contradiction()).
  - "group" (High / Middle / Low) is what the dashboard shows. The score is a rough sorting aid;
    nothing shows that it predicts returns.
  - Momentum = 12-month and 6-month price change in EUR + position in the 52-week range.
    Analyst upside is shown for information only (no points).
The bands and weights are design choices, not taken from a published model.
"""

import math

WEIGHTS = {"quality": 0.40, "value": 0.35, "momentum": 0.25}
FINANCIAL_SECTORS = {"Financial Services"}
MIN_PILLAR_SHARE = 0.5          # of the pillar's applicable weight
MIN_PILLARS = 2
GROUPS = ((65, "High"), (50, "Middle"), (0, "Low"))     # total >= bound; the project's own choice
MAX_PE_GAP = 0.10               # Yahoo's P/E may differ this much from price / earnings per share

# value -> True if believable; outside -> "implausible", left out
PLAUSIBLE = {
    "fcf_yield": lambda v: -50 <= v <= 50,
    "ps":        lambda v: v >= 0.05,
    "pb":        lambda v: 0.05 <= v <= 200,
    "pe":        lambda v: v <= 0 or v >= 1,
}


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _pct(v):
    f = _num(v)
    return None if f is None else f * 100


def _band(v, bands):
    """bands: [(lower bound exclusive, points, reason), ...] high to low; last = fallback."""
    for bound, pts, reason in bands[:-1]:
        if v > bound:
            return pts, reason
    return bands[-1][1], bands[-1][2]


def _band_low(v, bands):
    """For 'lower is better': [(upper bound exclusive, points, reason), ...]."""
    for bound, pts, reason in bands[:-1]:
        if v < bound:
            return pts, reason
    return bands[-1][1], bands[-1][2]


def group_of(total) -> str:
    """High / Middle / Low: a few points are within the noise, so no exact ranking is shown."""
    return "" if total is None else next(g for bound, g in GROUPS if total >= bound)


def contradiction(h: dict) -> str:
    """
    Reason when Yahoo's figures contradict each other, else "". Its trailing P/E must be price /
    earnings per share; SMSN.L had 2.2 instead of 6.4 because Yahoo mixes two prices of the stock.
    Then nothing that uses the price can be trusted and the stock gets no score.
    """
    pe, eps, price = _num(h.get("pe_ratio")), _num(h.get("eps_ttm")), _num(h.get("price_native"))
    if h.get("pe_source") != "trailing" or not pe or not price or not eps or abs(eps) < 0.05:
        return ""
    calc = price / eps
    if abs(pe - calc) <= MAX_PE_GAP * abs(calc):
        return ""
    return (f"No score: Yahoo's figures contradict each other (P/E {pe:.1f}, but price / earnings "
            f"per share = {calc:.1f})")


def _inputs(h: dict) -> dict:
    price, lo, hi = _num(h.get("price_eur")), _num(h.get("52w_low")), _num(h.get("52w_high"))
    pos = None
    if price is not None and lo is not None and hi is not None and hi > lo:
        pos = min(100.0, max(0.0, (price - lo) / (hi - lo) * 100))
    fcf, mcap = _num(h.get("free_cashflow")), _num(h.get("market_cap"))
    de = _num(h.get("debt_to_equity"))
    margin, pe, ps = _pct(h.get("profit_margin")), _num(h.get("pe_ratio")), _num(h.get("ps_ratio"))
    # Average margin of 3-5 years instead of the last 12 months, and the P/E that follows from it
    # (price / sales : average margin), so a record year does not look both excellent and cheap.
    avg = _num((h.get("margin_history") or {}).get("margin_pct"))
    if avg is not None:
        margin = avg
        if avg and ps is not None and PLAUSIBLE["ps"](ps):
            pe = ps / (avg / 100)
    return {
        "roe": _pct(h.get("roe")), "margin": margin,
        "gmargin": _pct(h.get("gross_margin")), "rev_growth": _pct(h.get("revenue_growth")),
        "de": None if de is None else de / 100,                      # Yahoo: percent
        "cr": _num(h.get("current_ratio")), "qr": _num(h.get("quick_ratio")),
        "pb": _num(h.get("pb_ratio")), "pe": pe, "ps": ps,
        "fcf_yield": fcf / mcap * 100 if fcf is not None and mcap and mcap > 0 else None,
        "chg_12m": _num(h.get("chg_12m_pct")), "chg_6m": _num(h.get("chg_6m_pct")),
        "pos52": pos, "upside": _num(h.get("analyst_upside_pct")),
    }


# (pillar, label, input key, max points, scorer(v) -> (points, reason), not for financials)
def _metrics():
    return [
        ("quality", "ROE", "roe", 25, lambda v: _band(v, [
            (25, 25, "Excellent — top quartile (>25%)"), (15, 18, "Good (15-25%)"),
            (10, 12, "Fair (10-15%)"), (0, 6, "Weak but positive (<10%)"),
            (None, 0, "Negative — destroying equity value")]), False),
        ("quality", "Profit Margin", "margin", 20, lambda v: _band(v, [
            (20, 20, "Excellent — high-margin business (>20%)"), (10, 14, "Good (10-20%)"),
            (5, 9, "Moderate (5-10%)"), (0, 4, "Thin margin (<5%)"),
            (None, 0, "Loss-making — negative margin")]), False),
        ("quality", "Gross Margin", "gmargin", 15, lambda v: _band(v, [
            (60, 15, "Exceptional (>60%)"), (40, 12, "Good (40-60%)"),
            (25, 8, "Moderate (25-40%)"), (10, 4, "Thin (10-25%)"),
            (None, 0, "Very thin or negative gross margin")]), True),
        ("quality", "Revenue Growth", "rev_growth", 15, lambda v: _band(v, [
            (20, 15, "Strong growth (>20%)"), (10, 11, "Good growth (10-20%)"),
            (5, 8, "Moderate growth (5-10%)"), (0, 4, "Slow growth (<5%)"),
            (-5, 1, "Slight decline"), (None, 0, "Revenue declining significantly")]), False),
        ("quality", "Debt/Equity", "de", 15, lambda v: _band_low(v, [
            (0.3, 15, "Very low debt (D/E < 0.3)"), (0.7, 12, "Low debt (D/E 0.3-0.7)"),
            (1.5, 8, "Moderate debt (D/E 0.7-1.5)"), (3, 4, "High debt (D/E 1.5-3)"),
            (None, 0, "Very high debt (D/E > 3)")]), True),
        ("quality", "Current Ratio", "cr", 10, lambda v: _band(v, [
            (2, 10, "Strong liquidity (CR > 2)"), (1.5, 8, "Good liquidity (CR 1.5-2)"),
            (1, 5, "Adequate liquidity (CR 1-1.5)"),
            (None, 0, "Weak liquidity (CR < 1)")]), True),
        ("value", "P/B Ratio", "pb", 35, lambda v: _band_low(v, [
            (1, 35, "Below book value (P/B < 1)"), (1.5, 28, "P/B 1-1.5"),
            (2.5, 21, "P/B 1.5-2.5"), (4, 14, "P/B 2.5-4"), (6, 7, "P/B 4-6"),
            (None, 0, "P/B > 6")]), False),
        ("value", "P/E Ratio", "pe", 30, lambda v: (0, "Negative earnings (loss)") if v <= 0 else _band_low(v, [
            (12, 30, "P/E < 12"), (18, 24, "P/E 12-18"), (25, 18, "P/E 18-25"),
            (35, 10, "P/E 25-35"), (50, 4, "P/E 35-50"), (None, 0, "P/E > 50")]), False),
        ("value", "FCF Yield", "fcf_yield", 25, lambda v: _band(v, [
            (8, 25, "FCF yield > 8%"), (5, 20, "FCF yield 5-8%"), (3, 14, "FCF yield 3-5%"),
            (0, 7, "FCF yield 0-3%"), (None, 0, "Negative free cash flow")]), False),
        ("value", "P/S Ratio", "ps", 10, lambda v: _band_low(v, [
            (1, 10, "P/S < 1"), (2, 8, "P/S 1-2"), (4, 6, "P/S 2-4"), (8, 3, "P/S 4-8"),
            (12, 1, "P/S 8-12"), (None, 0, "P/S > 12")]), False),
        ("momentum", "12M Change", "chg_12m", 50, lambda v: _band(v, [
            (50, 50, "Up more than 50% in 12 months"), (25, 40, "Up 25-50%"),
            (10, 30, "Up 10-25%"), (0, 20, "Up 0-10%"), (-10, 10, "Down 0-10%"),
            (None, 0, "Down more than 10%")]), False),
        ("momentum", "6M Change", "chg_6m", 30, lambda v: _band(v, [
            (25, 30, "Up more than 25% in 6 months"), (12, 24, "Up 12-25%"),
            (5, 18, "Up 5-12%"), (0, 12, "Up 0-5%"), (-10, 6, "Down 0-10%"),
            (None, 0, "Down more than 10%")]), False),
        ("momentum", "52W Position", "pos52", 20, lambda v: _band(v, [
            (85, 17, "Near 52-week high (>85% of range)"), (70, 20, "Upper range (70-85%)"),
            (50, 16, "Above midpoint (50-70%)"), (35, 12, "Below midpoint (35-50%)"),
            (20, 8, "Lower range (20-35%)"), (None, 4, "Near 52-week low (<20%)")]), False),
    ]


_INFO = [
    ("quality", "Quick Ratio", "qr", "Shown for information — not scored"),
    ("momentum", "Analyst Upside %", "upside", "Mean analyst target vs price — shown for information, not scored"),
]


def calc_score(h: dict) -> dict:
    """-> {"total", "group", "quality", "value", "momentum", "coverage": {"used", "of"}, "warnings",
           "items": {pillar: [{label, value, points, max, status, reason}]}}"""
    x = _inputs(h)
    financial = (h.get("sector") or "") in FINANCIAL_SECTORS
    years = (h.get("margin_history") or {}).get("years")
    avg_pe = bool(years) and x["pe"] != _num(h.get("pe_ratio"))
    items = {p: [] for p in WEIGHTS}
    got = {p: [0.0, 0.0, 0.0] for p in WEIGHTS}      # points, usable max, applicable max
    used = of = 0
    for pillar, label, key, mx, scorer, not_fin in _metrics():
        v = x[key]
        item = {"label": label, "value": None if v is None else round(v, 2), "points": None,
                "max": mx}
        if key == "margin" and years:
            item["label"] = f"Profit Margin ({years}-year average)"
        elif key == "pe" and avg_pe:
            item["label"] = f"P/E Ratio ({years}-year average margin)"
        elif key == "pe" and v is not None and h.get("pe_source") == "forward":
            item["label"] = "P/E Ratio (forward)"
        if financial and not_fin:
            item.update(status="n/a", reason="Not applicable to banks / insurers")
            items[pillar].append(item)
            continue
        got[pillar][2] += mx
        of += 1
        if v is None:
            item.update(status="missing", reason="Not available")
        elif key in PLAUSIBLE and not PLAUSIBLE[key](v):
            item.update(status="implausible",
                        reason="Implausible value from Yahoo — left out of the score")
        else:
            pts, reason = scorer(v)
            if item["label"] == "P/E Ratio (forward)":
                reason += " — forward P/E (analysts' estimate): Yahoo has no trailing P/E"
            item.update(status="ok", points=pts, reason=reason)
            got[pillar][0] += pts
            got[pillar][1] += mx
            used += 1
        items[pillar].append(item)
    for pillar, label, key, reason in _INFO:
        v = x[key]
        items[pillar].append({"label": label, "value": None if v is None else round(v, 2),
                              "points": None, "max": 0, "status": "info", "reason": reason})

    pillars = {}
    for p, (pts, usable, applicable) in got.items():
        ok = applicable > 0 and usable >= MIN_PILLAR_SHARE * applicable
        pillars[p] = round(pts / usable * 100) if ok else None
    avail = {p: s for p, s in pillars.items() if s is not None}
    total = None
    if len(avail) >= MIN_PILLARS:
        wsum = sum(WEIGHTS[p] for p in avail)
        total = round(sum(WEIGHTS[p] * s for p, s in avail.items()) / wsum)
    warnings = [f"{it['label']}: implausible value {it['value']} left out"
                for p in items.values() for it in p if it["status"] == "implausible"]
    quote = (h.get("currency") or "").upper().replace("GBX", "GBP")
    fin = (h.get("financial_currency") or "").upper()
    if quote and fin and quote != fin:
        warnings.append(f"Quoted in {quote}, company reports in {fin}: Yahoo's valuation "
                        f"ratios may be distorted")
    problem = contradiction(h)
    if problem:
        total, pillars = None, {p: None for p in pillars}
        warnings.insert(0, problem)
    return {"total": total, "group": group_of(total), **pillars, "coverage": {"used": used, "of": of},
            "warnings": warnings, "items": items}
