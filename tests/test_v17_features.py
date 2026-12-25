"""v17 (Dec 2026): day change in EUR, comparison with the world index, ETF overlap, score fixes."""
import json
from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

import fundamentals
import price_digest
from pmlib import etf_holdings, performance
from pmlib.etf_overlap import company_weights, overlap_pairs, overlap_pct
from pmlib.performance import day_change
from pmlib.public_data import portfolio_view
from pmlib.scores import calc_score, group_of
from test_review_dec25 import js

MON, FRI, THU = date(2026, 12, 21), date(2026, 12, 18), date(2026, 12, 17)


# -- day change in EUR ------------------------------------------------------------------
def test_day_change_includes_the_currency_since_the_previous_close():
    closes = {THU: 90.0, FRI: 100.0, MON: 102.0}
    fx = {"USD": {THU: 0.90, FRI: 1.00, MON: 0.99}}
    assert day_change(2.0, closes, "USD", fx, MON) == {"chg_day_pct": 0.98, "fx_day_pct": -1.0}   # Friday, over the weekend
    assert day_change(2.0, closes, "EUR", {}, MON) == {"chg_day_pct": 2.0, "fx_day_pct": 0.0}
    gbp = {"GBP": {FRI: 1.0, MON: 1.1}}
    assert day_change(0.0, closes, "GBX", gbp, MON)["fx_day_pct"] == 10.0


def test_day_change_without_a_rate_is_unknown_not_zero():
    none = {"chg_day_pct": None, "fx_day_pct": None}
    assert day_change(2.0, {FRI: 1.0, MON: 1.0}, "USD", {"USD": {}}, MON) == none
    assert day_change(2.0, {MON: 1.0}, "USD", {"USD": {MON: 1.0}}, MON) == none
    assert day_change(None, {}, "EUR", {}, MON) == none


def test_period_changes_deliver_the_day(monkeypatch):
    monkeypatch.setattr(performance, "_daily_closes", lambda s: {FRI: 100.0, MON: 102.0})
    monkeypatch.setattr(performance, "_fx_history", lambda c: {"USD": {FRI: 1.0, MON: 0.99}})
    out = performance.get_period_changes({"ticker": "A", "price_eur": 100.98, "price_native": 102.0,
                                          "currency": "USD", "change_pct": 2.0}, MON)
    assert out["chg_day_pct"] == 0.98


def test_score_rows_have_the_day_in_eur_too(monkeypatch):
    monkeypatch.setattr(performance, "_daily_closes", lambda s, p: {FRI: 100.0, MON: 102.0})
    monkeypatch.setattr(performance, "_fx_history", lambda c: {"USD": {FRI: 1.0, MON: 0.99}})
    out = performance.get_long_changes({"ticker": "A", "price_eur": 1.0, "currency": "USD", "change_pct": 2.0}, MON)
    assert out["chg_day_pct"] == 0.98
    assert "+0.98%" in js("""fundamentals = {holdings:[{ticker:'A', name:'A', currency:'USD', price_eur:1, change_pct:2, chg_day_pct:0.98,
        fx_day_pct:-1, score:{total:60, group:'Middle', items:{}}}]}; renderScores(); console.log(els['tb-scores'].innerHTML);""")


# -- portfolio and world index ------------------------------------------------------------
def snap(**spyy):
    s = {"ticker": "SPYY.DE", "value_eur": 100.0, "change_pct": 1.0, "chg_day_pct": 1.0, "chg_1w_pct": 2.0, "chg_1m_pct": 3.0}
    return {"stocks": [{"ticker": "A", "value_eur": 300.0, "change_pct": 5.0, "chg_day_pct": 0.0},
                       {"ticker": "W", "value_eur": 0, "change_pct": 50.0, "chg_day_pct": 50.0}],
            "etfs": [dict(s, **spyy)]}


CFG = {"portfolio": {"stocks": [], "etfs": []}}


def test_portfolio_day_uses_eur_and_falls_back_to_the_trading_currency():
    s = snap(chg_day_pct=0.0)
    assert portfolio_view(s, CFG)["portfolio"]["day_pct"] == 0.0
    s["stocks"][0]["chg_day_pct"] = None                                    # no FX: +5 % counts
    assert portfolio_view(s, CFG)["portfolio"]["day_pct"] == round((400 / (300 / 1.05 + 100) - 1) * 100, 2)


