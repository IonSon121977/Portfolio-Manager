"""
exposure.py -- where the money really sits, in % of the portfolio (never EUR or shares).

Companies: direct positions + the part held through ETFs (each ETF's weight x the
holding's weight in the ETF's top-30 list, etf_common.ETF_TOP_N). The same company is matched across ETFs and
direct positions by ISIN, otherwise by a normalised name ("Apple Inc." = "APPLE",
Alphabet class A + C = "ALPHABET"). Ticker symbols are not used for matching: iShares
lists local tickers ("2330", "SU" = Suncor) that collide with other markets.

Only each ETF's top 30 holdings are used, so "via ETFs" is a minimum; the rest is shown
as one line. By sector / currency / country look through the ETFs (etf_breakdown.py,
etf_geo.py): iShares and SSGA give every holding's sector and trading currency; SSGA also
every holding's country, iShares only its top countries + "ETF other countries". Region
(continent) and MSCI market (Developed / Emerging, with regions under each) are derived
from the countries. An ETF without a split stays one block "<ticker> (no breakdown)";
for countries, etf_geo.FIXED_COUNTRY can stand in (QDVE -> United States).
Cash, FX hedges and futures inside ETFs are one line "ETF cash & other".
"""

import re

from .etf_breakdown import CASH
from .etf_geo import NO_COUNTRY, UNKNOWN, fixed_countries, map_country, regions_and_markets

ETF_CASH = "ETF cash & other"

TOP_COMPANIES = 30

_DROP = {
    "INC", "INCORPORATED", "CORP", "CORPORATION", "CO", "COMPANY", "LTD", "LIMITED", "PLC",
    "AG", "SE", "SA", "NV", "N", "V", "HOLDING", "HOLDINGS", "GROUP", "CLASS", "CL", "A", "B",
    "C", "ORD", "REG", "THE", "ADR", "SHS", "PS", "PAR", "COM", "AND", "PREF", "USD",
}


def norm_name(name: str) -> str:
    tokens = re.sub(r"[^A-Z0-9]+", " ", (name or "").upper()).split()
    keep = [t for t in tokens
            if t not in _DROP and not t.startswith("SPONSOR") and not re.fullmatch(r"\d+", t)
            and len(t) > 1]                       # cut-off names: "Co. L" -> "L"
    return " ".join(keep) or (name or "").upper().strip()


def _kind(row: dict) -> str:
    t = row.get("ticker", "")
    if t.endswith("-USD"):
        return "crypto"
    if "=F" in t:
        return "commodity"
    return "stock"


def compute_exposure(snapshot: dict, isin_by_ticker: dict = None, names: dict = None) -> dict:
    """names: display names from portfolio_config.json (Yahoo's are often truncated / padded)."""
    isin_by_ticker = isin_by_ticker or {}
    names = names or {}
    stocks = [s for s in snapshot.get("stocks", []) if not s.get("error") and (s.get("value_eur") or 0) > 0]
    etfs   = [e for e in snapshot.get("etfs", []) if not e.get("error") and (e.get("value_eur") or 0) > 0]
    total  = sum(s["value_eur"] for s in stocks) + sum(e["value_eur"] for e in etfs)
    if total <= 0:
        return {"companies": [], "other_companies_pct": 0.0, "etf_rest_pct": 0.0,
                "sectors": [], "currencies": [], "countries": [], "regions": [], "markets": [],
                "etfs_without_breakdown": [], "countries_by_fixed_rule": []}

    companies = {}          # key -> {name, direct, via, etfs}
    key_by_isin = {}

    def _entry(key, name):
        return companies.setdefault(key, {"name": name, "direct": 0.0, "via": 0.0, "etfs": []})

    for s in stocks:
        key = norm_name(s.get("name") or s["ticker"])
        isin = isin_by_ticker.get(s["ticker"])
        if isin:
            key_by_isin[isin] = key
        label = names.get(s["ticker"]) or " ".join((s.get("name") or s["ticker"]).split())
        e = _entry(key, label)
        e["direct"] += s["value_eur"] / total * 100

    etf_rest = 0.0
    for etf in etfs:
        w_etf = etf["value_eur"] / total * 100
        listed = 0.0
        for h in etf.get("holdings") or []:
            hw = h.get("weight_pct") or 0
            if hw <= 0:
                continue
            listed += hw
            code = (h.get("ticker") or "").strip()
            key = key_by_isin.get(code) or norm_name(h.get("name") or code)
            e = _entry(key, " ".join((h.get("name") or code).split()))
            e["via"] += w_etf * hw / 100
            if etf["ticker"] not in e["etfs"]:
                e["etfs"].append(etf["ticker"])
        etf_rest += w_etf * max(0.0, 100 - listed) / 100

    rows = sorted(({"name": v["name"], "direct_pct": round(v["direct"], 2),
                    "via_etf_pct": round(v["via"], 2), "total_pct": round(v["direct"] + v["via"], 2),
                    "etfs": v["etfs"]} for v in companies.values()),
                  key=lambda r: r["total_pct"], reverse=True)

    sectors, currencies, countries = {}, {}, {}
    for s in stocks:
        w = s["value_eur"] / total * 100
        kind = _kind(s)
        sector = {"crypto": "Crypto", "commodity": "Commodities"}.get(kind) or s.get("sector") or "Other"
        ccy = (s.get("currency") or "EUR").upper()
        ccy = "GBP" if ccy == "GBX" else ccy
        country = NO_COUNTRY if kind != "stock" else (map_country(s.get("country")) or UNKNOWN)
        for target, key in ((sectors, sector), (currencies, ccy), (countries, country)):
            target[key] = target.get(key, 0) + w
    no_breakdown, fixed_rule = [], []
    for etf in etfs:
        w_etf = etf["value_eur"] / total * 100
        bd = etf.get("breakdown") or {}
        etf_countries = bd.get("countries")
        if not etf_countries:
            etf_countries = fixed_countries(etf["ticker"], bd)
            if etf_countries:
                fixed_rule.append(etf["ticker"])
        for target, part in ((sectors, bd.get("sectors")), (currencies, bd.get("currencies")),
                             (countries, etf_countries)):
            if not part:
                key = etf["ticker"] + " (no breakdown)"
                target[key] = target.get(key, 0) + w_etf
                if etf["ticker"] not in no_breakdown:
                    no_breakdown.append(etf["ticker"])
                continue
            for name, pct in part.items():
                key = ETF_CASH if name == CASH else name
                target[key] = target.get(key, 0) + w_etf * pct / 100
    regions, markets = regions_and_markets(countries)

    def _list(d):
        return [{"name": k, "pct": round(v, 2)} for k, v in sorted(d.items(), key=lambda kv: -kv[1])
                if round(v, 2) > 0]                       # no "0.00 %" lines

    return {
        "companies":           rows[:TOP_COMPANIES],
        "other_companies_pct": round(sum(r["total_pct"] for r in rows[TOP_COMPANIES:]), 2),
        "etf_rest_pct":        round(etf_rest, 2),
        "sectors":             _list(sectors),
        "currencies":          _list(currencies),
        "countries":           _list(countries),
        "regions":             _list(regions),
        "markets":             markets,
        "etfs_without_breakdown": no_breakdown,
        "countries_by_fixed_rule": fixed_rule,
    }
