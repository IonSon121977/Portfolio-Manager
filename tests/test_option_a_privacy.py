"""Option A: share counts only in the HOLDINGS secret; public files and logs show % only."""
import json

import pytest

import price_digest
from pmlib import core
from pmlib.holdings import apply_holdings, strip_for_saving, holdings_issues, SOURCE_KEY
from pmlib.exposure import compute_exposure, norm_name
from pmlib.public_data import portfolio_view, public_fundamentals, restore_values, portfolio_change

PRIVATE = {"shares", "value_eur", "total_eur", "week_start_eur"}


def private_keys(obj, path=""):
    """Every private key anywhere in a JSON structure (insider 'shares' rows are not ours)."""
    found = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in PRIVATE and "insider" not in path:
                found.append(path + "." + k)
            found += private_keys(v, path + "." + k)
    elif isinstance(obj, list):
        for x in obj:
            found += private_keys(x, path + "[]")
    return found


def cfg():
    return {"portfolio": {
        "stocks": [{"ticker": "MSFT", "name": "Microsoft", "shares": 5, "isin": "US5949181045"},
                   {"ticker": "GOOG", "name": "Alphabet", "shares": 2},
                   {"ticker": "NVDA", "name": "Nvidia", "shares": 0}],
        "etfs":   [{"ticker": "SPYY.DE", "name": "ACWI", "shares": 10}]},
        "alerts": {}}


# ── HOLDINGS secret ─────────────────────────────────────────────────────────
def test_secret_sets_shares_and_missing_tickers_become_watchlist(caplog):
    c = cfg()
    assert apply_holdings(c, '{"MSFT": 7, "SPYY.DE": 2.5, "TSLA": 1}') == "secret"
    shares = {h["ticker"]: h["shares"] for h in c["portfolio"]["stocks"] + c["portfolio"]["etfs"]}
    assert shares == {"MSFT": 7, "GOOG": 0, "NVDA": 0, "SPYY.DE": 2.5}
    assert "1 ticker(s)" in caplog.text and "TSLA" not in caplog.text       # reported, not named (public log)


@pytest.mark.parametrize("raw", ['not json', '[1,2]', '{"MSFT": -1}', '{"MSFT": "x"}'])
def test_invalid_secret_keeps_file_shares(raw):
    c = cfg()
    assert apply_holdings(c, raw) == "invalid-secret"
    assert c["portfolio"]["stocks"][0]["shares"] == 5


def test_no_secret_uses_file_and_warns_only_on_github():
    c = cfg()
    assert apply_holdings(c, None) == "config"
    assert holdings_issues(c, on_github=False) == []
    assert holdings_issues(c, on_github=True)[0]["key"] == "holdings-secret"
    apply_holdings(c, '{"MSFT": 1}')
    assert holdings_issues(c, on_github=True) == []


def test_saving_drops_secret_shares_on_github_only():
    c = cfg(); apply_holdings(c, '{"MSFT": 1}')
    local = json.loads(json.dumps(c)); strip_for_saving(local, on_github=False)
    assert local["portfolio"]["stocks"][0]["shares"] == 1 and SOURCE_KEY not in local
    gh = json.loads(json.dumps(c)); strip_for_saving(gh, on_github=True)
    assert all("shares" not in h for h in gh["portfolio"]["stocks"] + gh["portfolio"]["etfs"])
    no_secret = cfg(); apply_holdings(no_secret, None); strip_for_saving(no_secret, on_github=True)
    assert no_secret["portfolio"]["stocks"][0]["shares"] == 5          # migration: nothing lost


def test_config_round_trip_through_core(tmp_path, monkeypatch):
    f = tmp_path / "portfolio_config.json"
    f.write_text(json.dumps(cfg()))
    monkeypatch.setattr(core, "CONFIG_F", f)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("HOLDINGS", '{"MSFT": 9}')
    c = core.load_config()
    own = lambda c: {h["ticker"]: h.get("shares") for h in c["portfolio"]["stocks"]}["MSFT"]      # noqa: E731
    assert own(c) == 9
    core.save_config(c)
    saved = json.loads(f.read_text())
    assert private_keys(saved) == [] and SOURCE_KEY not in saved
    assert own(core.load_config()) == 9    # secret still applies


