"""
public_data.py -- what may be written to the public repo (docs/data/*.json).

The repo and the dashboard are public, so share counts and EUR amounts never go there:
  portfolio_view()      -> no shares / value_eur / total_eur; adds weight_pct per position,
                           portfolio % changes (day / 1W / 1M) and the exposure view
  split_private()       -> what shows ownership (those three) apart from the public rest
  public_fundamentals() -> no shares / value_eur / total_eur
E-mails are private: they use the full in-memory snapshot, and the Saturday job rebuilds the
EUR values with restore_values() from the HOLDINGS secret.
"""

import copy

from .exposure import compute_exposure

PRIVATE_KEYS = ("shares", "value_eur")

# Weights and exposure are published with one decimal (owner's choice, Dec 2026). With two decimals and
# the public prices, the numbers of (whole) shares and the portfolio value could be worked out.
WEIGHT_DECIMALS = 1

BENCHMARK = "SPYY.DE"        # MSCI ACWI: the world index the portfolio is compared with


def _rows(snapshot: dict) -> list:
    return [r for r in snapshot.get("stocks", []) + snapshot.get("etfs", []) if not r.get("error")]


def portfolio_change(snapshot: dict, field: str):
    """% change of the held positions together, from each position's own % change (EUR)."""
    now = before = 0.0
    for r in _rows(snapshot):
        v, c = r.get("value_eur") or 0, r.get(field)
        if v > 0 and c is not None and c > -100:
            now += v
            before += v / (1 + c / 100)
    return round((now - before) / before * 100, 2) if before else None


def portfolio_fx_split(snapshot: dict, period: str) -> dict:
    """Portfolio 1W / 1M change split into price (trading currencies) and currency effect, from
    each position's local_*/fx_* (ETFs: estimated). Same positions as portfolio_change."""
    now = before = at_old_fx = 0.0
    for r in _rows(snapshot):
        v, c, loc = r.get("value_eur") or 0, r.get("chg_" + period + "_pct"), r.get("local_" + period + "_pct")
        if v > 0 and c is not None and c > -100 and loc is not None:
            b = v / (1 + c / 100)
            now += v
            before += b
            at_old_fx += b * (1 + loc / 100)          # today's prices at the old exchange rates
    if not before:
        return {"local_pct": None, "fx_pct": None}
    local = at_old_fx / before - 1
    return {"local_pct": round(local * 100, 2), "fx_pct": round(((now / before) / (1 + local) - 1) * 100, 2)}


def _with_day_eur(snapshot: dict) -> dict:
    """Same rows, "day_eur" = day change incl. currency (trading currency only if FX is unknown)."""
    def row(r):
        d = r.get("chg_day_pct")
        return dict(r, day_eur=d if d is not None else r.get("change_pct"))
    return {k: [row(r) for r in snapshot.get(k, [])] for k in ("stocks", "etfs")}


def benchmark(snapshot: dict, total: float):
    """The world index ETF's own changes in EUR, or None when it has no usable price."""
    for r in _with_day_eur(snapshot)["etfs"]:
        if r.get("ticker") == BENCHMARK and not r.get("error") and not r.get("stale"):
            v = r.get("value_eur") or 0
            return {"ticker": BENCHMARK, "day_pct": r["day_eur"], "w1_pct": r.get("chg_1w_pct"),
                    "m1_pct": r.get("chg_1m_pct"),
                    "weight_pct": round(v / total * 100, WEIGHT_DECIMALS) if total > 0 and v > 0 else None}
    return None


def _rounded(obj):
    """Every number of the exposure view with WEIGHT_DECIMALS; lines that become 0.0 are dropped."""
    if isinstance(obj, float):
        return round(obj, WEIGHT_DECIMALS)
    if isinstance(obj, dict):
        return {k: _rounded(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [r for r in map(_rounded, obj) if not (isinstance(r, dict) and r.get("pct", 1) == 0)]
    return obj


def split_private(view: dict) -> tuple:
    """
    portfolio_view() -> (public, private). Public: prices and changes of everything tracked, with no
    hint of what is owned. Private: weights, portfolio change and exposure; private_file.py encrypts it.
    """
    public  = copy.deepcopy(view)
    weights = {}
    for r in public.get("stocks", []) + public.get("etfs", []):
        w = r.pop("weight_pct", None)
        if w is not None:
            weights[r.get("ticker")] = w
    return public, {"timestamp": view.get("timestamp"), "weights": weights,
                    "portfolio": public.pop("portfolio", None), "exposure": public.pop("exposure", None)}


def portfolio_view(snapshot: dict, cfg: dict) -> dict:
    """The snapshot in % only: no shares / EUR values, but weights, portfolio change and exposure."""
    holdings = cfg["portfolio"]["stocks"] + cfg["portfolio"]["etfs"]
    isin  = {h["ticker"]: h["isin"] for h in holdings if h.get("ticker") and h.get("isin")}
    names = {h["ticker"]: h["name"] for h in holdings if h.get("ticker") and h.get("name")}
    total = sum(r.get("value_eur") or 0 for r in _rows(snapshot))

    pub = copy.deepcopy(snapshot)
    for r in pub.get("stocks", []) + pub.get("etfs", []):
        v = r.get("value_eur") or 0
        r["weight_pct"] = round(v / total * 100, WEIGHT_DECIMALS) if total > 0 and v > 0 else None
        for k in PRIVATE_KEYS:
            r.pop(k, None)
    pub.pop("total_eur", None)
    pub.pop("week_start_eur", None)
    pub["portfolio"] = {
        "day_pct": portfolio_change(_with_day_eur(snapshot), "day_eur"),
        "w1_pct":  portfolio_change(snapshot, "chg_1w_pct"),
        "m1_pct":  portfolio_change(snapshot, "chg_1m_pct"),
        "w1_split": portfolio_fx_split(snapshot, "1w"),
        "m1_split": portfolio_fx_split(snapshot, "1m"),
        "benchmark": benchmark(snapshot, total),
    }
    pub["exposure"] = _rounded(compute_exposure(snapshot, isin, names))
    return pub


def public_fundamentals(output: dict) -> dict:
    pub = copy.deepcopy(output)
    pub.pop("total_eur", None)
    for h in pub.get("holdings", []):
        for k in PRIVATE_KEYS:
            h.pop(k, None)
    return pub


def restore_values(snapshot: dict, cfg: dict) -> dict:
    """Saturday e-mail: put shares / EUR values back from the (secret) config; in place."""
    shares = {h["ticker"]: h.get("shares", 0) or 0
              for h in cfg["portfolio"]["stocks"] + cfg["portfolio"]["etfs"] if h.get("ticker")}
    total = 0.0
    for r in snapshot.get("stocks", []) + snapshot.get("etfs", []):
        r["shares"] = shares.get(r.get("ticker"), 0)
        r["value_eur"] = round((r.get("price_eur") or 0) * r["shares"], 2) if not r.get("error") else 0.0
        total += r["value_eur"]
    snapshot["total_eur"] = round(total, 2)
    w1 = portfolio_change(snapshot, "chg_1w_pct")
    snapshot["week_start_eur"] = round(total / (1 + w1 / 100), 2) if w1 is not None and total else None
    return snapshot
