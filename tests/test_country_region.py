"""Country / region / MSCI market look-through: real EUNK (iShares) and SPYY (SSGA) files."""
import warnings

import openpyxl
import pytest

from conftest import FIXTURES
from pmlib import etf_common, etf_holdings, etf_ishares, etf_ssga
from pmlib.etf_breakdown import CASH
from pmlib.etf_geo import (OTHER_COUNTRIES, allocation_countries, map_country, region_of,
                           regions_and_markets)
from pmlib.etf_spreadsheet import spreadsheetml_sheets
from pmlib.etf_ssga import parse_ssga_rows, ssga_breakdown
from pmlib.exposure import compute_exposure

EUNK = (FIXTURES / "ishares_eunk.xls").read_text(encoding="utf-8")
SEMI = (FIXTURES / "ishares_semi.xls").read_text(encoding="utf-8")


def spyy_rows():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(FIXTURES / "ssga_spyy.xlsx", read_only=True, data_only=True)
        rows = list(wb.active.iter_rows(values_only=True))
    wb.close()
    return rows


# ── names, regions, markets ─────────────────────────────────────────────────
def test_country_names_from_all_three_sources_meet():
    assert map_country("Vereinigtes Königreich") == "United Kingdom"
    assert map_country("Vereinigte Staaten") == "United States"
    assert map_country("Korea") == map_country("Republic Of Korea") == "South Korea"
    assert map_country("Russian Federation") == "Russia"
    assert map_country("Schweiz") == "Switzerland" and map_country("Niederlande") == "Netherlands"
    assert map_country("Atlantis") == "Atlantis"                       # unknown: kept, not dropped
    assert map_country("None") == map_country("") == ""


def test_msci_classification_2026():
    assert region_of("South Korea") == ("Asia-Pacific", "Emerging")    # stays EM (June 2026 review)
    assert region_of("Taiwan") == ("Asia-Pacific", "Emerging")
    assert region_of("Greece") == ("Europe", "Emerging")               # Developed only from May 2027
    assert region_of("Israel") == ("Middle East & Africa", "Developed")
    assert region_of("Hong Kong") == ("Asia-Pacific", "Developed")
    assert region_of("Russia") == ("Europe", "Not classified")
    assert region_of("Atlantis") == (None, None)


def test_ssga_unassigned_sector_counts_as_other():
    from pmlib.etf_breakdown import map_sector
    assert map_sector("Unassigned") == "Other"


# ── iShares: "Portfolioallokation" tab ──────────────────────────────────────
def test_eunk_allocation_tab_countries():
    c = allocation_countries(spreadsheetml_sheets(EUNK), "EUNK")
    assert list(c)[:4] == ["United Kingdom", "Switzerland", "France", "Germany"]
    assert c["United Kingdom"] == 22.92 and c["Belgium"] == 1.95
    assert c[OTHER_COUNTRIES] == 4.24 and c[CASH] == 0.34
    assert sum(c.values()) == pytest.approx(100, abs=0.05)


def test_semi_allocation_korea_is_mapped():
    c = allocation_countries(spreadsheetml_sheets(SEMI), "SEMI")
    assert c["United States"] == 63.52 and c["South Korea"] == 5.45 and "Korea" not in c


def test_unknown_country_in_allocation_is_kept_and_logged(caplog):
    sheets = [("Portfolioallokation", [["Geography/Locations"], ["Per", "x"], ["Kategorie", "Fonds", ""],
                                       ["Deutschland", "60.0"], ["Atlantis", "40.0"], []])]
    assert allocation_countries(sheets, "T") == {"Germany": 60.0, "Atlantis": 40.0}
    assert "Atlantis" in caplog.text


def test_eunk_whole_fund_sectors_match_ishares_own_allocation():
    """Sector split computed from all 379 holdings vs. iShares' own figures (03 Dec 2026)."""
    monkey = {"Financial Services": 24.02, "Industrials": 18.15, "Healthcare": 14.69,
              "Consumer Defensive": 9.31, "Technology": 7.94, "Consumer Cyclical": 6.07}
    b = etf_ishares.ishares_breakdown(etf_ishares.holdings_csv(spreadsheetml_sheets(EUNK)), "EUNK")
    for name, pct in monkey.items():
        assert b["sectors"][name] == pytest.approx(pct, abs=0.05), name
    assert b["currencies"]["GBP"] == 22.25 and "countries" not in b      # no country column in holdings


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(etf_common, "ETF_CACHE_F", tmp_path / "cache.json")


