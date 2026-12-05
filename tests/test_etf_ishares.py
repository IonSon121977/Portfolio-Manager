"""iShares holdings: the real SEMI workbook downloaded from the product page's button."""
import pytest
import xml.etree.ElementTree as ET

from conftest import FIXTURES
from pmlib import etf_common, etf_holdings, etf_ishares
from pmlib.etf_ishares import parse_ishares_csv
from pmlib.etf_spreadsheet import _spreadsheetml_to_csv

REAL = (FIXTURES / "ishares_semi.xls").read_text(encoding="utf-8")


def test_fixture_really_is_malformed_xml():
    """The real file has a raw '&' (…Semiconductors & Semiconductor Equipment…).
    If this stops failing, the fixture no longer protects against the bug."""
    with pytest.raises(ET.ParseError):
        ET.fromstring(REAL.encode("utf-8"))


def test_real_file_parses_despite_raw_ampersand():
    csv_text = _spreadsheetml_to_csv(REAL)
    assert csv_text is not None
    assert "Emittententicker" in csv_text


def test_real_file_top_holdings():
    holdings = parse_ishares_csv(_spreadsheetml_to_csv(REAL), 25)
    assert len(holdings) == 25
    assert holdings[0] == {"ticker": "2330", "name": "TAIWAN SEMICONDUCTOR MANUFACTURING", "weight_pct": 7.99}
    assert holdings[1]["ticker"] == "NVDA" and holdings[1]["weight_pct"] == 7.68
    assert [h["ticker"] for h in holdings[:3]] == ["2330", "NVDA", "MU"]
    assert any(h["ticker"] == "000660" for h in holdings)        # leading zeros survive
    weights = [h["weight_pct"] for h in holdings]
    assert weights == sorted(weights, reverse=True)
    assert 80 < sum(weights) < 100                                # German "7,99" was not read as 799


def _workbook(rows):
    def cell(v, t="String"):
        return f'<ss:Cell><ss:Data ss:Type="{t}">{v}</ss:Data></ss:Cell>'
    body = "".join("<ss:Row>" + "".join(cell(c) for c in r) + "</ss:Row>" for r in rows)
    return ('<?xml version="1.0"?>\n<ss:Workbook xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">'
            f'<ss:Worksheet ss:Name="Positionen"><ss:Table>{body}</ss:Table></ss:Worksheet></ss:Workbook>')


def test_german_headers_decimals_and_cash_rows():
    xml = _workbook([
        ["All"], ["Per", "30.Nov.2026"],
        ["Emittententicker", "Name", "Sektor", "Anlageklasse", "Marktwert", "Gewichtung (%)"],
        ["NVDA", "NVIDIA", "IT", "Aktien", "USD 1.000", "7,68"],
        ["AT&S", "AT&S AG", "IT", "Aktien", "USD 5", "1.234,50"],      # raw & and thousands separator
        ["USD", "USD CASH", "Cash", "Barmittel", "USD 1", "0,41"],
    ])
    h = parse_ishares_csv(_spreadsheetml_to_csv(xml))
    assert [x["ticker"] for x in h] == ["NVDA", "AT&S"]               # cash dropped
    assert h[0]["weight_pct"] == 7.68 and h[1]["weight_pct"] == 1234.5


def test_plain_english_csv_still_works():
    raw = ('Fund Holdings as of,"30/Oct/2026"\n\n'
           'Ticker,Name,Sector,Asset Class,Market Value,Weight (%)\n'
           '"ASML","ASML HOLDING","IT","Equity","1","4.44"\n'
           '"EUR","EUR CASH","Cash","Cash","1","0.33"\n')
    assert parse_ishares_csv(raw) == [{"ticker": "ASML", "name": "ASML HOLDING", "weight_pct": 4.44}]


def test_not_a_workbook_returns_none():
    assert _spreadsheetml_to_csv("<html>nope</html>") is None


# ── download order + fallbacks ──────────────────────────────────────────────
@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(etf_common, "ETF_CACHE_F", tmp_path / "cache.json")
    return tmp_path / "cache.json"


def test_download_tries_the_excel_api_first(monkeypatch, cache):
    calls = []

    def fake_get(url):
        calls.append(url)
        return 200, "application/vnd.ms-excel", REAL, "fake"
    monkeypatch.setattr(etf_ishares, "_get", fake_get)

    holdings, meta = etf_holdings.get_etf_holdings_with_meta("SEMI.AS")
    assert len(calls) == 1 and "get-fund-document" in calls[0] and "portfolioId=319084" in calls[0]
    assert len(holdings) == 25 and meta["source"] == "ishares" and meta["full_list"]


def test_blocked_download_uses_cache_then_yfinance(monkeypatch, cache):
    def blocked(url):
        return 400, "text/html", "Unknown site: uk", "fake"
    monkeypatch.setattr(etf_ishares, "_get", blocked)
    monkeypatch.setattr(etf_holdings, "get_yfinance_holdings",
                        lambda t, n=25: [{"ticker": "AAPL", "name": "Apple", "weight_pct": 20.2}])

    # no cache yet -> yfinance, flagged as partial
    holdings, meta = etf_holdings.get_etf_holdings_with_meta("QDVE.DE")
    assert meta["source"] == "yfinance" and holdings[0]["ticker"] == "AAPL"

    # a cached full list wins over yfinance
    etf_common._etf_cache_store("QDVE.DE", [{"ticker": "MSFT", "name": "Microsoft", "weight_pct": 22.0}] * 3)
    holdings, meta = etf_holdings.get_etf_holdings_with_meta("QDVE.DE")
    assert meta["source"] == "ishares-cache" and holdings[0]["ticker"] == "MSFT"

    # ... unless the caller asks for a real download (scripts/refresh_etf_holdings.py)
    _, meta = etf_holdings.get_etf_holdings_with_meta("QDVE.DE", use_cache=False)
    assert meta["source"] == "yfinance"


def test_successful_download_refreshes_the_cache(monkeypatch, cache):
    monkeypatch.setattr(etf_ishares, "_get", lambda url: (200, "application/vnd.ms-excel", REAL, "fake"))
    etf_holdings.get_etf_holdings_with_meta("SEMI.AS")
    stored = etf_common._etf_cache_load()["SEMI.AS"]
    assert len(stored["holdings"]) == 25 and stored["as_of"]