# ── exposure ────────────────────────────────────────────────────────────────
def test_name_normalising_matches_the_same_company():
    assert norm_name("Alphabet Inc. Class A") == norm_name("ALPHABET INC CLASS C") == "ALPHABET"
    assert norm_name("Microsoft Corporation") == norm_name("MICROSOFT") == "MICROSOFT"
    assert norm_name("Amazon.com, Inc.") == norm_name("AMAZON COM INC")
    assert norm_name("Nokia Corporation Sponsore") == "NOKIA"
    assert norm_name("Taiwan Semiconductor Manufacturing Co., Ltd.") == "TAIWAN SEMICONDUCTOR MANUFACTURING"
    assert norm_name("Taiwan Semiconductor Manufacturing Co. L") == "TAIWAN SEMICONDUCTOR MANUFACTURING"


def snap():
    return {"stocks": [
        {"ticker": "MSFT", "name": "Microsoft Corporation", "value_eur": 200.0, "shares": 5,
         "sector": "Technology", "currency": "USD", "change_pct": 1.0, "chg_1w_pct": 10.0, "chg_1m_pct": None,
         "price_eur": 40.0},
        {"ticker": "GOOG", "name": "Alphabet Inc.", "value_eur": 100.0, "shares": 2,
         "sector": "Communication Services", "currency": "USD", "change_pct": -2.0, "chg_1w_pct": 0.0,
         "price_eur": 50.0},
        {"ticker": "NVDA", "name": "NVIDIA", "value_eur": 0.0, "shares": 0, "currency": "USD", "price_eur": 1.0}],
        "etfs": [{"ticker": "SPYY.DE", "name": "ACWI", "value_eur": 700.0, "shares": 10, "price_eur": 70.0,
                  "change_pct": 0.0, "chg_1w_pct": 0.0,
                  "holdings": [{"ticker": "US5949181045", "name": "Microsoft Corp", "weight_pct": 10.0},
                               {"ticker": "GOOGL", "name": "Alphabet Inc. Class A", "weight_pct": 2.0},
                               {"ticker": "GOOG", "name": "ALPHABET INC CLASS C", "weight_pct": 3.0},
                               {"ticker": "NVDA", "name": "NVIDIA Corporation", "weight_pct": 5.0}]}],
        "total_eur": 1000.0, "timestamp": "2026-12-04T10:00:00"}


def test_exposure_combines_direct_and_etf_parts():
    x = compute_exposure(snap(), {"MSFT": "US5949181045"}, {"MSFT": "Microsoft", "GOOG": "Alphabet"})
    by = {c["name"]: c for c in x["companies"]}
    assert by["Microsoft"]["direct_pct"] == 20.0 and by["Microsoft"]["via_etf_pct"] == 7.0   # 70% x 10%
    assert by["Alphabet"]["total_pct"] == 13.5                       # 10% direct + 70% x (2%+3%)
    assert by["NVIDIA Corporation"]["direct_pct"] == 0.0             # watchlist: only via the ETF
    assert by["NVIDIA Corporation"]["via_etf_pct"] == 3.5
    assert x["etf_rest_pct"] == 56.0                                 # 70% x (100% - 20% listed)
    total = sum(c["total_pct"] for c in x["companies"]) + x["other_companies_pct"] + x["etf_rest_pct"]
    assert total == pytest.approx(100.0, abs=0.05)
    assert {s["name"]: s["pct"] for s in x["sectors"]} == {
        "SPYY.DE (no breakdown)": 70.0, "Technology": 20.0, "Communication Services": 10.0}
    assert {s["name"]: s["pct"] for s in x["currencies"]} == {"SPYY.DE (no breakdown)": 70.0, "USD": 30.0}
    assert x["etfs_without_breakdown"] == ["SPYY.DE"]


def test_exposure_without_holdings_is_empty_not_an_error():
    assert compute_exposure({"stocks": [], "etfs": []})["companies"] == []


# ── public files ────────────────────────────────────────────────────────────
def test_public_snapshot_has_weights_and_percentages_only():
    full = snap()
    pub = portfolio_view(full, cfg())
    assert private_keys(pub) == []
    w = {r["ticker"]: r["weight_pct"] for r in pub["stocks"] + pub["etfs"]}
    assert w == {"MSFT": 20.0, "GOOG": 10.0, "NVDA": None, "SPYY.DE": 70.0}
    assert pub["portfolio"]["day_pct"] == pytest.approx(0.0, abs=0.01)   # +1% x 20%, -2% x 10%
    assert pub["portfolio"]["w1_pct"] == pytest.approx(1.85, abs=0.01)
    assert pub["portfolio"]["m1_pct"] is None
    assert pub["exposure"]["companies"]
    assert full["total_eur"] == 1000.0 and full["stocks"][0]["shares"] == 5    # in-memory copy untouched