def test_ishares_download_carries_countries_into_breakdown_and_cache(monkeypatch, cache):
    monkeypatch.setattr(etf_ishares, "_get", lambda url: (200, "application/vnd.ms-excel", EUNK, "fake"))
    holdings, meta = etf_holdings.get_etf_holdings_with_meta("EUNK.DE")
    assert holdings[0]["ticker"] == "ASML" and len(holdings) == 25
    bd = meta["breakdown"]
    assert bd["countries"]["United Kingdom"] == 22.92 and bd["sectors"]["Financial Services"] > 24
    assert etf_common._etf_cache_load()["EUNK.DE"]["breakdown"]["countries"] == bd["countries"]


# ── SSGA / SPYY: every holding has sector, currency, country ────────────────
def test_spyy_whole_fund_split():
    b = ssga_breakdown(spyy_rows(), "SPYY")
    s, c, k = b["sectors"], b["currencies"], b["countries"]
    assert s["Technology"] == 29.56 and s["Financial Services"] == 16.81 and "Unassigned" not in s
    assert all(v > 0 for d in (s, c, k) for v in d.values())              # no "0.00 %" lines
    assert c["USD"] == 65.17 and c["JPY"] == 5.07
    assert k["United States"] == 64.66 and k["South Korea"] == 2.16 and "Republic Of Korea" not in k
    assert len(k) > 40                                                     # far beyond a top-10 list
    for d in (s, c, k):
        assert sum(d.values()) == pytest.approx(100, abs=0.05)


def test_spyy_top_holdings_unchanged():
    h = parse_ssga_rows(spyy_rows())
    assert len(h) == 25 and h[0] == {"ticker": "US0378331005", "name": "Apple Inc.", "weight_pct": 5.1498}


def test_ssga_source_returns_the_breakdown(monkeypatch, cache):
    rows = spyy_rows()
    monkeypatch.setattr(etf_ssga, "_download_rows", lambda t: rows)
    holdings, meta = etf_holdings.get_etf_holdings_with_meta("SPYY.DE")
    assert meta["source"] == "ssga" and len(holdings) == 25
    assert meta["breakdown"]["countries"]["Japan"] == 5.07


# ── exposure: country, region, market ──────────────────────────────────────
def test_regions_and_markets_from_countries():
    regions, markets = regions_and_markets({"United States": 50.0, "Germany": 20.0, "Taiwan": 10.0,
                                            "South Korea": 5.0, "ETF other countries": 10.0,
                                            "ETF cash & other": 5.0})
    assert regions == {"North America": 50.0, "Europe": 20.0, "Asia-Pacific": 15.0,
                       "ETF other countries": 10.0, "ETF cash & other": 5.0}
    assert [m["name"] for m in markets] == ["Developed", "Emerging", "ETF other countries", "ETF cash & other"]
    dev, em = markets[0], markets[1]
    assert dev["pct"] == 70.0 and dev["regions"] == [{"name": "North America", "pct": 50.0},
                                                     {"name": "Europe", "pct": 20.0}]
    assert em["pct"] == 15.0 and em["regions"] == [{"name": "Asia-Pacific", "pct": 15.0}]


def test_portfolio_exposure_by_country_region_market():
    spyy = ssga_breakdown(spyy_rows(), "SPYY")
    snap = {"stocks": [
        {"ticker": "IFX.DE", "name": "Infineon", "value_eur": 100.0, "sector": "Technology",
         "currency": "EUR", "country": "Germany"},
        {"ticker": "BTC-USD", "name": "Bitcoin", "value_eur": 100.0, "currency": "USD"},
        {"ticker": "XYZ", "name": "No Country Co", "value_eur": 100.0, "currency": "USD", "country": ""}],
        "etfs": [{"ticker": "SPYY.DE", "name": "ACWI", "value_eur": 700.0, "holdings": [], "breakdown": spyy}]}
    x = compute_exposure(snap)
    cty = {r["name"]: r["pct"] for r in x["countries"]}
    assert cty["United States"] == pytest.approx(70 * 0.6466, abs=0.01)
    assert cty["Germany"] == pytest.approx(10 + 70 * 0.0183, abs=0.01)
    assert cty["No country"] == 10.0 and cty["Unknown"] == 10.0
    assert sum(cty.values()) == pytest.approx(100, abs=0.1)
    reg = {r["name"]: r["pct"] for r in x["regions"]}
    assert sum(reg.values()) == pytest.approx(100, abs=0.1) and reg["No country"] == 10.0
    mk = {m["name"]: m for m in x["markets"]}
    assert mk["Developed"]["pct"] + mk["Emerging"]["pct"] == pytest.approx(70 + 10, abs=0.2)
    assert {r["name"] for r in mk["Emerging"]["regions"]} >= {"Asia-Pacific", "Latin America"}
    assert x["etfs_without_breakdown"] == []
    assert all(r["pct"] > 0 for key in ("countries", "regions", "currencies") for r in x[key])


