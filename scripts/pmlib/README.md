# pmlib – module map

`scripts/shared.py` is only a facade (`from shared import x` keeps working). The code lives here.
**Rule: new code gets its own module. A test fails if any module exceeds 400 lines.**

| module | what it does |
|---|---|
| `core` | logging, paths, config + JSON helpers (imports nothing from pmlib) |
| `assets` | stock / etf / crypto / commodity / index detection |
| `prices`, `freshness` | quotes, FX → EUR; detects stale / dead quotes |
| `ratings`, `ratings_history` | Yahoo broker ratings + consensus; pure merge/alert logic |
| `morningstar` | Morningstar star / analyst rating via mstarpy (not called by any script at the moment) |
| `etf_common`, `etf_spreadsheet`, `etf_ishares`, `etf_ssga`, `etf_yfinance`, `etf_holdings` | ETF holdings: iShares Excel, SSGA, yfinance, cache, source selection |
| `news`, `events` | headlines; earnings, dividends, splits |
| `notify`, `html_emails`, `html_saturday` | e-mail sending, alert log, HTML templates |
| `health` | detects silent data failures, writes `docs/data/health.json`, e-mails once per problem |
| `consensus_alerts` | detects consensus grade flips (Buy/Hold/Sell) between runs, builds the alert e-mail |

Run the tests: `python -m pytest tests -q`
