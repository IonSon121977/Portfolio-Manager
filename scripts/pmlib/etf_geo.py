"""
etf_geo.py -- countries, regions and MSCI market type.

Country names come from three sources and are mapped to the English names Yahoo uses:
  Yahoo (direct stocks: headquarters country), SSGA (SPYY: "Trade Country Name" for every
  holding), iShares ("Portfolioallokation" tab: top countries of the fund + "Other",
  German names, issuer's legal seat).
A name that is not in the map is kept as it is (and logged), never dropped.

REGION: continent groups. MARKET: MSCI market classification. Checked against the results
of the MSCI 2026 Market Classification Review (23 Jun 2026): Korea stays Emerging; Greece
moves to Developed with the May 2027 index review -> change "Greece" below then.
"""

from .core import log

OTHER_COUNTRIES = "ETF other countries"      # iShares lists only its top countries + "Other"
NO_COUNTRY      = "No country"               # crypto, commodities
UNKNOWN         = "Unknown"                  # a direct stock without a country on Yahoo

# German / variant spellings -> Yahoo's English name (keys lower-case)
_ALIASES = {
    "vereinigte staaten": "United States", "usa": "United States", "us": "United States",
    "united states of america": "United States",
    "vereinigtes königreich": "United Kingdom", "großbritannien": "United Kingdom",
    "uk": "United Kingdom", "great britain": "United Kingdom",
    "schweiz": "Switzerland", "frankreich": "France", "deutschland": "Germany",
    "niederlande": "Netherlands", "spanien": "Spain", "schweden": "Sweden", "italien": "Italy",
    "dänemark": "Denmark", "belgien": "Belgium", "finnland": "Finland", "norwegen": "Norway",
    "irland": "Ireland", "österreich": "Austria", "polen": "Poland", "griechenland": "Greece",
    "tschechien": "Czech Republic", "tschechische republik": "Czech Republic",
    "czechia": "Czech Republic", "ungarn": "Hungary", "luxemburg": "Luxembourg",
    "russland": "Russia", "russian federation": "Russia",
    "korea": "South Korea", "südkorea": "South Korea", "korea (süd)": "South Korea",
    "republic of korea": "South Korea", "korea, republic of": "South Korea",
    "korea (south)": "South Korea",
    "hongkong": "Hong Kong", "indien": "India", "indonesien": "Indonesia",
    "philippinen": "Philippines", "singapur": "Singapore", "neuseeland": "New Zealand",
    "australien": "Australia", "kanada": "Canada", "brasilien": "Brazil", "mexiko": "Mexico",
    "kolumbien": "Colombia", "chile": "Chile", "peru": "Peru",
    "saudi-arabien": "Saudi Arabia", "katar": "Qatar",
    "vereinigte arabische emirate": "United Arab Emirates", "vae": "United Arab Emirates",
    "südafrika": "South Africa", "ägypten": "Egypt", "türkei": "Turkey", "türkiye": "Turkey",
    "volksrepublik china": "China", "china (festland)": "China",
}

# country -> (region, MSCI market)
_EUR, _NAM, _APAC, _LAT, _MEA = ("Europe", "North America", "Asia-Pacific",
                                 "Latin America", "Middle East & Africa")
DEV, EM, NA = "Developed", "Emerging", "Not classified"
_GEO = {
    "United States": (_NAM, DEV), "Canada": (_NAM, DEV),
    "Austria": (_EUR, DEV), "Belgium": (_EUR, DEV), "Denmark": (_EUR, DEV),
    "Finland": (_EUR, DEV), "France": (_EUR, DEV), "Germany": (_EUR, DEV),
    "Ireland": (_EUR, DEV), "Italy": (_EUR, DEV), "Netherlands": (_EUR, DEV),
    "Norway": (_EUR, DEV), "Portugal": (_EUR, DEV), "Spain": (_EUR, DEV),
    "Sweden": (_EUR, DEV), "Switzerland": (_EUR, DEV), "United Kingdom": (_EUR, DEV),
    "Luxembourg": (_EUR, DEV),
    "Greece": (_EUR, EM),                 # -> DEV from the May 2027 MSCI index review
    "Poland": (_EUR, EM), "Czech Republic": (_EUR, EM), "Hungary": (_EUR, EM),
    "Turkey": (_EUR, EM), "Russia": (_EUR, NA),       # MSCI: standalone since 2022
    "Australia": (_APAC, DEV), "Hong Kong": (_APAC, DEV), "Japan": (_APAC, DEV),
    "New Zealand": (_APAC, DEV), "Singapore": (_APAC, DEV),
    "China": (_APAC, EM), "India": (_APAC, EM), "Indonesia": (_APAC, EM),
    "South Korea": (_APAC, EM), "Malaysia": (_APAC, EM), "Philippines": (_APAC, EM),
    "Taiwan": (_APAC, EM), "Thailand": (_APAC, EM),
    "Brazil": (_LAT, EM), "Chile": (_LAT, EM), "Colombia": (_LAT, EM),
    "Mexico": (_LAT, EM), "Peru": (_LAT, EM),
    "Israel": (_MEA, DEV),
    "Egypt": (_MEA, EM), "Kuwait": (_MEA, EM), "Qatar": (_MEA, EM),
    "Saudi Arabia": (_MEA, EM), "South Africa": (_MEA, EM), "United Arab Emirates": (_MEA, EM),
}
_CANON = {c.lower(): c for c in _GEO}

