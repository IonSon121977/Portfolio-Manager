"""
etf_ishares.py -- full holdings of the iShares ETFs (EUNK, IS3N, QDVE, SEMI).

The "Herunterladen" button on the German product page
(https://www.ishares.com/de/privatanleger/de/produkte/<id>/) calls a BlackRock API that
returns an Excel-2003 XML workbook (Content-Type application/vnd.ms-excel). That works
from GitHub's runners. The old CSV URLs (/uk/.../latest-holdings.csv) answer
"400 Unknown site: uk" there, so they are only a last-resort fallback.
"""

import csv
import io
import re
import urllib.request
from urllib.parse import urljoin

from .core import log
from .etf_breakdown import breakdown_rows
from .etf_common import ETF_TOP_N, ISHARES_PRODUCTS, safe_str, safe_weight
from .etf_geo import allocation_countries
from .etf_spreadsheet import holdings_csv, spreadsheetml_sheets

HOST = "https://www.ishares.com"
API = ("https://www.blackrock.com/varnish-api/uk-retail01-product-data/product-data/"
       "api/v1/get-fund-document?appType=PRODUCT_PAGE&appSubType=ISHARES"
       "&targetSite=de-ishares-v2&locale=de_DE&portfolioId={id}"
       "&component=fundDownloadV2&userType=individual")

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

# asset classes that are not real holdings (EN + DE)
_SKIP_ASSET = ("cash", "barmittel", "money market", "geldmarkt",
               "future", "option", "fx", "devisen", "derivat")


