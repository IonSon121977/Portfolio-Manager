"""Rating logic: consensus ordering, broker-row mapping, history merge and alerts."""
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from pmlib import ratings
from pmlib.ratings import _rec_oldest_to_newest, _yahoo_action
from pmlib.ratings_history import (clean_history, is_alertable, merge_ratings, newest_broker_date)

TODAY = date.today()
THIS_MONTH = TODAY.strftime("%Y-%m")


def month_back(n):
    y, m = TODAY.year, TODAY.month - n
    while m <= 0:
        m, y = m + 12, y - 1
    return f"{y:04d}-{m:02d}"


def rec_frame(rows):
    """yfinance (>=0.2.5x) format: RangeIndex + 'period' column, NEWEST row first."""
    return pd.DataFrame([{"period": p, "strongBuy": a, "buy": b, "hold": c, "sell": 0, "strongSell": 0}
                         for p, a, b, c in rows])


class FakeTicker:
    rec = None
    ud = None

    def __init__(self, symbol):
        self.symbol = symbol

    @property
    def recommendations(self):
        return FakeTicker.rec

    @property
    def upgrades_downgrades(self):
        return FakeTicker.ud


@pytest.fixture
def fake_yf(monkeypatch):
    monkeypatch.setattr(ratings.yf, "Ticker", FakeTicker)
    FakeTicker.rec = FakeTicker.ud = None
    return FakeTicker


# ── consensus ───────────────────────────────────────────────────────────────
def test_period_column_is_read_oldest_to_newest_with_real_month_labels():
    df = rec_frame([("0m", 14, 41, 3), ("-1m", 12, 41, 5), ("-2m", 14, 39, 2), ("-3m", 14, 38, 3)])
    labels = [lbl for lbl, _ in _rec_oldest_to_newest(df)]
    assert labels == [month_back(3), month_back(2), month_back(1), THIS_MONTH]
    assert all(len(l) == 7 and l[4] == "-" for l in labels)          # never "3" / "0" again


def test_legacy_date_index_keeps_its_order():
    df = pd.DataFrame({"strongBuy": [1, 2]}, index=pd.to_datetime(["2026-09-01", "2026-10-01"]))
    assert [l for l, _ in _rec_oldest_to_newest(df)] == ["2026-09", "2026-10"]


def test_consensus_latest_is_the_current_month_and_trend_follows_it(fake_yf):
    # buy share: this month 95%, last month 80%  ->  improving
    fake_yf.rec = rec_frame([("0m", 20, 40, 3), ("-1m", 10, 40, 12), ("-2m", 10, 40, 12), ("-3m", 10, 40, 12)])
    c = ratings.get_analyst_consensus("MSFT")
    assert c["latest"]["period"] == THIS_MONTH
    assert c["latest"]["buy_pct"] == round(60 / 63 * 100, 1)
    assert c["trend"] == "improving" and c["latest"]["grade"] == "Buy"


def test_consensus_empty_returns_empty_dict(fake_yf):
    assert ratings.get_analyst_consensus("X") == {}


# ── broker rows ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("raw,fg,tg,expected", [
    ("up", "Hold", "Buy", "up"), ("down", "Buy", "Hold", "down"), ("init", "", "Buy", "init"),
    ("main", "Buy", "Buy", "reit"), ("reit", "Buy", "Buy", "reit"),
    ("", "Hold", "Buy", "up"),            # no Action column -> inferred from grades
])
def test_yahoo_action_mapping(raw, fg, tg, expected):
    assert _yahoo_action(raw, fg, tg) == expected


def test_a_downgrade_is_a_downgrade_not_a_reiteration(fake_yf):
    """Buy -> Hold used to be stored as 'reit', which the alert filter then dropped."""
    fake_yf.ud = pd.DataFrame(
        {"Firm": ["Acme"], "ToGrade": ["Hold"], "FromGrade": ["Buy"], "Action": ["down"]},
        index=pd.to_datetime([TODAY]))
    rows = ratings.get_analyst_upgrades("AAA", days_back=7)
    assert rows[0]["action"] == "down" and is_alertable(rows[0])


