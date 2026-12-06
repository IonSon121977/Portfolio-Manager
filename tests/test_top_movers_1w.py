"""Saturday e-mail "Top Movers This Week": based on the 1-week change (chg_1w_pct), no week_open.json."""
import pytest

import price_digest
import saturday_summary
from saturday_summary import build_week_movements
from pmlib.html_saturday import saturday_summary_html

SNAP = {"stocks": [
    {"ticker": "A", "name": "Alpha", "price_eur": 110.0, "chg_1w_pct": 10.0},
    {"ticker": "B", "name": "Beta", "price_eur": 80.0, "chg_1w_pct": -20.0},
    {"ticker": "C", "name": "Gamma", "price_eur": 50.0, "chg_1w_pct": None},          # no 1W data
    {"ticker": "D", "name": "Delta", "price_eur": 10.0, "chg_1w_pct": 50.0, "stale": True},
    {"ticker": "E", "name": "Eps", "error": "no data", "chg_1w_pct": 99.0},
    {"ticker": "F", "name": "Phi", "price_eur": 20.0, "chg_1w_pct": 0.5}],
    "etfs": [{"ticker": "ETF1", "name": "World", "price_eur": 97.0, "chg_1w_pct": -3.0}]}


def test_movers_come_from_the_1w_change_sorted_by_size():
    m = build_week_movements(SNAP)
    assert [x["ticker"] for x in m] == ["B", "A", "ETF1", "F"]       # |-20| > |10| > |-3| > |0.5|
    b = m[0]
    assert b["move_pct"] == -20.0 and b["to_eur"] == 80.0 and b["from_eur"] == 100.0
    assert m[1]["from_eur"] == 100.0                                  # 110 / 1.10
    assert m[2]["from_eur"] == 100.0                                  # 97 / 0.97


def test_no_1w_data_gives_no_movers_block():
    snap = {"stocks": [{"ticker": "A", "price_eur": 1.0, "chg_1w_pct": None}], "etfs": []}
    assert build_week_movements(snap) == []
    assert "Top Movers This Week" not in saturday_summary_html(snap, {"holdings": []}, [])


def test_email_block_uses_1w_columns():
    html = saturday_summary_html(SNAP, {"holdings": []}, build_week_movements(SNAP))
    assert "Top Movers This Week" in html
    for col in (">1W Ago<", ">Now<", ">1W Chg<"):
        assert col in html
    assert "Mon Open" not in html and "Fri Close" not in html
    assert "-20.00%" in html and "EUR 100.00" in html and "EUR 80.00" in html


def test_week_open_file_is_gone_from_the_scripts():
    assert not hasattr(saturday_summary, "WEEK_OPEN_F")
    assert not hasattr(price_digest, "WEEK_OPEN_F")