def test_benchmark_is_the_world_etf_without_amounts():
    b = portfolio_view(snap(), CFG)["portfolio"]["benchmark"]
    assert b == {"ticker": "SPYY.DE", "day_pct": 1.0, "w1_pct": 2.0, "m1_pct": 3.0, "weight_pct": 25.0}
    assert portfolio_view(snap(value_eur=0), CFG)["portfolio"]["benchmark"]["weight_pct"] is None      # watchlist is enough
    assert portfolio_view(snap(stale=True), CFG)["portfolio"]["benchmark"] is None
    assert portfolio_view(snap(error="x"), CFG)["portfolio"]["benchmark"] is None


def test_dashboard_benchmark_and_day_cell():
    out = js("""
      priv = {portfolio:{day_pct:0.94, w1_pct:2.28, m1_pct:null, benchmark:{ticker:'SPYY.DE', day_pct:0.82, w1_pct:2.33, m1_pct:7.44, weight_pct:40.2}}};
      snap = {stocks:[{ticker:'MSFT', name:'M', currency:'USD', change_pct:1.16, chg_day_pct:0.77, fx_day_pct:-0.38, price_eur:1},
                {ticker:'NOFX', name:'N', currency:'SEK', change_pct:3.21, chg_day_pct:null, price_eur:1}], etfs:[]};
      renderDashboard();
      console.log(els['pf-cards'].innerHTML, els['bench-note'].innerHTML, els['tb-stk'].innerHTML);""")
    assert ">+0.12<" in out and ">-0.05<" in out and "40.2% of the portfolio" in out
    assert "+0.77%" in out and "Price +1.16% · currency -0.38% (USD vs EUR)" in out
    assert "+3.21%" in out and "exchange rate of the previous day not available" in out


# -- ETF overlap ----------------------------------------------------------------------------
def h(**kw):
    return [{"name": k.replace("_", " "), "weight_pct": v} for k, v in kw.items()]


def test_overlap_is_the_smaller_weight_of_every_common_company():
    a = company_weights(h(Apple_Inc=10, Nvidia_Corp=5, Alphabet_Class_A=2, Alphabet_Class_C=1))
    b = company_weights(h(APPLE=4, NVIDIA=8, ALPHABET=9, Other=79))
    assert overlap_pct(a, b) == overlap_pct(b, a) == 4 + 5 + 3
    assert overlap_pct(a, company_weights(h(Else=100))) == 0


def test_spellings_of_the_same_company_match_but_different_ones_do_not():
    def same(x, y):
        return overlap_pct(company_weights([{"name": x, "weight_pct": 1}]), company_weights([{"name": y, "weight_pct": 1}])) == 1
    assert same("TEXAS INSTRUMENT INC", "Texas Instruments Incorporated")
    assert same("LOREAL SA", "L'Oreal S.A.") and same("VOLVO CLASS B", "Volvo AB Class B")
    assert same("DEUTSCHE BANK AG", "Deutsche Bank Aktiengesellschaft")
    assert same("INTERNATIONAL BUSINESS MACHINES CO", "International Business Machines Corporat")
    assert not same("SAMSUNG ELECTRONICS LTD", "Samsung Electro Mechanics")
    assert not same("DEUTSCHE BANK AG", "Deutsche Boerse AG") and not same("SAP", "SAP Something")


def test_an_unclear_match_is_not_counted():
    a = company_weights([{"name": "Samsung Holding", "weight_pct": 5}])
    b = company_weights([{"name": "Samsung Electronics", "weight_pct": 5}, {"name": "Samsung Electro Mechanics", "weight_pct": 5}])
    assert overlap_pct(a, b) == 0


def test_a_failed_download_keeps_the_last_value_with_its_date():
    old = [{"a": "Y", "b": "X", "pct": 7.0, "as_of": "2026-12-01"}, {"a": "X", "b": "GONE", "pct": 1.0, "as_of": "2026-12-01"}]
    out = overlap_pairs({"X": h(Apple=5), "Y": None, "Z": h(Apple=3)}, ["X", "Y", "Z"], old, MON)
    assert out == [{"a": "X", "b": "Y", "pct": 7.0, "as_of": "2026-12-01"}, {"a": "X", "b": "Z", "pct": 3, "as_of": "2026-12-21"}]


