"""
etf_overlap.py -- how much of two ETFs is invested in the same companies.

Overlap of a pair = sum over the common companies of the smaller of the two weights (0 = nothing
in common, 100 = the same fund). It needs EVERY holding: with the top 30 only, SPYY / EUNK shows
0.5 % instead of about 12 %. The full lists are used while the job runs and are not saved; only the
result is. If a fund's list could not be downloaded today, its pairs keep their last value + date.

iShares and SSGA share no common id (tickers are local, only SSGA has the ISIN), so companies are
matched by name. Names that cannot be matched count as different: the overlap is a minimum.
"""

import re
from datetime import date

from .exposure import norm_name

_LEGAL = {"AB", "ABP", "ASA", "OYJ", "SPA", "SCA", "SGPS", "AKTIENGESELLSCHAFT"}      # added by one provider only
_MIN_PREFIX = 7      # letters two names must share at the start to be the same company


def company_key(name: str) -> str:
    """"Texas Instruments Inc" = "TEXAS INSTRUMENT INC", "L'Oreal SA" = "LOREAL"."""
    words = norm_name(re.sub(r"['’`]", "", name or "")).split()
    words = [w for w in words if w not in _LEGAL] or words
    return " ".join(w[:-1] if len(w) > 4 and w.endswith("S") else w for w in words)


def company_weights(holdings: list) -> dict:
    """[{name, weight_pct}] -> {company: %}; share classes of one company are added up."""
    out = {}
    for h in holdings:
        key, w = company_key(h.get("name")), h.get("weight_pct") or 0
        if key and w > 0:
            out[key] = out.get(key, 0.0) + w
    return out


def _starts_like(a: str, b: str) -> bool:
    """One name is the beginning of the other, cut at a word or by the provider's length limit."""
    short, long_ = sorted((a, b), key=len)
    return len(short) >= _MIN_PREFIX and long_.startswith(short + " ")


def overlap_pct(a: dict, b: dict) -> float:
    """a, b: company_weights() of two funds."""
    common = a.keys() & b.keys()
    total = sum(min(a[k], b[k]) for k in common)
    rest_b = {}
    for k in b.keys() - common:
        rest_b.setdefault(k.split()[0], []).append(k)
    for k in sorted(a.keys() - common):
        hits = [m for m in rest_b.get(k.split()[0], []) if _starts_like(k, m)]
        if len(hits) == 1:                                  # only when there is no doubt
            total += min(a[k], b[hits[0]])
            rest_b[k.split()[0]].remove(hits[0])
    return round(min(total, 100.0), 1)


def overlap_pairs(full_lists: dict, tickers: list, previous: list = None, today: date = None) -> list:
    """
    full_lists: {ticker: every holding} of the funds downloaded in this run.
    -> [{"a", "b", "pct", "as_of"}] for every pair of `tickers`; a pair without two full lists
    keeps its previous entry, or is left out when there is none.
    """
    day     = (today or date.today()).isoformat()
    weights = {t: company_weights(h) for t, h in full_lists.items() if h}
    old     = {frozenset((p.get("a"), p.get("b"))): p for p in previous or []}
    out = []
    for i, a in enumerate(tickers):
        for b in tickers[i + 1:]:
            if a in weights and b in weights:
                out.append({"a": a, "b": b, "pct": overlap_pct(weights[a], weights[b]), "as_of": day})
            elif frozenset((a, b)) in old:
                out.append(dict(old[frozenset((a, b))], a=a, b=b))
    return out

