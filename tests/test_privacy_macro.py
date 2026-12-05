"""E-mail addresses never written to the public config; hardcoded ECB/FOMC dates + expiry warning."""
import json
from datetime import date

import macro_calendar
from pmlib import core, notify
from pmlib.health import macro_date_issues


# ── e-mail addresses stay out of portfolio_config.json ──────────────────────
def _cfg():
    return {"portfolio": {"stocks": [], "etfs": []}, "last_prices": {"MSFT": 1.0},
            "alerts": {"email_enabled": True, "email_from": "bot@example.com",
                       "email_password": "secret", "email_to": "me@example.com"}}


def test_save_config_on_github_blanks_all_email_fields(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "CONFIG_F", tmp_path / "portfolio_config.json")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    cfg = _cfg()
    core.save_config(cfg)
    saved = json.loads((tmp_path / "portfolio_config.json").read_text())
    assert saved["alerts"]["email_from"] == saved["alerts"]["email_to"] == saved["alerts"]["email_password"] == ""
    assert saved["last_prices"] == {"MSFT": 1.0}                    # everything else kept
    assert cfg["alerts"]["email_to"] == "me@example.com"            # the running job still has them


def test_secrets_fill_the_addresses_at_runtime(tmp_path, monkeypatch):
    f = tmp_path / "portfolio_config.json"
    f.write_text(json.dumps({"portfolio": {"stocks": [], "etfs": []},
                             "alerts": {"email_from": "", "email_password": "", "email_to": ""}}))
    monkeypatch.setattr(core, "CONFIG_F", f)
    monkeypatch.setenv("EMAIL_FROM", "bot@example.com")
    monkeypatch.setenv("EMAIL_PASSWORD", "pw")
    monkeypatch.setenv("EMAIL_TO", "me@example.com")
    a = core.load_config()["alerts"]
    assert (a["email_from"], a["email_password"], a["email_to"]) == ("bot@example.com", "pw", "me@example.com")


def test_send_email_says_which_secret_is_missing(monkeypatch, caplog):
    def no_smtp(*a, **k):
        raise AssertionError("must not connect without a recipient")
    monkeypatch.setattr(notify.smtplib, "SMTP_SSL", no_smtp)
    cfg = _cfg()
    cfg["alerts"]["email_to"] = ""
    with caplog.at_level("WARNING"):
        assert notify.send_email("subject", "<p>x</p>", cfg) is False
    assert "EMAIL_TO" in caplog.text and "EMAIL_FROM" not in caplog.text


# ── ECB / FOMC dates ────────────────────────────────────────────────────────
def test_central_bank_dates_cover_2027_and_fall_on_the_right_weekday():
    ecb_2027 = [d for d in macro_calendar.ECB_DATES if d.startswith("2027")]
    fomc_2027 = [d for d in macro_calendar.FOMC_DATES if d.startswith("2027")]
    assert len(ecb_2027) == 8 and len(fomc_2027) == 8
    for d in macro_calendar.ECB_DATES:
        assert date.fromisoformat(d).weekday() == 3, d              # ECB decides on Thursdays
    for d in macro_calendar.FOMC_DATES:
        assert date.fromisoformat(d).weekday() == 2, d              # FOMC decides on Wednesdays
    for lst in (macro_calendar.ECB_DATES, macro_calendar.FOMC_DATES):
        assert lst == sorted(lst) and len(set(lst)) == len(lst)


def test_no_warning_while_enough_dates_are_left():
    assert macro_date_issues(macro_calendar.ECB_DATES, macro_calendar.FOMC_DATES, date(2026, 12, 5)) == []


def test_warning_before_the_dates_run_out():
    issues = macro_date_issues(macro_calendar.ECB_DATES, macro_calendar.FOMC_DATES, date(2027, 11, 1))
    assert {i["key"] for i in issues} == {"macro-dates-ecb", "macro-dates-fomc"}   # 1 left each
    assert "2027-12-16" in next(i["message"] for i in issues if i["key"] == "macro-dates-ecb")
    gone = macro_date_issues(["2026-01-01"], ["2026-01-01"], date(2027, 1, 1))
    assert len(gone) == 2 and "2026-01-01" in gone[0]["message"]


def test_macro_calendar_reports_health(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(macro_calendar, "MACRO_F", tmp_path / "macro.json")
    monkeypatch.setattr(macro_calendar, "_fetch_fred_events", lambda a, b: [])
    monkeypatch.setattr(macro_calendar, "load_config", lambda: {"alerts": {}})
    monkeypatch.setattr(macro_calendar, "update_health", lambda scope, issues, cfg: seen.append((scope, issues)))
    macro_calendar.main()
    assert seen and seen[0][0] == "macro"