@pytest.mark.parametrize("ticker,getter", [("EUNK.DE", "get_ishares_data"), ("SPYY.DE", "get_ssga_data")])
def test_every_holding_goes_to_the_overlap_but_only_30_are_kept(monkeypatch, ticker, getter):
    every = [{"ticker": str(i), "name": f"C{i}", "weight_pct": 1.0} for i in range(80)]
    stored = []
    monkeypatch.setattr(etf_holdings, getter, lambda t, n: (every[:n], None))
    monkeypatch.setattr(etf_holdings, "_etf_cache_store", lambda t, r, b: stored.append(len(r)))
    top, meta = etf_holdings.get_etf_holdings_with_meta(ticker)
    assert len(top) == 30 and stored == [30] and len(meta["all_holdings"]) == 80


def test_the_snapshot_has_the_overlap_but_not_the_full_lists(monkeypatch, tmp_path):
    monkeypatch.setattr(price_digest, "SNAPSHOT_F", tmp_path / "none.json")
    monkeypatch.setattr(price_digest, "get_stock_data", lambda x: {"ticker": x["ticker"], "name": "n", "price_eur": 1.0, "change_pct": 1.0})
    monkeypatch.setattr(price_digest, "get_period_changes", lambda d: {})
    monkeypatch.setattr(price_digest, "get_etf_holdings_with_meta", lambda t: (
        [], {"source": "ssga", "as_of": "x", "full_list": True, "all_holdings": h(Secretlist=4)}))
    s = price_digest.build_snapshot({"portfolio": {"stocks": [], "etfs": [{"ticker": "X", "name": "X"}, {"ticker": "Y", "name": "Y"}]}})
    assert [(p["a"], p["b"], p["pct"]) for p in s["etf_overlap"]] == [("X", "Y", 4)]
    assert "Secretlist" not in json.dumps(s)


def test_overlap_from_the_real_provider_files():
    """EUNK and SPYY: 0.5 % from the top 30, about 13 % from the full lists."""
    import openpyxl
    from conftest import FIXTURES
    from pmlib.etf_ishares import parse_ishares_csv
    from pmlib.etf_spreadsheet import holdings_csv, spreadsheetml_sheets
    from pmlib.etf_ssga import parse_ssga_rows
    wb = openpyxl.load_workbook(FIXTURES / "ssga_spyy.xlsx", read_only=True, data_only=True)
    spyy = parse_ssga_rows(list(wb.active.iter_rows(values_only=True)), 10**6)
    eunk = parse_ishares_csv(holdings_csv(spreadsheetml_sheets((FIXTURES / "ishares_eunk.xls").read_text(encoding="utf-8-sig"))), 10**6)
    assert overlap_pairs({"S": spyy, "E": eunk}, ["S", "E"], None, MON)[0]["pct"] == 13.1
    assert overlap_pairs({"S": spyy[:30], "E": eunk[:30]}, ["S", "E"], None, MON)[0]["pct"] < 1


def test_dashboard_overlap_table():
    out = js("""snap = {etfs:[{ticker:'A',name:'Fund A'},{ticker:'B',name:'Fund B'},{ticker:'C',name:'Fund C'}],
        etf_overlap:[{a:'A',b:'B',pct:31.5,as_of:'2026-12-25'},{a:'A',b:'C',pct:0,as_of:'2026-12-20'}]};
      renderOverlap(); console.log(els['tb-ovl'].innerHTML, els['ovl-note'].textContent);
      snap.etf_overlap = undefined; renderOverlap(); console.log('display:' + els['ovl-wrap'].style.display);""")
    assert out.count("31.5%") == 2 and out.count("0.0%") == 2
    assert "A / C (2026-12-20)" in out and "display:none" in out


# -- score: contradictions, average margin, groups --------------------------------------------
def stock(**kw):
    base = {"ticker": "X", "sector": "Technology", "price_native": 100.0, "eps_ttm": 5.0, "pe_ratio": 20.0, "pe_source": "trailing",
            "pb_ratio": 3.0, "ps_ratio": 5.0, "roe": 0.2, "profit_margin": 0.25, "gross_margin": 0.5, "revenue_growth": 0.1,
            "debt_to_equity": 50.0, "current_ratio": 1.6, "free_cashflow": 4e9, "market_cap": 1e11, "chg_12m_pct": 12.0,
            "chg_6m_pct": 6.0, "price_eur": 90.0, "52w_low": 50.0, "52w_high": 100.0}
    return dict(base, **kw)