def test_public_fundamentals_strips_position_values_but_keeps_insider_rows():
    out = {"total_eur": 5.0, "holdings": [{"ticker": "MSFT", "shares": 5, "value_eur": 5.0, "pe_ratio": 20,
                                           "insider_transactions": [{"shares": 1000}]}]}
    pub = public_fundamentals(out)
    assert private_keys(pub) == [] and pub["holdings"][0]["pe_ratio"] == 20
    assert pub["holdings"][0]["insider_transactions"] == [{"shares": 1000}]


def test_saturday_restores_eur_values_from_the_secret():
    pub = portfolio_view(snap(), cfg())
    restored = restore_values(pub, cfg())
    assert restored["total_eur"] == 5 * 40 + 2 * 50 + 10 * 70
    assert restored["week_start_eur"] == pytest.approx(1000 / 1.01852, abs=0.5)
    assert portfolio_change(restored, "chg_1w_pct") == pytest.approx(1.85, abs=0.01)


def test_price_digest_writes_no_private_data_and_logs_no_amounts(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("DIGEST_MODE", "movement")
    monkeypatch.setattr(price_digest, "SNAPSHOT_F", tmp_path / "snapshot.json")
    monkeypatch.setattr(price_digest, "load_config", cfg)
    monkeypatch.setattr(price_digest, "get_stock_data",
                        lambda h, _="": {"ticker": h["ticker"], "name": h["name"], "price_eur": 123.45,
                                         "change_pct": 1.0})
    monkeypatch.setattr(price_digest, "get_etf_holdings_with_meta",
                        lambda t: ([], {"source": "ishares", "as_of": "2026-12-03", "full_list": True}))
    monkeypatch.setattr(price_digest, "get_period_changes", lambda d: {"chg_1w_pct": 2.0, "chg_1m_pct": 3.0})
    monkeypatch.setattr(price_digest, "check_movements", lambda s, c: 0)
    monkeypatch.setattr(price_digest, "check_52w_alerts", lambda s, c: None)
    monkeypatch.setattr(price_digest, "update_health", lambda *a, **k: None)
    monkeypatch.setattr(price_digest, "check_earnings_alerts", lambda c: 0)   # reads docs/data

    class Monday:                                       # used to write week_open.json on Mondays
        @staticmethod
        def utcnow():
            import datetime as dt
            return dt.datetime(2026, 12, 7, 8, 0)
    monkeypatch.setattr(price_digest, "datetime", Monday)
    with caplog.at_level("INFO"):
        price_digest.main()
    assert private_keys(json.loads((tmp_path / "snapshot.json").read_text())) == []
    assert not (tmp_path / "week_open.json").exists()                  # no longer written at all
    # 5 x 123.45 = 617.25 etc. must not appear in the (public) Actions log
    for amount in ("617.25", "246.9", "1234.5", "value EUR", "Total portfolio"):
        assert amount not in caplog.text
    assert "Portfolio change" not in caplog.text


def test_fundamentals_file_has_no_private_data(tmp_path, monkeypatch):
    import fundamentals
    monkeypatch.setattr(fundamentals, "FUNDAMENTALS_F", tmp_path / "fundamentals.json")
    monkeypatch.setattr(fundamentals, "load_config", cfg)
    monkeypatch.setattr(fundamentals, "get_long_changes", lambda d: {})      # no network in tests
    monkeypatch.setattr(fundamentals, "update_health", lambda *a, **k: None)  # writes docs/data
    monkeypatch.setattr(fundamentals, "fetch_fundamentals",
                        lambda h, kind="stock": {"ticker": h["ticker"], "shares": h.get("shares", 0),
                                                 "price_eur": 10.0, "value_eur": 10.0 * h.get("shares", 0),
                                                 "pe_ratio": 20.0})
    fundamentals.main()
    saved = json.loads((tmp_path / "fundamentals.json").read_text())
    assert private_keys(saved) == [] and saved["holdings"][0]["pe_ratio"] == 20.0
