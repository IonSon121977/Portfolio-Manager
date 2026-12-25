"""v20: nothing public shows what is owned; that part is encrypted. New look and charts of the dashboard."""
import json
import re

import pytest

import price_digest
from conftest import ROOT
from pmlib import core, private_file
from pmlib.html_emails import digest_html
from pmlib.html_saturday import saturday_summary_html
from pmlib.private_file import encrypt, publish
from pmlib.public_data import portfolio_view, split_private
from test_review_dec25 import HTML, js

PW = "ein langes Paßwort 2026"
SECRET = {"timestamp": "2026-12-25T17:56:12", "weights": {"BBB": 61.3},
          "portfolio": {"day_pct": 0.94, "w1_pct": 2.28, "m1_pct": 11.81,
                        "benchmark": {"ticker": "SPYY.DE", "day_pct": 0.82, "w1_pct": 2.33, "m1_pct": 7.44, "weight_pct": None}},
          "exposure": {"companies": [{"name": "Beta AG", "direct_pct": 61.3, "via_etf_pct": 0, "total_pct": 61.3}],
                       "sectors": [{"name": "Tech", "pct": 60.0}, {"name": "Energy", "pct": 30.0}],
                       "markets": [{"name": "Developed", "pct": 80.0, "regions": [{"name": "Europe", "pct": 40.0}]}]}}


# -- the encrypted file -------------------------------------------------------------------
def test_file_shows_nothing_and_every_run_looks_different():
    a, b = encrypt(SECRET, PW, 1000), encrypt(SECRET, PW, 1000)
    assert "BBB" not in json.dumps(a) and a["data"] != b["data"] and a["salt"] != b["salt"] and a["iv"] != b["iv"]
    assert len(a["data"]) == len(encrypt({"weights": {}}, PW, 1000)["data"])          # the size tells nothing
    assert private_file.ITERATIONS >= 600_000 and encrypt({}, PW)["iterations"] == private_file.ITERATIONS


@pytest.mark.parametrize("password,reason", [("", "not set"), ("  \n", "not set"), ("short-one", "shorter than 14")])
def test_without_a_long_password_nothing_is_written(tmp_path, password, reason):
    f = tmp_path / "p.json"
    (issue,) = publish(SECRET, password, f)
    assert reason in issue["message"] and not f.exists() and "BBB" not in issue["message"]


def test_password_comes_from_the_secret(tmp_path, monkeypatch):
    monkeypatch.setenv("DASHBOARD_PASSWORD", PW + "\n")
    monkeypatch.setattr(private_file, "ITERATIONS", 1000)
    assert publish(SECRET, path=tmp_path / "p.json") == [] and (tmp_path / "p.json").exists()
    for f in ("price_digest", "movement_check"):
        assert "DASHBOARD_PASSWORD: ${{ secrets.DASHBOARD_PASSWORD }}" in (ROOT / ".github/workflows" / f"{f}.yml").read_text(encoding="utf-8")
    assert "cryptography" in (ROOT / "requirements.txt").read_text()


def test_a_failed_encryption_does_not_stop_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr(private_file, "encrypt", lambda *a: 1 / 0)
    assert "ZeroDivisionError" in publish(SECRET, PW, tmp_path / "p.json")[0]["message"]