# ETFs whose provider publishes no countries, with a fixed rule instead. Used only when the
# download has no country data. QDVE (S&P 500 IT): iShares' file has no country block; SSGA
# lists all QDVE holdings it also holds (99.3 % of QDVE, Dec 2026) as United States. By
# legal seat Accenture, Seagate, TE (Ireland) and NXP (Netherlands) differ: ~1.9 % of QDVE.
FIXED_COUNTRY = {"QDVE.DE": "United States"}


def fixed_countries(ticker: str, breakdown: dict) -> dict:
    """{country: pct} from FIXED_COUNTRY (cash share kept from the sector split), or {}."""
    from .etf_breakdown import CASH
    country = FIXED_COUNTRY.get(ticker)
    if not country:
        return {}
    cash = ((breakdown or {}).get("sectors") or {}).get(CASH, 0.0)
    return {k: round(v, 2) for k, v in ((country, 100.0 - cash), (CASH, cash)) if v > 0}


def map_country(name: str) -> str:
    n = " ".join((name or "").replace("\xa0", " ").split())
    if not n or n.lower() == "none":
        return ""
    low = n.lower()
    return _ALIASES.get(low) or _CANON.get(low) or n


def region_of(country: str) -> tuple:
    """-> (region, market) of a mapped country, or (None, None) if not a known country."""
    return _GEO.get(country, (None, None))


def _num(v: str) -> float:
    try:
        return float(str(v).strip().replace(".", "").replace(",", ".")
                     if "," in str(v) else str(v).strip())
    except ValueError:
        return 0.0


def allocation_countries(sheets: list, tag: str = "") -> dict:
    """
    iShares workbook tabs [(name, rows)] -> {country: pct} from the "Geography/Locations"
    block of the "Portfolioallokation" tab, scaled to 100. "Other" -> OTHER_COUNTRIES,
    "Cash und/oder Derivate" -> "Cash & other". {} if the block is not there.
    """
    from .etf_breakdown import CASH
    out, unknown = {}, set()
    for _name, rows in sheets or []:
        start = next((i for i, r in enumerate(rows) if r and r[0].strip().lower().startswith(
            ("geography", "geografie", "geographie", "länder", "standort", "location"))), None)
        if start is None:
            continue
        hdr = next((i for i in range(start, min(start + 5, len(rows)))
                    if rows[i] and rows[i][0].strip().lower() in ("kategorie", "category")), None)
        if hdr is None:
            continue
        for r in rows[hdr + 1:]:
            if len(r) < 2 or not r[0].strip():
                break
            label, w = r[0].strip(), _num(r[1])
            low = label.lower()
            if "cash" in low or "barmittel" in low or "derivat" in low:
                key = CASH
            elif low in ("other", "sonstige", "andere", "others"):
                key = OTHER_COUNTRIES
            else:
                key = map_country(label)
                if region_of(key)[0] is None:
                    unknown.add(label)
            out[key] = out.get(key, 0.0) + w
        break
    if unknown:
        log.warning(f"    [{tag}] country name(s) not in the map, kept as-is: {sorted(unknown)}")
    pos = {k: v for k, v in out.items() if v > 0}
    tot = sum(pos.values())
    return {k: round(v / tot * 100, 2) for k, v in sorted(pos.items(), key=lambda kv: -kv[1])} if tot else {}


def regions_and_markets(countries: dict) -> tuple:
    """
    Portfolio-level {country: pct} -> (regions {name: pct},
    markets [{name, pct, regions: [{name, pct}]}]). Labels that are not countries
    (ETF cash & other, ETF other countries, No country, "<ETF> (no breakdown)") stay as
    their own line in both.
    """
    regions, markets = {}, {}
    for c, pct in countries.items():
        reg, mkt = region_of(c)
        if reg is None:
            reg, mkt = c, None
        regions[reg] = regions.get(reg, 0.0) + pct
        m = markets.setdefault(mkt or c, {"pct": 0.0, "regions": {}})
        m["pct"] += pct
        if mkt:
            m["regions"][reg] = m["regions"].get(reg, 0.0) + pct
    reg_out = {k: round(v, 2) for k, v in sorted(regions.items(), key=lambda kv: -kv[1])}
    order = {DEV: 0, EM: 1, NA: 2}
    mkt_out = [{"name": k, "pct": round(v["pct"], 2),
                "regions": [{"name": r, "pct": round(p, 2)}
                            for r, p in sorted(v["regions"].items(), key=lambda kv: -kv[1])]}
               for k, v in sorted(markets.items(), key=lambda kv: (order.get(kv[0], 3), -kv[1]["pct"]))]
    return reg_out, mkt_out