# ── HTTP ────────────────────────────────────────────────────────────────────
def _get(url: str):
    """One request, fresh session, minimal headers -> (status, content-type, text, client)."""
    try:
        from curl_cffi import requests as _cr
        r = _cr.get(url, impersonate="chrome", headers={"Accept": "*/*"},
                    timeout=25, allow_redirects=True)
        return (r.status_code, r.headers.get("content-type", ""),
                r.content.decode("utf-8-sig", errors="replace"), "curl_cffi")
    except ImportError:
        req = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept": "*/*"})
        with urllib.request.urlopen(req, timeout=25) as r:
            return (r.status, r.headers.get("Content-Type", ""),
                    r.read().decode("utf-8-sig", errors="replace"), "urllib")


def _looks_like_csv(text: str) -> bool:
    head = text.lstrip()[:2000]
    return bool(head) and head[0] != "<" and "," in head


# ── download ────────────────────────────────────────────────────────────────
def download_ishares_table(prod_id: str, slug: str, tag: str) -> str:
    """Return the holdings table as CSV text. Raises ValueError if nothing works."""
    return download_ishares(prod_id, slug, tag)[0]


def download_ishares(prod_id: str, slug: str, tag: str) -> tuple:
    """
    -> (holdings table as CSV text, {country: pct} from the "Portfolioallokation" tab).
    The country dict is {} for a plain CSV (no such tab). Raises ValueError if nothing works.
    """
    tried, last = set(), ["no candidates"]

    def attempt(url: str):
        if url in tried:
            return None
        tried.add(url)
        try:
            status, ctype, text, client = _get(url)
        except Exception as e:
            last[0] = f"{url}: {e}"
            log.warning(f"    [{tag}] request error: {last[0]}")
            return None
        if status == 200 and _looks_like_csv(text):
            log.info(f"    [{tag}/{client}] CSV OK: {url}")
            return text, {}
        if status == 200 and text.lstrip().startswith("<?xml"):
            sheets = spreadsheetml_sheets(text)
            csv_text = holdings_csv(sheets) if sheets else None
            if csv_text:
                log.info(f"    [{tag}/{client}] Excel(XML) OK: {url[:90]}")
                return csv_text, allocation_countries(sheets, tag)
        snippet = re.sub(r"\s+", " ", text[:120])
        last[0] = f"HTTP {status} {ctype.split(';')[0]} {snippet!r}"
        log.warning(f"    [{tag}/{client}] {url} -> {last[0]}")
        return None

    # 1) the download endpoint behind the product page's button (portfolioId == product id)
    got = attempt(API.format(id=prod_id))
    if got:
        return got

    # 2) if that API ever changes: read the real link from the product page and try it
    page_url = f"{HOST}/de/privatanleger/de/produkte/{prod_id}/"
    try:
        status, _ctype, page, _client = _get(page_url)
        if status != 200:
            log.warning(f"    [{tag}] product page {page_url} -> HTTP {status}")
        else:
            norm = page.replace("\\/", "/").replace("\\u0026", "&").replace("&amp;", "&")
            raw = re.findall(
                r"""(?:href|src|data-[\w-]+|url|contentUrl|downloadUrl)["']?\s*[=:]\s*["']([^"'\s<>]+)""",
                norm, re.I)
            links = [urljoin(page_url, l) for l in raw
                     if re.search(r"holding|\.csv|\.ajax|download", l, re.I)
                     and not re.search(r"\.(pdf|png|jpe?g|svg|css|js)(\?|$)", l, re.I)]
            links = list(dict.fromkeys(links))
            log.info(f"    [{tag}] product page OK ({len(page)//1024} KB); "
                     f"{len(links)} download-like link(s): {links[:8]}")
            links.sort(key=lambda u: 0 if "csv" in u.lower() and "holding" in u.lower() else 1)
            for url in links[:6]:
                got = attempt(url)
                if got:
                    return got
    except Exception as e:
        log.warning(f"    [{tag}] product page lookup failed: {e}")

    # 3) legacy UK CSV URL (works from normal connections, blocked on GitHub's IPs)
    got = attempt(f"{HOST}/uk/individual/en/products/{prod_id}/{slug}/latest-holdings.csv")
    if got:
        return got
    raise ValueError(f"iShares did not return a usable file ({last[0]})")


# ── parse ───────────────────────────────────────────────────────────────────
def _find_header(raw: str) -> tuple:
    """CSV text -> (rows, index of the header row). Raises if there is no holdings table."""
    rows = list(csv.reader(io.StringIO(raw)))

    def has_weight(cells):
        return any(c.startswith(("weight", "gewicht")) for c in cells)

    hdr_idx = None
    for i, row in enumerate(rows):
        cells = [c.strip().lower() for c in row]
        if any("ticker" in c for c in cells) and has_weight(cells):
            hdr_idx = i
            break
    if hdr_idx is None:                       # looser: a weight column plus name/ticker
        for i, row in enumerate(rows):
            cells = [c.strip().lower() for c in row]
            if has_weight(cells) and any(c == "name" or "ticker" in c for c in cells):
                hdr_idx = i
                break
    if hdr_idx is None:
        raise ValueError(f"Could not find header row. First 200 chars: {raw[:200]!r}")
    return rows, hdr_idx


def parse_ishares_csv(raw: str, max_holdings: int = ETF_TOP_N) -> list:
    """CSV text (English or German headers) -> [{ticker, name, weight_pct}, ...]."""
    rows, hdr_idx = _find_header(raw)
    headers = [c.strip().lower() for c in rows[hdr_idx]]

    def col(*names):
        for n in names:
            for i, h in enumerate(headers):
                if n in h:
                    return i
        return None

    c_tick, c_name = col("ticker"), col("name")
    c_weight, c_asset = col("weight", "gewicht"), col("asset class", "anlageklasse")
    if c_weight is None:
        raise ValueError(f"No weight column. Headers: {headers}")
    need = max(c for c in (c_tick, c_name, c_weight) if c is not None)

    results = []
    for row in rows[hdr_idx + 1:]:
        if not row or len(row) <= need:
            continue
        tk = safe_str(row[c_tick]) if c_tick is not None else "—"
        nm = safe_str(row[c_name]) if c_name is not None else "—"
        if not tk or (tk in ("-", "—") and not nm):
            continue
        if c_asset is not None and len(row) > c_asset:
            if any(k in row[c_asset].strip().lower() for k in _SKIP_ASSET):
                continue
        results.append({"ticker": tk[:20], "name": nm[:40],
                        "weight_pct": safe_weight(row[c_weight])})
        if len(results) >= max_holdings:
            break
    return results


def ishares_breakdown(raw: str, tag: str = "") -> dict:
    """CSV text -> sector / currency split of the whole fund (see etf_breakdown.py) or None."""
    try:
        rows, hdr_idx = _find_header(raw)
        return breakdown_rows(rows, hdr_idx, tag)
    except Exception as e:
        log.warning(f"    [{tag}] sector / currency breakdown failed: {e}")
        return None


def get_ishares_data(ticker: str, max_holdings: int = ETF_TOP_N) -> tuple:
    """
    One download -> (top holdings, breakdown). breakdown = sector / currency split of all
    holdings + "countries" from the allocation tab (top countries + "ETF other countries").
    Raises on download / parse failure.
    """
    prod_id, slug, tag = ISHARES_PRODUCTS[ticker]
    raw, countries = download_ishares(prod_id, slug, tag)
    breakdown = ishares_breakdown(raw, tag)
    if countries and not (breakdown or {}).get("countries"):   # holdings file had no country column
        breakdown = dict(breakdown or {}, countries=countries)
    return parse_ishares_csv(raw, max_holdings), breakdown


def get_ishares_holdings(ticker: str, max_holdings: int = ETF_TOP_N) -> list:
    """Download + parse. Raises on failure; returns [] only if the table had no usable rows."""
    return get_ishares_data(ticker, max_holdings)[0]
