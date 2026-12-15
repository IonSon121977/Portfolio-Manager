"""Sector / currency look-through for iShares ETFs (whole fund, from the holdings file)."""
import pytest

import price_digest
from conftest import FIXTURES
from pmlib import etf_common, etf_holdings, etf_ishares
from pmlib.etf_breakdown import CASH, map_sector, norm_ccy
from pmlib.etf_ishares import ishares_breakdown
from pmlib.etf_spreadsheet import _spreadsheetml_to_csv
from pmlib.exposure import compute_exposure

REAL = (FIXTURES / "ishares_semi.xls").read_text(encoding="utf-8")


# ── parsing the real SEMI workbook ──────────────────────────────────────────
def test_real_semi_file_covers_every_holding_not_only_the_top_25():
    b = ishares_breakdown(_spreadsheetml_to_csv(REAL), "SEMI")
    assert b["sectors"] == {"Technology": 99.59, CASH: 0.41}          # 271 equity rows, all "IT"
    c = b["currencies"]
    assert sum(c.values()) == pytest.approx(100, abs=0.05)
    assert list(c)[:5] == ["USD", "TWD", "JPY", "EUR", "KRW"]         # sorted, largest first
    assert c["TWD"] == 15.51 and c["USD"] == 63.54
    assert "NOK" in c and "MYR" in c                                    # small holdings beyond the top 25
    assert "CNH" not in c and c[CASH] == 0.41                          # CNH counted as CNY


def test_german_and_english_labels_map_to_yahoo_sector_names():
    assert map_sector("IT") == "Technology"
    assert map_sector("Gesundheitsversorgung") == "Healthcare"
    assert map_sector("Financials") == "Financial Services"
    assert map_sector("Consumer Discretionary") == "Consumer Cyclical"
    assert map_sector("Basiskonsumgüter") == "Consumer Defensive"
    assert map_sector("Kommunikation") == "Communication Services"
    assert map_sector("Materials") == "Basic Materials"
    assert map_sector("Brand-new label") == "Brand-new label"          # unknown: kept, not dropped
    assert norm_ccy("GBp") == norm_ccy("GBX") == "GBP" and norm_ccy("usd") == "USD"
    assert norm_ccy("CNH") == "CNY"                                    # offshore renminbi = same currency


def test_mixed_fund_with_fx_hedges_and_unknown_label(caplog):
    raw = ("Ticker,Name,Sector,Asset Class,Market Value,Weight (%),Market Currency\n"
           "ASML,ASML,Information Technology,Equity,1,40,EUR\n"
           "NOVN,NOVARTIS,Health Care,Equity,1,30,CHF\n"
           "SHEL,SHELL,Energy,Equity,1,20,GBX\n"
           "XYZ,ODD CO,Space Mining,Equity,1,9,USD\n"
           "EUR,EUR CASH,Cash and/or Derivatives,Cash,1,1.5,EUR\n"
           "FWD,FX FWD,Cash and/or Derivatives,FX,1,-2.0,USD\n")
    b = ishares_breakdown(raw, "T")
    # cash +1.5 and FX forward -2.0 net to -0.5 -> set to 0 and dropped; the rest scaled to 100
    assert b["sectors"] == {"Technology": 40.4, "Healthcare": 30.3, "Energy": 20.2, "Space Mining": 9.09}
    assert sum(b["sectors"].values()) == pytest.approx(100, abs=0.05)
    assert b["currencies"]["GBP"] == pytest.approx(20.2, abs=0.01)
    assert "Space Mining" in caplog.text                                 # unknown label is logged


def test_file_without_sector_or_currency_gives_none():
    raw = "Ticker,Name,Weight (%)\nAAPL,APPLE,10\n"
    assert ishares_breakdown(raw) is None


# ── download -> cache -> snapshot row ───────────────────────────────────────
@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(etf_common, "ETF_CACHE_F", tmp_path / "cache.json")