# -- nothing public depends on what is owned -------------------------------------------------
def run_digest(tmp_path, monkeypatch, caplog, holdings):
    """price_digest in movement mode on GitHub -> every public trace: snapshot, config, health, log."""
    d = tmp_path / str(abs(hash(holdings)))
    d.mkdir()
    (d / "cfg.json").write_text(json.dumps({"portfolio": {
        "stocks": [{"ticker": t, "name": t} for t in ("MMM", "AAA", "ZZZ")], "etfs": [{"ticker": "SPYY.DE", "name": "W"}]},
        "alerts": {"email_enabled": False}, "last_prices": {"ZZZ": 10.0, "AAA": 10.0}}))
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("DIGEST_MODE", "movement")
    monkeypatch.setenv("HOLDINGS", holdings)
    monkeypatch.setenv("DASHBOARD_PASSWORD", PW)
    monkeypatch.setattr(private_file, "PRIVATE_F", d / "private.json")
    monkeypatch.setattr(core, "CONFIG_F", d / "cfg.json")
    monkeypatch.setattr(price_digest, "SNAPSHOT_F", d / "snapshot.json")
    monkeypatch.setattr(price_digest, "ALERTED_52W_F", d / "52.json")
    issues = []
    monkeypatch.setattr(price_digest, "update_health", lambda s, i, c: issues.extend(i))
    monkeypatch.setattr(price_digest, "append_alert", lambda *a: issues.append(a))
    monkeypatch.setattr(price_digest, "check_earnings_alerts", lambda c: 0)
    monkeypatch.setattr(price_digest, "get_period_changes", lambda x: {"chg_1w_pct": 1.0, "chg_day_pct": 4.0})
    monkeypatch.setattr(price_digest, "get_stock_data", lambda h: {
        "ticker": h["ticker"], "name": h["name"], "price_eur": 10.4, "change_pct": 4.0, "prev_close": 10.0})
    monkeypatch.setattr(price_digest, "get_etf_holdings_with_meta", lambda t: ([{"name": "AAA", "weight_pct": 5.0}], {"source": "ssga"}))
    caplog.clear()
    with caplog.at_level("DEBUG"):
        price_digest.main()
    snapshot = json.loads((d / "snapshot.json").read_text())
    snapshot.pop("timestamp")
    log = "\n".join(r.getMessage().replace(str(d), "") for r in caplog.records)
    return snapshot, json.loads((d / "cfg.json").read_text()), issues, log, (d / "private.json").exists()


def test_public_files_and_log_are_the_same_whatever_is_owned(tmp_path, monkeypatch, caplog):
    a = run_digest(tmp_path, monkeypatch, caplog, '{"MMM": 7, "SPYY.DE": 100, "GONE": 1}')
    b = run_digest(tmp_path, monkeypatch, caplog, '{"ZZZ": 3, "AAA": 12, "ELSE": 5}')
    assert a == b
    assert a[4] and "AAA" in a[3] and "GONE" not in a[3]
    text = json.dumps(a[0])
    assert not any(k in text for k in ('"weight_pct": 1', "exposure", '"portfolio"', "shares", "value_eur", "direct_pct"))
    assert [h["ticker"] for h in a[1]["portfolio"]["stocks"]] == ["AAA", "MMM", "ZZZ"]          # order gives nothing away
    assert [r["ticker"] for r in a[0]["stocks"]] == ["AAA", "MMM", "ZZZ"]
    assert list(a[1]["last_prices"]) == sorted(a[1]["last_prices"])


def test_split_moves_everything_private():
    snap = {"timestamp": "t", "stocks": [{"ticker": "A", "value_eur": 60.0, "shares": 1}, {"ticker": "B", "value_eur": 0}],
            "etfs": [{"ticker": "E", "value_eur": 40.0, "holdings": [{"name": "x", "weight_pct": 3.0}]}]}
    view = portfolio_view(snap, {"portfolio": {"stocks": [], "etfs": []}})
    pub, priv = split_private(view)
    assert priv["weights"] == {"A": 60.0, "E": 40.0} and priv["exposure"]["companies"] and priv["portfolio"]
    assert all("weight_pct" not in r for r in pub["stocks"] + pub["etfs"])
    assert pub["etfs"][0]["holdings"] == [{"name": "x", "weight_pct": 3.0}]                    # the fund's own list is public
    assert "portfolio" not in pub and "exposure" not in pub and "weight_pct" in view["stocks"][0]


def test_docs_do_not_name_the_owned_positions():
    for f in ("README.md", "PROJECT_HANDOFF.md"):
        assert "itself is part of the portfolio" not in (ROOT / f).read_text(encoding="utf-8")


def test_emails_still_list_owned_positions_first():
    rows = [{"ticker": t, "name": t, "price_eur": 1.0, "value_eur": v} for t, v in (("AAA", 0), ("MMM", 5.0), ("ZZZ", 0))]
    for html in (digest_html({"stocks": rows, "etfs": []}, "x"), saturday_summary_html({"stocks": rows, "etfs": []}, {}, [])):
        assert html.index("MMM") < html.index("AAA") < html.index("ZZZ")


