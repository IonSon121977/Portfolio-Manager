"""
etf_breakdown.py -- sector and currency split of a whole ETF (every holding, not only the
top 25), from the holdings file: iShares "Sector" / "Market Currency" columns, SSGA
"Sector Classification" / "Currency" / "Trade Country Name" (countries: see etf_geo.py).

iShares' German file says "IT", "Gesundheitsversorgung", ...; the English one uses GICS
names. Both are mapped to the sector names Yahoo gives single stocks, so direct positions
and ETF parts add up in the Exposure view. A label that is not in the map is kept as it
is (and logged), never dropped.

Cash, FX hedges, futures and money-market lines go to one "Cash & other" bucket. FX
forwards come as +/- pairs; if that bucket nets out negative it is set to 0. The result
is scaled to 100 % so the split adds up to exactly the ETF's weight in the portfolio.
"""

from .core import log
from .etf_common import safe_weight

CASH = "Cash & other"

# lower-case iShares label -> Yahoo sector name
_SECTORS = {
    "Technology": ("it", "information technology", "informationstechnologie",
                   "informationstechnik", "technology", "technologie"),
    "Communication Services": ("communication", "communication services", "communications",
                               "kommunikation", "kommunikationsdienste",
                               "kommunikationsdienstleistungen", "telekommunikation",
                               "telecommunication services", "telekommunikationsdienste"),
    "Consumer Cyclical": ("consumer discretionary", "zyklische konsumgüter",
                          "nicht-basiskonsumgüter", "nicht-basis-konsumgüter",
                          "konsumgüter (zyklisch)", "zyklischer konsum",
                          "verbrauchsgüter (zyklisch)"),
    "Consumer Defensive": ("consumer staples", "basiskonsumgüter", "basis-konsumgüter",
                           "nichtzyklische konsumgüter", "nicht-zyklische konsumgüter",
                           "nichtzyklischer konsum", "konsumgüter (nicht-zyklisch)",
                           "verbrauchsgüter (nicht-zyklisch)"),
    "Financial Services": ("financials", "financial", "finanzen", "finanzwesen",
                           "finanzdienstleistungen", "finanzdienstleister", "finanzsektor"),
    "Healthcare": ("health care", "healthcare", "gesundheitsversorgung", "gesundheitswesen",
                   "gesundheit"),
    "Industrials": ("industrials", "industrie", "industriewerte", "industriegüter"),
    "Energy": ("energy", "energie"),
    "Basic Materials": ("materials", "materialien", "rohstoffe", "grundstoffe", "werkstoffe",
                        "roh-, hilfs- & betriebsstoffe", "roh-, hilfs- und betriebsstoffe"),
    "Real Estate": ("real estate", "immobilien"),
    "Utilities": ("utilities", "versorger", "versorgungsbetriebe", "versorgungsunternehmen",
                  "versorgung"),
    "Other": ("unassigned", "sonstige", "other"),                 # SSGA: rights, odd lots
}
SECTOR_MAP = {label.strip(): name for name, labels in _SECTORS.items() for label in labels}

_CASH_WORDS = ("cash", "barmittel", "money market", "geldmarkt", "future", "option",
               "fx", "devisen", "derivat", "collateral", "margin")

# same currency, different code: London pence, offshore renminbi
_CCY_ALIAS = {"GBX": "GBP", "GBP.": "GBP", "CNH": "CNY"}


def map_sector(label: str) -> str:
    """iShares sector label -> Yahoo sector name; unknown labels are returned unchanged."""
    return SECTOR_MAP.get((label or "").strip().lower(), (label or "").strip() or "Other")


def norm_ccy(code: str) -> str:
    c = (code or "").strip()
    c = "GBP" if c == "GBp" else c.upper()
    return _CCY_ALIAS.get(c, c) or "Other"


def _col(headers: list, *names):
    for n in names:
        for i, h in enumerate(headers):
            if n in h:
                return i
    return None


def _is_cash(asset: str, sector: str) -> bool:
    a, s = (asset or "").strip().lower(), (sector or "").strip().lower()
    if a and not any(k in a for k in ("aktie", "equity", "stock")):
        return any(k in a for k in _CASH_WORDS) or any(k in s for k in _CASH_WORDS)
    return any(k in s for k in ("cash", "barmittel", "derivat"))


def _scaled(d: dict) -> dict:
    d = {k: v for k, v in d.items() if v > 0}          # a net-negative cash bucket counts as 0
    tot = sum(d.values())
    if tot <= 0:
        return {}
    out = {k: round(v / tot * 100, 2) for k, v in sorted(d.items(), key=lambda kv: -kv[1])}
    return {k: v for k, v in out.items() if v > 0}        # drop lines that round to 0.00


def breakdown_rows(rows: list, hdr_idx: int, tag: str = "", weight_fn=safe_weight) -> dict:
    """
    rows: the holdings table (lists of cells), hdr_idx: index of its header row.
    -> {"sectors": {name: pct}, "currencies": {code: pct}[, "countries": {name: pct}]}
       (each adds up to 100), or None when the file has neither a sector nor a currency
       column. "countries" only when the file has a country column (SSGA does).
    weight_fn: turns a weight cell into percent (SSGA's numbers are already percent).
    """
    from .etf_geo import map_country, region_of
    headers = [str(c or "").strip().lower() for c in rows[hdr_idx]]
    c_weight  = _col(headers, "weight", "gewicht", "percent of fund")
    c_sector  = _col(headers, "sector", "sektor")
    c_ccy     = _col(headers, "market currency", "marktwährung", "marktwaehrung")
    if c_ccy is None:
        c_ccy = _col(headers, "währung", "currency")
    c_asset   = _col(headers, "asset class", "anlageklasse")
    c_country = _col(headers, "trade country", "country", "location", "standort")
    if c_weight is None or (c_sector is None and c_ccy is None):
        return None

    def cell(row, c):
        v = row[c] if c is not None and len(row) > c else None
        return "" if v is None else str(v)

    dims = {"sectors": {}, "currencies": {}, "countries": {}}
    unknown, unknown_c = set(), set()
    for row in rows[hdr_idx + 1:]:
        if not row or len(row) <= c_weight or not "".join(str(c or "") for c in row).strip():
            continue
        w = weight_fn(row[c_weight])
        if not w:
            continue
        sec_raw = cell(row, c_sector)
        if _is_cash(cell(row, c_asset), sec_raw):
            sec = ccy = ctry = CASH
        else:
            sec = map_sector(sec_raw)
            if sec_raw.strip() and sec_raw.strip().lower() not in SECTOR_MAP:
                unknown.add(sec_raw.strip())
            ccy = norm_ccy(cell(row, c_ccy))
            ctry = map_country(cell(row, c_country)) or "Unknown"
            if c_country is not None and region_of(ctry)[0] is None:
                unknown_c.add(ctry)
        for dim, key in (("sectors", sec), ("currencies", ccy), ("countries", ctry)):
            dims[dim][key] = dims[dim].get(key, 0.0) + w

    if unknown:
        log.warning(f"    [{tag}] sector label(s) not in the map, kept as-is: {sorted(unknown)}")
    if unknown_c:
        log.warning(f"    [{tag}] country name(s) not in the map, kept as-is: {sorted(unknown_c)}")
    out = {"sectors": _scaled(dims["sectors"]) if c_sector is not None else {},
           "currencies": _scaled(dims["currencies"]) if c_ccy is not None else {}}
    if c_country is not None:
        out["countries"] = _scaled(dims["countries"])
    return out if (out["sectors"] or out["currencies"]) else None
