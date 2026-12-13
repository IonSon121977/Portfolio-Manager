"""
etf_ssga.py -- holdings of SPDR/SSGA ETFs from the daily xlsx file (SPYY.DE).

The file lists every holding (~2,200 for SPYY) with sector, trading currency and
"Trade Country Name", so the sector / currency / country split covers the whole fund.
"""

import io
import urllib.request

from .core import log
from .etf_breakdown import breakdown_rows
from .etf_common import ETF_TOP_N, SSGA_PRODUCTS


def _weight(raw_w) -> float:
    """SSGA uses a comma as decimal separator in text cells: '0,854964' -> 0.854964."""
    try:
        if raw_w is None:
            return 0.0
        if isinstance(raw_w, str):
            return round(float(raw_w.replace(",", ".")), 4)
        return round(float(raw_w), 4)
    except (TypeError, ValueError):
        return 0.0


def _header(all_rows: list) -> int:
    hdr_idx = None
    for i, row in enumerate(all_rows):
        if row is None:
            continue
        cells = [str(c).strip().lower() if c is not None else "" for c in row]
        if sum(1 for k in ("security name", "isin", "percent of fund")
               if any(k in c for c in cells)) >= 2:
            hdr_idx = i
            break
    if hdr_idx is None:
        raise ValueError("Could not find header row in SSGA xlsx")
    return hdr_idx


def ssga_breakdown(all_rows: list, tag: str = "") -> dict:
    """Rows of the workbook -> sector / currency / country split of all holdings, or None."""
    try:
        return breakdown_rows(all_rows, _header(all_rows), tag, weight_fn=_weight)
    except Exception as e:
        log.warning(f"    [{tag}] sector / currency / country breakdown failed: {e}")
        return None


def parse_ssga_rows(all_rows: list, max_holdings: int = ETF_TOP_N) -> list:
    """Rows of the workbook -> [{ticker (ISIN), name, weight_pct}, ...]."""
    hdr_idx = _header(all_rows)
    headers = [str(c).strip().lower() if c else "" for c in all_rows[hdr_idx]]

    def col(name):
        return next((i for i, h in enumerate(headers) if name in h), None)

    c_tick, c_name, c_weight = col("isin"), col("security name"), col("percent of fund")
    if c_weight is None:
        raise ValueError(f"No weight column. Headers: {headers}")

    results = []
    for row in all_rows[hdr_idx + 1:]:
        if not row or all(c is None for c in row):
            continue
        tk = str(row[c_tick]).strip() if c_tick is not None and row[c_tick] else "—"
        nm = str(row[c_name]).strip() if c_name is not None and row[c_name] else "—"
        if tk in ("-", "—", "", "None") and nm in ("-", "—", "", "None"):
            continue
        if nm.upper() in ("CASH", "USD CASH", "EUR CASH", "FX") or tk.upper() == "CASH":
            continue
        results.append({"ticker": tk[:20], "name": nm[:40], "weight_pct": _weight(row[c_weight])})
        if len(results) >= max_holdings:
            break
    return results


def get_ssga_holdings(ticker: str, max_holdings: int = ETF_TOP_N) -> list:
    """Download + parse. Raises on failure."""
    return get_ssga_data(ticker, max_holdings)[0]


def _download_rows(ticker: str) -> list:
    import openpyxl
    req = urllib.request.Request(SSGA_PRODUCTS[ticker], headers={
        "User-Agent": "Mozilla/5.0 (compatible; portfolio-bot/1.0)",
        "Accept": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,*/*",
        "Referer": "https://www.ssga.com/",
    })
    with urllib.request.urlopen(req, timeout=25) as resp:
        xlsx = resp.read()
    import warnings
    with warnings.catch_warnings():
        # SSGA's file has no default style; openpyxl warns about it on every run. Harmless.
        warnings.filterwarnings("ignore", message="Workbook contains no default style")
        wb = openpyxl.load_workbook(io.BytesIO(xlsx), read_only=True, data_only=True)
    rows = list(wb.active.iter_rows(values_only=True))
    wb.close()
    return rows


def get_ssga_data(ticker: str, max_holdings: int = ETF_TOP_N) -> tuple:
    """One download -> (top holdings, breakdown). Raises on download / parse failure."""
    rows = _download_rows(ticker)
    return parse_ssga_rows(rows, max_holdings), ssga_breakdown(rows, ticker)