# -- the page ------------------------------------------------------------------------------------
SNAP = """snap = {timestamp:'2026-12-25T17:56:12', stocks:[
    {ticker:'CCC', name:'C', price_eur:75, change_pct:1, chg_day_pct:-2.5, chg_1m_pct:-10, '52w_low':50, '52w_high':100},
    {ticker:'BBB', name:'B', price_eur:1, change_pct:3, chg_1m_pct:80}, {ticker:'OLD', name:'O', price_eur:1, change_pct:9, stale:true}],
  etfs:[{ticker:'AA.DE', name:'E', price_eur:1, change_pct:0.5}]};
  const form = {q:{value:'', select(){}}, box:{textContent:''}, querySelector(){return this.q}, get parentElement(){const b=this.box; return {querySelector: () => b}}};
"""


def page(code, password=PW):
    file = json.dumps(encrypt(SECRET, password, 1000))
    return js(SNAP + f"privFile = {file}; (async () => {{ {code} }})().catch(e => {{ console.log('ERR', e); process.exit(1); }});")


def test_locked_page_shows_no_weight_and_the_right_password_opens_it():
    out = page(f"""
      renderLock(); renderDashboard(); renderExposure();
      console.log('L', els['priv-dash'].style.display, els['lock-dash'].style.display === '', els['tb-stk'].innerHTML.includes('61.3'), els['pf-cards']?.innerHTML || 'nothing');
      form.q.value = 'wrong password 123'; await unlock(form);
      console.log('W', form.box.textContent, priv);
      form.q.value = {json.dumps(PW)}; await unlock(form);
      console.log('U', els['lock-dash'].style.display, els['th-w1'].style.display === '', els['tb-stk'].innerHTML.includes('>61.3%<'), form.q.value === '');
      console.log(els['pf-cards'].innerHTML, els['tb-exp'].innerHTML, els['tb-exp-sec'].innerHTML, els['tb-exp-mkt'].innerHTML);
      lockAgain(); console.log('A', priv, els['tb-stk'].innerHTML.includes('61.3'), els['priv-exp'].style.display);""")
    lines = out.split("\n")
    assert lines[0] == "L none true false nothing"
    assert lines[1] == "W Wrong password null"
    assert lines[2] == "U none true true true"
    assert "+0.94%" in out and "+0.12" in out and "Beta AG" in out
    assert 'width:100.0%' in out and 'width:50.0%' in out                             # sector / region bars
    assert "A null false none" in out


@pytest.mark.parametrize("typed", [PW, "  " + PW + " ", "ein langes Paßwort 2026".replace("ß", "\u00df")])
def test_python_and_browser_agree_on_the_password(typed):
    assert "61.3" in page(f"console.log(JSON.stringify(await decryptPrivate(privFile, {json.dumps(typed)})))", PW + "\n")


def test_page_says_when_the_private_part_is_not_set_up():
    out = js("""const txt = {textContent:''}, form = {style:{}};
      document.querySelectorAll = () => [{querySelector: q => q === 'form' ? form : txt}];
      privFile = null; renderLock(); console.log(form.style.display, txt.textContent);""")
    assert out.startswith("none") and "DASHBOARD_PASSWORD" in out


def test_rows_are_alphabetical_and_have_the_new_charts():
    out = page("renderDashboard(); console.log(els['tb-stk'].innerHTML, '#', els['today-chart'].innerHTML, '#', els['today-range'].textContent, els['b-all'].textContent);")
    table, chart, rng = out.split("#")
    assert table.index(">BBB<") < table.index(">CCC<") < table.index(">OLD")
    assert 'class="rg"' in table and 'left:50%"></em>' in table and "now at 50% of the range" in table
    assert "width:32px;left:50%;background:var(--up)" in table and "width:6px;right:50%;background:var(--dn)" in table
    assert chart.index("BBB") < chart.index(">AA<") < chart.index("CCC") and "OLD" not in chart        # biggest gain to biggest loss
    assert "from +3.00% to -2.50%" in rng and rng.strip().endswith("3")


def test_times_are_vienna_time_in_winter_and_summer():
    out = js("console.log([vienna('2026-12-25T17:56:12.8'), vienna('2026-07-01 22:30 UTC'), vienna('x'), vienna(null)].join('|'))", tz="America/New_York")
    assert out.strip() == "2026-12-25 18:56|2026-07-02 00:30|x|—"


def test_look_no_small_text_no_other_servers_no_password_in_the_page():
    assert not [m for m in re.findall(r"font-size:([\d.]+)px", HTML) if float(m) < 12]
    assert "googleapis" not in HTML and "login-overlay" not in HTML and "_PW" not in HTML
    assert "overflow-x:auto" in re.search(r"\.tbox\{overflow[^}]*\}", HTML).group(0)