def test_contradicting_figures_give_no_score():
    # Samsung GDR, 25 Dec 2026: Yahoo's P/E belongs to another price than the quote
    s = calc_score(stock(price_native=3432.0, eps_ttm=537.0, pe_ratio=2.16))
    assert s["total"] is s["quality"] is s["value"] is s["momentum"] is None and s["group"] == ""
    assert "contradict" in s["warnings"][0]
    assert s["items"]["quality"]                                    # details stay visible


@pytest.mark.parametrize("kw", [{}, {"pe_ratio": 21.5}, {"pe_source": "forward", "pe_ratio": 60.0}, {"eps_ttm": None},
                                {"eps_ttm": 0.02, "pe_ratio": 4000.0}])
def test_consistent_or_uncheckable_figures_are_scored(kw):
    assert calc_score(stock(**kw))["total"] is not None


def find(s, pillar, start):
    return next(i for i in s["items"][pillar] if i["label"].startswith(start))


def test_average_margin_replaces_a_record_year_in_margin_and_pe():
    peak = stock(profit_margin=0.69, pe_ratio=7.0, eps_ttm=100 / 7, ps_ratio=4.8)
    plain, avg = calc_score(peak), calc_score(dict(peak, margin_history={"margin_pct": 12.0, "years": 4}))
    m, pe = find(avg, "quality", "Profit Margin"), find(avg, "value", "P/E")
    assert (m["value"], m["label"]) == (12.0, "Profit Margin (4-year average)")
    assert (pe["value"], pe["label"]) == (40.0, "P/E Ratio (4-year average margin)")            # 4.8 / 0.12
    assert avg["total"] < plain["total"]
    assert find(plain, "value", "P/E")["label"] == "P/E Ratio"


def test_average_loss_scores_zero_and_a_bad_price_to_sales_is_not_used():
    loss = calc_score(stock(margin_history={"margin_pct": -5.0, "years": 3}))
    assert find(loss, "value", "P/E")["points"] == 0 and find(loss, "quality", "Profit Margin")["points"] == 0
    bad = calc_score(stock(ps_ratio=0.001, margin_history={"margin_pct": 10.0, "years": 3}))
    assert find(bad, "value", "P/E")["value"] == 20.0 and find(bad, "value", "P/E")["label"] == "P/E Ratio"


def income(net, rev=None, gross=None, cost=None):
    rows = {"Net Income": net}
    for k, v in (("Total Revenue", rev), ("Gross Profit", gross), ("Cost Of Revenue", cost)):
        if v:
            rows[k] = v
    return SimpleNamespace(income_stmt=pd.DataFrame(rows, index=pd.to_datetime([f"{2026 - i}-08-31" for i in range(len(net))])).T)


def test_margin_history_is_profit_over_revenue_of_all_years():
    assert fundamentals.fetch_margin_history(income([50, 10, -10], rev=[100, 100, 50])) == {
        "margin_pct": 20.0, "years": 3, "from": "2024", "to": "2026"}
    # Yahoo gives no "Total Revenue" since Dec 2026: gross profit + cost of revenue
    assert fundamentals.fetch_margin_history(income([10, 10, 10], gross=[40, 40, 40], cost=[60, 60, 60]))["margin_pct"] == 10.0


def test_margin_history_needs_three_complete_years():
    assert fundamentals.fetch_margin_history(income([1, 1], rev=[10, 10])) == {}
    assert fundamentals.fetch_margin_history(income([1, 1, float("nan")], rev=[10, 10, 10])) == {}
    assert fundamentals.fetch_margin_history(income([1, 1, 1, float("nan")], rev=[10, 10, 10, 10]))["years"] == 3
    assert fundamentals.fetch_margin_history(SimpleNamespace(income_stmt=None)) == {}
    assert fundamentals.fetch_margin_history(SimpleNamespace()) == {}