def test_us_ticker_without_recent_rows_gets_no_fake_consensus_entry(fake_yf):
    fake_yf.ud = pd.DataFrame({"Firm": ["Old"], "ToGrade": ["Buy"], "FromGrade": ["Hold"], "Action": ["up"]},
                              index=pd.to_datetime([TODAY - timedelta(days=40)]))
    fake_yf.rec = rec_frame([("0m", 20, 40, 3)])
    assert ratings.get_analyst_upgrades("AAA", days_back=7) == []


def test_european_ticker_gets_one_stable_monthly_consensus_row(fake_yf):
    fake_yf.rec = rec_frame([("0m", 20, 40, 3), ("-1m", 10, 40, 12)])
    rows = ratings.get_analyst_upgrades("ENR.DE")
    assert len(rows) == 1 and rows[0]["source"] == "consensus"
    assert rows[0]["date"] == THIS_MONTH + "-01"                    # stable -> de-duplicates across runs
    assert not is_alertable(rows[0])


# ── history merge (what intelligence.py does with the fetched rows) ─────────
NOW = datetime(2026, 12, 3, 12, 0)


def row(date_, firm="Acme", frm="Hold", to="Buy", action="up", source="broker"):
    return {"date": date_, "firm": firm, "from_grade": frm, "to_grade": to, "action": action, "source": source}


def test_clean_history_drops_corrupt_entries_and_duplicates():
    junk = [{"date": "3", "firm": "x", "to_grade": "Buy"}] * 50
    old = row("2026-11-12", "OldBroker", "Buy", "Hold", "reit")
    assert clean_history(junk + [old, dict(old)]) == [old]


def test_new_rating_alerts_once():
    history = [row("2026-11-12", "Old")]
    fresh = row("2026-12-03", "NewFirm")
    merged, alerts = merge_ratings(history, [fresh], NOW)
    assert alerts == [fresh] and merged[0] == fresh
    merged2, alerts2 = merge_ratings(merged, [fresh], NOW)          # next run, same data
    assert alerts2 == [] and merged2 == merged


def test_rating_published_a_day_late_still_alerts_but_old_ones_do_not():
    _, a = merge_ratings([], [row("2026-12-02")], NOW)
    assert len(a) == 1
    _, a = merge_ratings([], [row("2026-11-27")], NOW)              # 6 days old: history only
    assert a == []


def test_reiterations_same_grade_and_consensus_rows_never_alert():
    _, a = merge_ratings([], [row("2026-12-03", action="main", frm="Buy", to="Buy"),
                              row("2026-12-03", "F2", "Buy", "Buy", "up"),
                              row("2026-12-03", "F3", "", "Buy", "up", source="consensus")], NOW)
    assert a == []


def test_maintained_rating_with_different_wording_does_not_alert():
    """Yahoo reports 'Overweight' -> 'Buy' as action 'main': same view, new wording."""
    _, a = merge_ratings([], [row("2026-12-03", "F4", "Overweight", "Buy", "reit")], NOW)
    assert a == []


def test_history_is_capped_and_newest_first():
    many = [row(f"2026-10-{d:02d}", f"F{d}") for d in range(1, 29)] + \
           [row(f"2026-11-{d:02d}", f"G{d}") for d in range(1, 29)]
    merged, _ = merge_ratings([], many, NOW, cap=50)
    assert len(merged) == 50 and merged[0]["date"] == "2026-11-28"


def test_newest_broker_date_ignores_consensus_rows():
    holdings = [{"ratings": [row("2026-11-12"), row("2026-12-01", source="consensus")]},
                {"ratings": [row("2026-10-29")]}]
    assert newest_broker_date(holdings) == "2026-11-12"
    assert newest_broker_date([{"ratings": []}]) is None
