from datetime import date

import pytest

from pmlib import health

TODAY = date(2026, 12, 3)


def keys(issues):
    return {i["key"] for i in issues}


# ── detection ───────────────────────────────────────────────────────────────
def test_snapshot_flags_stale_prices_and_errors():
    snap = {"stocks": [{"ticker": "SMSN.L", "stale": True, "stale_reason": "no price history"},
                       {"ticker": "XYZ", "error": "No price data"},
                       {"ticker": "MSFT", "price_eur": 439.0}], "etfs": []}
    assert keys(health.snapshot_issues(snap, TODAY)) == {"price-stale:SMSN.L", "price-error:XYZ"}


def test_snapshot_flags_etf_fallbacks_and_old_cache_but_not_healthy_etfs():
    def etf(tk, source, as_of="2026-12-03", n=25):
        return {"ticker": tk, "holdings": [{}] * n, "holdings_meta": {"source": source, "as_of": as_of}}
    snap = {"stocks": [], "etfs": [
        etf("SEMI.AS", "ishares"),                                  # fine
        etf("EUNK.DE", "yfinance", n=10),                           # download failed
        etf("IS3N.DE", "ishares-cache", "2026-11-01"),              # cache > 14 days
        etf("QDVE.DE", "ishares-cache", "2026-12-01"),              # recent cache: ok
        etf("SPYY.DE", "ssga"),                                     # not an iShares fund, never flagged
        etf("OTHER.DE", "yfinance", n=10),                          # not an iShares fund
    ]}
    assert keys(health.snapshot_issues(snap, TODAY)) == {"etf-fallback:EUNK.DE", "etf-cache-old:IS3N.DE"}


def row(d, source="broker"):
    return {"date": d, "source": source, "firm": "x", "to_grade": "Buy"}


def test_stale_ratings_feed_is_reported_with_the_newest_date():
    intel = {"holdings": [{"ratings": [row("2026-11-12")]}, {"ratings": [row("2026-10-29")]}]}
    (issue,) = health.intelligence_issues(intel, TODAY)
    assert issue["key"] == "ratings-feed-stale" and "2026-11-12" in issue["message"]


def test_fresh_ratings_feed_is_fine_and_consensus_rows_do_not_count():
    assert health.intelligence_issues({"holdings": [{"ratings": [row("2026-12-01")]}]}, TODAY) == []
    only_consensus = {"holdings": [{"ratings": [row("2026-12-01", "consensus")]}]}
    assert keys(health.intelligence_issues(only_consensus, TODAY)) == {"ratings-feed-stale"}
    assert keys(health.intelligence_issues({"holdings": []}, TODAY)) == {"ratings-feed-stale"}


# ── alerting: once per problem, only if it persists ─────────────────────────
class Mailbox:
    def __init__(self):
        self.sent = []

    def __call__(self, subject, html, cfg):
        self.sent.append(subject)


@pytest.fixture
def env(tmp_path, monkeypatch):
    from pmlib import notify
    monkeypatch.setattr(notify, "append_alert", lambda *a, **k: None)
    return tmp_path / "health.json", Mailbox()


def issue(key="price-stale:SMSN.L", scope="snapshot"):
    return {"key": key, "scope": scope, "message": key}


def run(env, issues, scope="snapshot", day=TODAY):
    path, mail = env
    return health.update_health(scope, issues, {}, sender=mail, path=path, today=day)


def test_a_one_off_problem_does_not_send_mail(env):
    run(env, [issue()])
    run(env, [])                       # gone again on the next run
    assert env[1].sent == []


def test_persistent_problem_mails_exactly_once(env):
    run(env, [issue()])
    assert env[1].sent == []           # 1st run: only noted
    run(env, [issue()])
    assert len(env[1].sent) == 1       # 2nd consecutive run: alert
    run(env, [issue()])
    run(env, [issue()])
    assert len(env[1].sent) == 1       # ... and never again while it persists


def test_it_re_arms_after_the_problem_disappears(env):
    for _ in range(2):
        run(env, [issue()])
    run(env, [])                       # recovered
    for _ in range(2):
        run(env, [issue()])            # back again
    assert len(env[1].sent) == 2


def test_scopes_are_independent_and_both_show_in_the_file(env):
    run(env, [issue("price-stale:A")], "snapshot")
    run(env, [issue("ratings-feed-stale", "intelligence")], "intelligence")
    run(env, [], "snapshot")           # snapshot recovers; intelligence problem must stay
    data = health.load_json(env[0], {})
    assert [i["key"] for i in data["scopes"]["intelligence"]] == ["ratings-feed-stale"]
    assert data["scopes"]["snapshot"] == []
    assert "price-stale:A" not in data["streak"]


def test_since_is_the_day_the_problem_first_appeared(env):
    run(env, [issue()], day=date(2026, 12, 1))
    run(env, [issue()], day=date(2026, 12, 3))
    (i,) = health.load_json(env[0], {})["scopes"]["snapshot"]
    assert i["since"] == "2026-12-01"


def test_spyy_ssga_fallback_and_old_cache_are_flagged():
    def etf(tk, source, as_of="2026-12-03", n=25):
        return {"ticker": tk, "holdings": [{}] * n, "holdings_meta": {"source": source, "as_of": as_of}}
    old = {"stocks": [], "etfs": [etf("SPYY.DE", "ssga-cache", "2026-11-01")]}
    assert keys(health.snapshot_issues(old, TODAY)) == {"etf-cache-old:SPYY.DE"}
    recent = {"stocks": [], "etfs": [etf("SPYY.DE", "ssga-cache", "2026-12-02")]}
    assert keys(health.snapshot_issues(recent, TODAY)) == set()
    failed = {"stocks": [], "etfs": [etf("SPYY.DE", "yfinance", n=10)]}
    issues = health.snapshot_issues(failed, TODAY)
    assert keys(issues) == {"etf-fallback:SPYY.DE"} and "SSGA download failed" in issues[0]["message"]