def test_breakdown_travels_with_the_download_and_the_cache(monkeypatch, cache):
    monkeypatch.setattr(etf_ishares, "_get", lambda url: (200, "application/vnd.ms-excel", REAL, "fake"))
    holdings, meta = etf_holdings.get_etf_holdings_with_meta("SEMI.AS")
    assert len(holdings) == 30 and meta["breakdown"]["sectors"]["Technology"] == 99.59
    assert etf_common._etf_cache_load()["SEMI.AS"]["breakdown"] == meta["breakdown"]

    monkeypatch.setattr(etf_ishares, "_get", lambda url: (400, "text/html", "Unknown site: uk", "fake"))
    _, meta2 = etf_holdings.get_etf_holdings_with_meta("SEMI.AS")      # blocked -> cache keeps the split
    assert meta2["source"] == "ishares-cache" and meta2["breakdown"] == meta["breakdown"]


def test_snapshot_row_gets_the_breakdown_not_the_meta(monkeypatch):
    bd = {"sectors": {"Technology": 100.0}, "currencies": {"USD": 100.0}}
    monkeypatch.setattr(price_digest, "get_stock_data",
                        lambda h, _="": {"ticker": h["ticker"], "name": h["name"], "price_eur": 10.0,
                                         "change_pct": 0.0})
    monkeypatch.setattr(price_digest, "get_period_changes", lambda d: {})
    monkeypatch.setattr(price_digest, "etf_fx_split", lambda d: {})            # FX downloads
    monkeypatch.setattr(price_digest, "get_etf_holdings_with_meta",
                        lambda t: ([], {"source": "ishares", "as_of": "x", "full_list": True, "breakdown": bd}))
    cfg = {"portfolio": {"stocks": [], "etfs": [{"ticker": "SEMI.AS", "name": "Semi", "shares": 1}]}}
    row = price_digest.build_snapshot(cfg)["etfs"][0]
    assert row["breakdown"] == bd and "breakdown" not in row["holdings_meta"]


# ── exposure view ───────────────────────────────────────────────────────────
def snap():
    return {"stocks": [
        {"ticker": "MSFT", "name": "Microsoft", "value_eur": 200.0, "sector": "Technology", "currency": "USD",
         "country": "United States"},
        {"ticker": "SIE", "name": "Siemens", "value_eur": 100.0, "sector": "Industrials", "currency": "EUR",
         "country": "Germany"}],
        "etfs": [
        {"ticker": "EUNK.DE", "name": "Europe", "value_eur": 500.0, "holdings": [],
         "breakdown": {"sectors": {"Industrials": 20.0, "Healthcare": 50.0, "Technology": 28.0, CASH: 2.0},
                       "currencies": {"EUR": 60.0, "GBP": 38.0, CASH: 2.0},
                       "countries": {"United Kingdom": 40.0, "Germany": 50.0, "ETF other countries": 8.0,
                                     CASH: 2.0}}},
        {"ticker": "SPYY.DE", "name": "ACWI", "value_eur": 200.0, "holdings": []}]}


def test_exposure_looks_through_ishares_and_keeps_an_etf_without_split_as_one_block():
    x = compute_exposure(snap())
    sec = {s["name"]: s["pct"] for s in x["sectors"]}
    assert sec == {"Technology": 20.0 + 50 * 0.28, "Healthcare": 25.0, "Industrials": 10.0 + 10.0,
                   "SPYY.DE (no breakdown)": 20.0, "ETF cash & other": 1.0}
    ccy = {s["name"]: s["pct"] for s in x["currencies"]}
    assert ccy == {"EUR": 10.0 + 30.0, "USD": 20.0, "GBP": 19.0,
                   "SPYY.DE (no breakdown)": 20.0, "ETF cash & other": 1.0}
    assert sum(sec.values()) == pytest.approx(100) and sum(ccy.values()) == pytest.approx(100)
    assert "ETFs (mixed)" not in sec and x["etfs_without_breakdown"] == ["SPYY.DE"]
    cty = {s["name"]: s["pct"] for s in x["countries"]}
    assert cty == {"Germany": 10.0 + 25.0, "United States": 20.0, "United Kingdom": 20.0,
                   "SPYY.DE (no breakdown)": 20.0, "ETF other countries": 4.0, "ETF cash & other": 1.0}


def test_watchlist_etf_with_breakdown_adds_nothing():
    s = snap()
    s["etfs"][0]["value_eur"] = 0.0                                     # not held
    sec = {r["name"]: r["pct"] for r in compute_exposure(s)["sectors"]}
    assert "Healthcare" not in sec and sum(sec.values()) == pytest.approx(100)
