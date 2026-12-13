"""30 holdings per ETF (owner, 13 Dec 2026) - shown on the ETF tab and used for the exposure;
SXRV.DE (iShares NASDAQ 100) removed."""
import inspect
import json
import warnings

import openpyxl
import pytest

from conftest import FIXTURES, ROOT
from pmlib import etf_common, etf_holdings, etf_ishares, etf_ssga, etf_yfinance
from pmlib.etf_ishares import parse_ishares_csv
from pmlib.etf_spreadsheet import _spreadsheetml_to_csv
from pmlib.etf_ssga import parse_ssga_rows
from pmlib.exposure import compute_exposure


def ishares(name, n=etf_common.ETF_TOP_N):
    return parse_ishares_csv(_spreadsheetml_to_csv((FIXTURES / name).read_text(encoding="utf-8")), n)


def spyy_rows():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(FIXTURES / "ssga_spyy.xlsx", read_only=True, data_only=True)
        rows = list(wb.active.iter_rows(values_only=True))
    wb.close()
    return rows


def test_one_setting_of_30_is_the_default_everywhere():
    assert etf_common.ETF_TOP_N == 30
    for fn in (etf_holdings.get_etf_holdings_with_meta, etf_holdings.get_etf_holdings,
               etf_ishares.parse_ishares_csv, etf_ishares.get_ishares_data, etf_ishares.get_ishares_holdings,
               etf_ssga.parse_ssga_rows, etf_ssga.get_ssga_data, etf_ssga.get_ssga_holdings,
               etf_yfinance.get_yfinance_holdings):
        assert inspect.signature(fn).parameters["max_holdings"].default == 30, fn.__name__


@pytest.mark.parametrize("name, first, w30", [("ishares_eunk.xls", "ASML", None),
                                              ("ishares_qdve.xls", None, None),
                                              ("ishares_semi.xls", "2330", None)])
def test_real_ishares_files_give_the_30_largest(name, first, w30):
    h = ishares(name)
    full = ishares(name, 10000)
    assert len(h) == 30 and h == full[:30]
    assert [r["weight_pct"] for r in full] == sorted((r["weight_pct"] for r in full), reverse=True)
    if first:
        assert h[0]["ticker"] == first


def test_real_ssga_file_gives_the_30_largest():
    h = parse_ssga_rows(spyy_rows())
    full = parse_ssga_rows(spyy_rows(), 10000)
    assert len(h) == 30 and h == full[:30] and len(full) > 2000
    assert h[0]["name"] == "Apple Inc."


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(etf_common, "ETF_CACHE_F", tmp_path / "cache.json")
    return tmp_path / "cache.json"


def test_snapshot_download_and_cache_keep_30(monkeypatch, cache):
    """price_digest calls get_etf_holdings_with_meta(ticker) without a number."""
    monkeypatch.setattr(etf_holdings, "get_ishares_data",
                        lambda t, n: (ishares("ishares_eunk.xls", n), {"sectors": {"X": 100.0}}))
    holdings, meta = etf_holdings.get_etf_holdings_with_meta("EUNK.DE")
    assert len(holdings) == 30 and meta["source"] == "ishares"
    assert len(json.loads(cache.read_text())["EUNK.DE"]["holdings"]) == 30

    def blocked(t, n):
        raise OSError("HTTP 403")
    monkeypatch.setattr(etf_holdings, "get_ishares_data", blocked)
    holdings, meta = etf_holdings.get_etf_holdings_with_meta("EUNK.DE")
    assert meta["source"] == "ishares-cache" and len(holdings) == 30


def test_exposure_uses_all_30_holdings():
    h = ishares("ishares_eunk.xls")
    top30 = sum(r["weight_pct"] for r in h)
    snap = {"stocks": [{"ticker": "MSFT", "name": "Microsoft", "value_eur": 500.0}],
            "etfs": [{"ticker": "EUNK.DE", "name": "Europe", "value_eur": 500.0, "holdings": h}]}
    x = compute_exposure(snap)
    via = sum(r["via_etf_pct"] for r in x["companies"]) + x["other_companies_pct"]
    assert via == pytest.approx(50 * top30 / 100, abs=0.05)                   # 50 % ETF x top-30 share
    assert x["etf_rest_pct"] == pytest.approx(50 * (100 - top30) / 100, abs=0.01)


def test_sxrv_is_gone():
    cfg = json.loads((ROOT / "portfolio_config.json").read_text())
    tickers = [e["ticker"] for e in cfg["portfolio"]["etfs"]]
    assert "SXRV.DE" not in tickers and len(tickers) == 5
    assert "SXRV.DE" not in cfg.get("last_prices", {}) and "SXRV.DE" not in cfg.get("morning_prices", {})
    assert "SXRV.DE" not in etf_common.ISHARES_PRODUCTS
    assert "SXRV.DE" not in json.loads((ROOT / "docs" / "data" / "etf_holdings_cache.json").read_text())
    html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
    assert "top 25" not in html and "top-25" not in html and "top 30" in html
