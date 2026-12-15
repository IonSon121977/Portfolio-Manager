# pmlib – module map

`scripts/shared.py` is only a facade (`from shared import x` keeps working). The code lives here.
**Rule: new code gets its own module. A test fails if any module exceeds 400 lines.**

| module | what it does |
|---|---|
| `core` | logging, paths, config + JSON helpers (imports nothing from pmlib) |
| `assets` | stock / etf / crypto / commodity / index detection |
| `prices`, `freshness` | quotes, FX → EUR; detects stale / dead quotes |
| `ratings`, `ratings_history` | Yahoo broker ratings + consensus; pure merge/alert logic |
| `etf_common`, `etf_spreadsheet`, `etf_ishares`, `etf_ssga`, `etf_yfinance`, `etf_holdings` | ETF holdings: iShares Excel, SSGA, yfinance, cache, source selection |
| `news`, `events` | headlines; earnings, dividends, splits |
| `notify`, `html_emails`, `html_saturday` | e-mail sending, alert log, HTML templates |
| `health` | detects silent data failures, writes `docs/data/health.json`, e-mails once per problem |
| `earnings_alerts` | "report within 2 days" e-mail from saved dates (fundamentals.json + Saturday list), once per report; next date from Yahoo's company info |
| `consensus_alerts` | detects consensus grade flips (Buy/Hold/Sell) between runs, builds the alert e-mail |
| `fx_effect` | ETF currency effect for 1W / 1M, estimated from the currencies of the holdings |
| `performance` | 1-week / 1-month change in EUR for each snapshot row |
| `weekly_changes` | Saturday "what changed this week": state file, comparison, e-mail section |
| `holdings` | share counts from the `HOLDINGS` secret; never saved to the public config |
| `public_data` | strips shares / EUR amounts from public files; restores them for the private Saturday e-mail |
| `exposure` | exposure in % (companies direct + via ETFs, sector, currency) |
| `etf_breakdown` | sector / currency (/ country) split of a whole ETF from its holdings file |
| `scores` | QVM stock score (quality / value / momentum) with plausibility checks; stored in fundamentals.json |
| `etf_geo` | country names, region and MSCI market; iShares country allocation tab |

Run the tests: `python -m pytest tests -q`
