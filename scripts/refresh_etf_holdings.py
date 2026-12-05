#!/usr/bin/env python3
"""
Refresh the full ETF holdings cache (docs/data/etf_holdings_cache.json).

WHY: iShares blocks GitHub's data-centre IPs ("Unknown site: uk"), so the scheduled
job can only get yfinance's top 10. Run this script on your own PC (home connection),
then commit the updated cache file - the GitHub job uses it whenever its own download
is blocked.

    python scripts/refresh_etf_holdings.py
    git add docs/data/etf_holdings_cache.json
    git commit -m "refresh ETF holdings cache" && git push

Holdings of index ETFs change slowly - once a month is plenty.
Sends no emails and does not touch snapshot.json.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from pmlib.etf_common import ISHARES_PRODUCTS, _etf_cache_load   # noqa: E402
from pmlib.etf_holdings import get_etf_holdings                  # noqa: E402
from datetime import date                                         # noqa: E402


def main() -> int:
    tickers = list(ISHARES_PRODUCTS)
    failed = []
    for tk in tickers:
        get_etf_holdings(tk, use_cache=False)      # force a real download
        entry = _etf_cache_load().get(tk, {})
        if entry.get("as_of") == date.today().isoformat():
            print(f"  OK    {tk}: {len(entry['holdings'])} positions")
        else:
            print(f"  FAIL  {tk}: download blocked/failed - cache unchanged")
            failed.append(tk)
    print()
    if failed:
        print("Failed:", ", ".join(failed), "- see the log lines above.")
        return 1
    print("Done. Now commit docs/data/etf_holdings_cache.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