def test_lines_that_round_to_zero_are_not_listed():
    snap = {"stocks": [{"ticker": "A", "name": "A", "value_eur": 999.0, "country": "Germany",
                        "currency": "EUR", "sector": "Industrials"}],
            "etfs": [{"ticker": "E", "name": "E", "value_eur": 1.0, "holdings": [],
                      "breakdown": {"sectors": {"Energy": 99.0, "Utilities": 1.0},
                                    "currencies": {"EUR": 99.0, "COP": 1.0},
                                    "countries": {"Germany": 99.0, "Colombia": 1.0}}}]}
    x = compute_exposure(snap)                  # Colombia: 0.1 % x 1 % = 0.001 % -> rounds to 0.00
    for key in ("sectors", "currencies", "countries", "regions"):
        assert all(r["pct"] > 0 for r in x[key]), key
    assert "Colombia" not in {r["name"] for r in x["countries"]}


def test_spyy_falls_back_to_its_last_download_with_the_split(monkeypatch, cache):
    rows = spyy_rows()
    monkeypatch.setattr(etf_ssga, "_download_rows", lambda t: rows)
    _, fresh = etf_holdings.get_etf_holdings_with_meta("SPYY.DE")          # success -> cached

    def blocked(t):
        raise OSError("HTTP 403")
    monkeypatch.setattr(etf_ssga, "_download_rows", blocked)
    monkeypatch.setattr(etf_holdings, "get_yfinance_holdings", lambda t, n=25: [{"ticker": "X"}])
    holdings, meta = etf_holdings.get_etf_holdings_with_meta("SPYY.DE")
    assert meta["source"] == "ssga-cache" and len(holdings) == 25
    assert meta["breakdown"] == fresh["breakdown"] and meta["breakdown"]["countries"]["Japan"] == 5.07

    _, meta = etf_holdings.get_etf_holdings_with_meta("SPYY.DE", use_cache=False)
    assert meta["source"] == "yfinance"                                     # forced real download


def test_spyy_without_cache_still_falls_back_to_yfinance(monkeypatch, cache):
    def blocked(t):
        raise OSError("HTTP 403")
    monkeypatch.setattr(etf_ssga, "_download_rows", blocked)
    monkeypatch.setattr(etf_holdings, "get_yfinance_holdings", lambda t, n=25: [{"ticker": "X"}])
    holdings, meta = etf_holdings.get_etf_holdings_with_meta("SPYY.DE")
    assert meta["source"] == "yfinance" and holdings == [{"ticker": "X"}]


# ── QDVE: no country data from iShares -> fixed rule ────────────────────────
QDVE = (FIXTURES / "ishares_qdve.xls").read_text(encoding="utf-8")


def qdve_breakdown():
    from pmlib.etf_spreadsheet import holdings_csv
    sheets = spreadsheetml_sheets(QDVE)
    b = etf_ishares.ishares_breakdown(holdings_csv(sheets), "QDVE")
    return b, allocation_countries(sheets, "QDVE")


def test_qdve_file_has_sectors_and_currencies_but_no_countries():
    b, countries = qdve_breakdown()
    assert countries == {}                                       # allocation tab: sub-industries only
    assert b["sectors"] == {"Technology": 99.72, CASH: 0.28} and b["currencies"]["USD"] == 99.72


def test_fixed_rule_only_for_listed_etfs():
    from pmlib.etf_geo import fixed_countries
    b, _ = qdve_breakdown()
    assert fixed_countries("QDVE.DE", b) == {"United States": 99.72, CASH: 0.28}
    assert fixed_countries("EUNK.DE", b) == {}


def test_exposure_uses_the_fixed_rule_for_qdve_and_says_so():
    b, _ = qdve_breakdown()
    snap = {"stocks": [], "etfs": [{"ticker": "QDVE.DE", "name": "S&P 500 IT", "value_eur": 100.0,
                                    "holdings": [], "breakdown": b}]}
    x = compute_exposure(snap)
    cty = {r["name"]: r["pct"] for r in x["countries"]}
    assert cty == {"United States": 99.72, "ETF cash & other": 0.28}
    assert x["countries_by_fixed_rule"] == ["QDVE.DE"] and x["etfs_without_breakdown"] == []
    assert x["markets"][0]["name"] == "Developed" and x["markets"][0]["pct"] == 99.72


def test_provider_countries_win_over_the_fixed_rule():
    b, _ = qdve_breakdown()
    b = dict(b, countries={"Ireland": 50.0, "United States": 50.0})
    snap = {"stocks": [], "etfs": [{"ticker": "QDVE.DE", "name": "x", "value_eur": 1.0, "holdings": [],
                                    "breakdown": b}]}
    x = compute_exposure(snap)
    assert {r["name"] for r in x["countries"]} == {"Ireland", "United States"}
    assert x["countries_by_fixed_rule"] == []
