"""v19: movement alerts compare with the previous close, whenever the runs start."""
import json

import pytest

import price_digest


@pytest.fixture
def check(monkeypatch):
    cfg = {"alerts": {"movement_threshold_pct": 3.0, "email_enabled": True}, "morning_prices": {"A": 1.0}}
    log, mails = [], []
    monkeypatch.setattr(price_digest, "append_alert", lambda *a: log.append(a[2]))
    monkeypatch.setattr(price_digest, "send_email", lambda s, h, c: mails.append(h))
    monkeypatch.setattr(price_digest, "save_config", lambda c: json.dumps(c))

    def run(close, price, **kw):
        row = dict({"ticker": "A", "price_eur": price, "prev_close": close, "change_pct": (price / close - 1) * 100}, **kw)
        return price_digest.check_movements({"stocks": [row], "etfs": []}, cfg)
    run.cfg, run.log, run.mails = cfg, log, mails
    return run


def test_a_drop_at_the_open_alerts_whatever_the_digest_saw(check):
    assert check(100.0, 95.0) == 1                                 # first run of the day, stock opened at -5 %
    assert "A DOWN [CROSSED 3%] | vs previous close: -5.0%" in check.log[0]
    assert "vs last check: -5.0%" in check.log[0]                  # no earlier check: from the close
    assert "previous close EUR 100.00" in check.log[0] and "Prev. Close" in check.mails[0]
    assert "morning_prices" not in check.cfg


def test_no_repeat_until_it_moves_another_percent(check):
    assert check(100.0, 95.0) == 1
    assert check(100.0, 95.5) == 0 and check(100.0, 94.8) == 0
    assert check(100.0, 93.0) == 1                                 # 1.9 % further down


def test_up_and_below_the_limit(check):
    assert check(100.0, 102.9) == 0
    assert check(100.0, 103.1) == 1 and " UP " in check.log[0]


def test_every_trading_day_starts_fresh(check):
    assert check(100.0, 104.0) == 1                                # Monday +4 %, closes at 99
    assert check(99.0, 102.2) == 1                                 # Tuesday +3.2 %, although below Monday's last check


def test_a_quiet_night_does_not_alert_again(check):
    assert check(100.0, 105.0) == 1
    assert check(100.0, 105.0) == 0                                # next morning before the open: same quote
    assert check(105.0, 105.5) == 0                                # new day, small move


def test_currency_counts_and_the_trading_currency_is_the_fallback(check):
    assert check(100.0, 95.0, change_pct=-2.0, chg_day_pct=-3.4) == 1
    assert "-3.4%" in check.log[0]
    assert check(101.0, 95.0, change_pct=-4.0, chg_day_pct=-2.0) == 0
    assert check(102.0, 95.0, change_pct=-4.0, chg_day_pct=None) == 1
    assert check(103.0, 95.0, change_pct=None) == 0


def test_the_digest_does_not_touch_the_last_check(monkeypatch, tmp_path):
    cfg = {"alerts": {}, "portfolio": {"stocks": [], "etfs": []}, "last_prices": {"A": 100.0}}
    monkeypatch.setenv("DIGEST_MODE", "full")
    monkeypatch.setattr(price_digest, "SNAPSHOT_F", tmp_path / "s.json")
    monkeypatch.setattr(price_digest, "load_config", lambda: cfg)
    monkeypatch.setattr(price_digest, "build_snapshot", lambda c: {
        "stocks": [{"ticker": "A", "price_eur": 95.0, "change_pct": -5.0}], "etfs": [], "total_eur": 0})
    for name in ("save_config", "update_health", "send_email", "append_alert", "check_earnings_alerts"):
        monkeypatch.setattr(price_digest, name, lambda *a, **k: None)
    price_digest.main()
    assert cfg["last_prices"] == {"A": 100.0} and "morning_prices" not in cfg