def test_fundamentals_rows_carry_the_margin_history(monkeypatch):
    t = income([10, 10, 10], rev=[100, 100, 100])
    t.history_metadata, t.info = {"currency": "EUR"}, {}
    t.history = lambda **k: pd.DataFrame({"Close": [1.0, 1.0]})
    monkeypatch.setattr(fundamentals.yf, "Ticker", lambda s: t)
    assert fundamentals.fetch_fundamentals({"ticker": "X"}, "stock")["margin_history"]["years"] == 3


def test_groups():
    assert [group_of(t) for t in (None, 0, 49, 50, 64, 65, 100)] == ["", "Low", "Low", "Middle", "Middle", "High", "High"]


def test_score_table_shows_groups_not_ranks():
    out = js("""
      const row = (t, total, group) => ({ticker:t, name:t, price_eur:1, score:{total, group, quality:81, value:12, momentum:null, items:{}, warnings:[]}});
      fundamentals = {holdings:[row('ZZ',64,'Middle'), row('AA',51,'Middle'), row('NO',null,''), row('HI',77,'High'), row('LO',40,'Low')]};
      renderScores(); console.log(scFiltered.map(x => x.h.ticker).join());
      const html = els['tb-scores'].innerHTML; console.log('numbers shown: ' + /[^0-9](64|51|77|40)[^0-9]/.test(html), html.includes('>81<'), html.includes('>12<'));
      document.getElementById('sc-group').value = 'Middle'; renderScores(); console.log(scFiltered.map(x => x.h.ticker).join());
      document.getElementById('sc-group').value = ''; delete fundamentals.holdings[0].score.group; renderScores(); console.log(scFiltered.length);""")
    assert out.split("\n")[:4] == ["HI,AA,ZZ,LO,NO", "numbers shown: false true true", "AA,ZZ", "4"]


# -- public weights with one decimal, no Configure tab ------------------------------------------
def test_public_weights_and_exposure_have_one_decimal():
    s = {"stocks": [{"ticker": "A", "name": "Alpha", "sector": "Tech", "country": "Germany", "currency": "EUR", "value_eur": 1234.0},
                    {"ticker": "B", "name": "Beta", "sector": "Tiny", "country": "France", "currency": "SEK", "value_eur": 1.0}],
         "etfs": [{"ticker": "SPYY.DE", "name": "E", "value_eur": 2350.0, "change_pct": 1.0, "holdings": [{"name": "Alpha", "weight_pct": 3.33}],
                   "breakdown": {"sectors": {"Tech": 100}, "currencies": {"USD": 100}, "countries": {"Japan": 100}}}]}
    pub = portfolio_view(s, CFG)
    assert [r["weight_pct"] for r in pub["stocks"] + pub["etfs"]] == [34.4, 0.0, 65.6]
    assert pub["portfolio"]["benchmark"]["weight_pct"] == 65.6

    def numbers(o):
        if isinstance(o, dict):
            return [n for v in o.values() for n in numbers(v)]
        if isinstance(o, list):
            return [n for v in o for n in numbers(v)]
        return [o] if isinstance(o, float) else []
    nums = numbers(pub["exposure"])
    assert len(nums) > 10 and all(n == round(n, 1) for n in nums)
    assert [x["name"] for x in pub["exposure"]["sectors"]] == ["Tech"]                 # no 0.0 % line
    assert pub["exposure"]["companies"][0]["direct_pct"] == 34.4


def test_dashboard_shows_one_decimal():
    out = js("""snap = {stocks:[{ticker:'A', name:'A', price_eur:1}], etfs:[]}; priv = {weights:{A:6.1},
        exposure:{companies:[{name:'A', direct_pct:6.1, via_etf_pct:0.4, total_pct:6.5}], sectors:[{name:'Tech', pct:45}]}};
      renderDashboard(); renderExposure(); console.log(els['tb-stk'].innerHTML, els['tb-exp'].innerHTML, els['tb-exp-sec'].innerHTML);""")
    assert ">6.1%<" in out and ">6.5%<" in out and ">45.0%<" in out and "6.10%" not in out


def test_configure_tab_is_gone():
    from test_review_dec25 import HTML
    for word in ("Configure", "pg-config", "loadCfg", "exportCfg", "portfolio_cfg_v2", "cfg."):
        assert word not in HTML, word
