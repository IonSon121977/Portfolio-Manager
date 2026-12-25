# 📊 Portfolio Intelligence Monitor

A fully automated personal portfolio monitoring system running on GitHub Actions with zero monthly cost. Tracks stocks, ETFs, crypto and commodities across European and US exchanges, sends email alerts, and provides a live dashboard.

**Dashboard:** https://ionson121977.github.io/Portfolio-Manager/

---

## 🏗 Architecture

```
GitHub Actions (scheduled workflows)
    ↓ fetch data via yfinance, iShares / SSGA files, news RSS feeds, FRED API
    ↓ commit JSON to docs/data/
GitHub Pages (static dashboard)
    ↓ serves docs/index.html + docs/data/*.json
Browser
    ↓ renders dashboard from JSON files (private part: encrypted, opened with your password)
```

**No server. No database. No paid APIs (an optional free FRED key adds macro dates). 100% free to host.**

---

## ⚡ Workflows

Cron schedules are in UTC; the times below are CET (winter time).

| Workflow | Schedule (CET) | What it does |
|---|---|---|
| **Price Digest** (`price_digest.yml`) | 06:03 Mon–Fri | Snapshot of all tickers, ETF holdings, morning digest e-mail with news, earnings alerts (next 2 days) |
| **Movement & Intelligence** (`movement_check.yml`) | 08:41, 10:42, 12:41, 15:41, 18:41, 20:11 Mon–Fri | Fresh snapshot, movement alerts vs. the previous close, 52W high/low alerts, earnings alerts (next 2 days), broker ratings, analyst consensus, news per ticker |
| **Fundamentals Update** (`fundamentals.yml`) | 07:16, 09:05, 11:04, 14:04, 16:04, 18:04 Mon–Fri | Fundamentals per stock (incl. the next earnings date), then `market_sentiment.py` and `macro_calendar.py` |
| **Saturday Summary** (`saturday_summary.yml`) | 10:02 Saturday | Weekly summary e-mail (week change, top movers, next-week calendar), 4-week earnings + dividend calendar for the dashboard |
| **Deploy Pages** (`deploy.yml`) | On push to `docs/`, or triggered by the workflows above | Publishes the dashboard to GitHub Pages |
| **Tests** (`tests.yml`) | On push to `scripts/`, `tests/`, `requirements.txt`; on pull requests | Runs the pytest suite (see [Development & tests](#-development--tests)) |

All workflows can also be started by hand (`workflow_dispatch`). **GitHub often starts scheduled runs late, here by hours:** the digest planned for 05:03 UTC was sent between 10:57 and 12:51 UTC on 21–25 Dec 2026 (`alerts.json`).

Workflows save their files with `scripts/commit_data.sh`: if another run pushed in the meantime, the files are put on top of the new state and pushed again (a changed `portfolio_config.json` on the branch wins).

---

## 📁 Repository Structure

```
.github/workflows/
  price_digest.yml          # Morning digest + snapshot + ETF holdings + earnings alerts
  movement_check.yml        # Intraday movement + 52W alerts + intelligence (ratings + news)
  fundamentals.yml          # Fundamentals + market sentiment + macro calendar
  saturday_summary.yml      # Weekly summary e-mail + weekly_report.json
  deploy.yml                # GitHub Pages deployment
  tests.yml                 # pytest on every push / pull request

scripts/
  shared.py                 # Thin facade: `from shared import ...` keeps working
  pmlib/                    # The real library - one small module per concern (see pmlib/README.md)
    core.py                 #   logging, paths, config + JSON helpers
    assets.py               #   stock / etf / crypto / commodity / index detection
    prices.py, freshness.py #   quotes + FX to EUR; detection of stale / dead quotes
    ratings.py              #   Yahoo broker upgrades/downgrades + monthly consensus
    ratings_history.py      #   pure merge / de-duplicate / alert logic for rating history
    etf_*.py                #   ETF holdings: iShares Excel, SSGA xlsx, yfinance, cache, source choice
    news.py, events.py      #   multi-source headlines; earnings, dividends, splits
    earnings_alerts.py      #   "report within 2 days" e-mail, once per report
    notify.py, html_*.py    #   e-mail sending, alert log, HTML e-mail templates
    health.py               #   silent-failure detection -> health.json + one e-mail per problem
    holdings.py             #   share counts from the HOLDINGS secret; never written back to the repo
    public_data.py          #   what may go into the public files (% only) + EUR values back for e-mails
    private_file.py         #   encrypts the private part of the dashboard
    exposure.py             #   exposure in %: companies (direct + via ETF top-30), sector, currency
    etf_breakdown.py        #   sector / currency (/ country) split of a whole ETF (all holdings)
    etf_overlap.py          #   overlap of two ETFs from their full holdings lists
    etf_geo.py              #   country names, region, MSCI market; iShares country allocation
    performance.py          #   1-week / 1-month change in EUR (daily closes + that day's FX rate)
    weekly_changes.py       #   "What changed this week": weekly state, comparison, e-mail section
    consensus_alerts.py     #   consensus grade-change detection + alert e-mail
  price_digest.py           # Snapshot + morning digest (DIGEST_MODE=full) or movement check (DIGEST_MODE=movement)
  intelligence.py           # Analyst ratings + consensus (+ consensus change alerts) + news
  fundamentals.py           # P/E, P/B, ROE, margins, growth, earnings surprise,
                            # revenue trends, insider transactions, analyst targets, short interest
  market_sentiment.py       # Composite sentiment: VIX, VIX term, HY spread, S&P 500, SOX, DAX, EUR/USD
  macro_calendar.py         # ECB/FOMC dates (hardcoded) + US CPI/NFP/Eurozone HICP via FRED
  saturday_summary.py       # Weekly summary e-mail + next-week and 4-week calendars
  refresh_etf_holdings.py   # Optional: refresh the ETF holdings cache from your own PC

docs/
  index.html                # Single-page dashboard (vanilla JS)
  email_preview.html        # Static preview of the e-mail layout
  data/
    snapshot.json           # Latest prices, ETF overlap, ETF top-30 holdings (no shares / EUR amounts)
    intelligence.json       # Analyst ratings (also used to alert only once), consensus, 6-month history, news
    fundamentals.json       # Fundamentals per stock (no shares / EUR amounts)
    market_sentiment.json   # Composite score + market indicators
    market_sentiment_history.json # One composite score per day (last 400 days)
    private.json            # Encrypted: weights, portfolio change, exposure (needs the DASHBOARD_PASSWORD secret)
    macro_calendar.json     # ECB/FOMC/CPI/NFP/HICP — rolling 4-week window
    weekly_report.json      # Next-week calendar + 4-week earnings and dividend calendars + "what changed"
    weekly_state.json       # Last Saturday's grades / targets / known dates (for "what changed")
    alerts.json             # Alert log (last 500 entries)
    52w_alerted_today.json  # 52W alert de-duplication (resets daily)
    earnings_alerted.json   # Earnings alerts already sent: ticker -> report date
    health.json             # Current data-health issues (shown as dashboard banner)
    etf_holdings_cache.json # Last successful iShares / SSGA download: top holdings + sector / currency / country split (fallback)

webapp/                     # Separate Next.js app (see below) - not built or deployed by any workflow
tests/                      # pytest suite + a real iShares workbook as fixture
portfolio_config.json       # Tickers, names, ISINs, alert settings, prices and closes of the last movement check (share counts: HOLDINGS secret)
requirements.txt            # Python dependencies for all workflows
```

---

## 📈 Dashboard Tabs

> **Public and private part.** The page is public. Everybody sees prices, changes, scores and news of everything tracked, alphabetically, with no hint of what is owned. Weights, exposure and the portfolio's change are **encrypted** (`docs/data/private.json`) and appear after you type your password (see [Security](#-security)).

### 🏠 Dashboard
- Portfolio change in %: today, 1 week, 1 month (no EUR total — the dashboard is public). All three include currency moves; "today" = since the previous close (hover a day cell for price / currency). E-mails still show the day change in the trading currency
- **Portfolio vs world index:** the same three figures next to SPYY (MSCI ACWI) and the difference in points. It uses today's holdings for the whole period, because purchases and sales are not known
- Chart "Today, everything tracked": day change of every stock and ETF, biggest gain to biggest loss; every row also has its 52-week range and a bar for the 1-month change
- Per-holding table: live price, day change %, **1-week and 1-month change %** (in EUR, vs. the close on the last trading day on/before 7 days / 1 month ago, converted with that day's exchange rate — so currency moves are included), weight (private; % of the portfolio, "—" for watchlist entries), analyst mean target, upside %
- **Currency effect:** hover a 1W / 1M cell to see it split into the price change in the trading currency and the currency effect ((1 + change in EUR) = (1 + price) × (1 + currency)). For ETFs the currency effect is **estimated** from the currencies of their holdings (iShares / SSGA currency split, currencies ≥ 0.5 % of the fund priced against EUR, cash and smaller currencies count as 0; the tooltip shows the % of the fund covered). Under the portfolio's 1W / 1M change the same split for the whole portfolio
- Reload button + last-updated timestamp
- **⚠ marker** next to a ticker whose price is stale or unverifiable (hover for the reason)
- **Data health banner** under the tabs whenever a data source looks broken (see [Data health](#-data-health))

### 📊 Stock Scores (QVM)
- **A rough sorting aid, not a forecast:** shown as a group — High (65+ points), Middle (50–64), Low (below 50) — plus the three parts. Nothing shows that it predicts returns
- **No score** when Yahoo's figures contradict each other (its trailing P/E differs more than 10 % from price ÷ earnings per share, e.g. SMSN.L)
- **Profit margin and P/E use the average margin** of the last 3–5 full years (profits ÷ revenues; P/E = price/sales ÷ that margin), so a record year does not look excellent and cheap at once. With fewer than 3 complete years on Yahoo: last 12 months, as before; the breakdown names which one was used
- Quality-Value-Momentum score (0–100) for **single stocks** (ETFs are not scored), calculated by the Fundamentals job in `scripts/pmlib/scores.py` and stored in `fundamentals.json`; the dashboard only displays it
- Quality 40 %: ROE, profit margin, gross margin, revenue growth, debt/equity, current ratio (quick ratio shown, not scored)
- Value 35 %: P/B, P/E (loss = 0 points; Yahoo's forward P/E is used when it has no trailing one, and is labelled "P/E Ratio (forward)" in the breakdown), FCF yield, P/S
- Momentum 25 %: 12-month and 6-month price change in EUR, position in the 52-week range (analyst upside shown, not scored)
- Yahoo's debt/equity is a percentage and is converted (28.5 → 0.285); its dividend yield is a percentage too
- Missing values are left out (not counted as 0); implausible values (FCF yield beyond ±50 %, P/S < 0.05, P/B outside 0.05–200, P/E between 0 and 1) are left out and flagged ⚠; a pillar needs half of its weight in usable values, the total needs 2 of 3 pillars (weights rescaled)
- Banks / insurers ("Financial Services"): debt/equity, current ratio and gross margin are "n/a"
- ⚠ also when Yahoo quotes a stock in a different currency than the company reports in (e.g. SMSN.L: USD vs KRW) — Yahoo's ratios are often distorted there
- Bands and weights are the project's own choices, not a published model
- Sortable table, click-through score breakdown with each metric's points / status, export to CSV/JSON/XML/HTML/PDF

### 🌍 Market Intelligence
- **Composite Sentiment Score** (0–100, 50 = neutral), fixed weights adding up to 100 %:

  | Indicator | Source | Weight | Score bands (project's own choice) |
  |---|---|---|---|
  | VIX level | Yahoo `^VIX` | 15 % | <12: 90 · <15: 75 · <20: 60 · <25: 50 · <30: 35 · <40: 20 · else 10 |
  | VIX ÷ 3-month VIX | Yahoo `^VIX`, `^VIX3M` | 10 % | <0.85: 70 · <0.95: 60 · <1.00: 50 · <1.10: 35 · else 20 |
  | US high-yield credit spread | FRED `BAMLH0A0HYM2` (API with `FRED_API_KEY`, else the public CSV; older than 10 days = missing) | 15 % | <3 %: 70 · <4: 60 · <5: 50 · <6: 40 · <8: 25 · else 15 |
  | S&P 500 vs 50-day average | Yahoo `^GSPC` | 25 % | >+5 %: 80 · >+2: 65 · >0: 55 · >−2: 45 · >−5: 35 · else 20 |
  | Semiconductors (SOX) vs 50-day average | Yahoo `^SOX` | 10 % | same as S&P 500 |
  | DAX vs 50-day average | Yahoo `^GDAXI` | 15 % | same |
  | EUR/USD vs 50-day average | Yahoo `EURUSD=X` | 10 % | same (euro stronger = higher) |

  The stock part is 70 % US / 30 % Europe. The 50-day average needs 50 daily closes, otherwise that indicator has no trend. An indicator without data is left out and the other weights are rescaled; at least 5 of the 7 are needed, otherwise "Not available". One value per day is kept (`market_sentiment_history.json`) and shown as a 30-day line. Bands and weights are the project's own choices, not a published model. Changed Dec 2026: VSTOXX removed (no Yahoo symbol), Euro Stoxx 50 dropped (overlaps with the DAX), EUR/USD one-day change replaced by its 50-day trend.
- **Analyst Targets & 52W Range**: all holdings sorted by upside %, visual 52W bar, consensus grade
- **Short Interest**: short % of float + days-to-cover ranked table with squeeze risk indicator
- **Earnings Surprise History**: last 4 quarters beat/miss per holding, streak badge (✓✓✓✗), portfolio beat rate
- **Revenue vs Net Income trend**: 4-quarter bar chart per holding. Since Dec 2026 Yahoo gives no "Total Revenue" (yfinance issue #3095); revenue is then **gross profit + cost of revenue** (the same figure by definition; the bar's tooltip says so). "Operating Revenue" is not used (it is not total revenue for every industry, e.g. insurers); a stock without exact figures shows "Revenue not available from Yahoo", net income is still shown
- **Insider Transactions**: last 10 transactions per holding

### 🧠 Intelligence
- **Recent Rating Changes table**: newest broker upgrades/downgrades stored across US holdings (yfinance `upgrades_downgrades`)
  - Only single stocks are queried; ETFs, crypto and futures have no analyst coverage on Yahoo and are skipped
  - Yahoo's feed can stop updating - the health check tells you when that happens
- **Per-holding cards** showing:
  - Consensus badge: Buy/Hold/Sell counts, total analyst count, trend arrow (improving/deteriorating/stable, this month vs. last month) — works for all exchanges via `t.recommendations`
  - 6-month consensus trend sparkline (stacked Buy/Hold/Sell bars, hoverable)
  - 30-day broker change timeline: colour-coded dots (🟢 upgrade / 🔴 downgrade / ⚪ reiteration), hover for firm + grade detail
  - News: up to 6 articles from yfinance, Yahoo RSS, Google News RSS, Bing News RSS, Seeking Alpha (US only), deduplicated by title, sorted by date

### 🧭 Exposure
Private (after the password), except the ETF overlap. Bars show the split by sector, currency, country, region and market.
- Where the money really sits, in % of the portfolio: each company's **direct** share, its share **via ETFs** (ETF weight × the company's weight in the ETF's top-30 list) and the **total**, with the ETFs that hold it
- The same company is matched across ETFs and direct positions by ISIN, otherwise by a normalised name (e.g. Alphabet class A + C = one row)
- "Via ETFs" is a minimum: only each ETF's top 30 holdings are used (`ETF_TOP_N` in `pmlib/etf_common.py`; the iShares / SSGA files list every holding, Yahoo's fallback at most 10); the rest of each ETF is shown as one line
- By sector and by currency: direct positions plus the ETFs looked through in full (every holding's sector and trading currency, from the iShares and SSGA files; sector names mapped to Yahoo's); cash / FX hedges / futures inside ETFs are one line "ETF cash & other"
- By country: direct positions (Yahoo, headquarters), SPYY (every holding, SSGA "trade country"), iShares ETFs (top countries from the "Portfolioallokation" tab, issuer's seat; the rest is "ETF other countries"); QDVE publishes no countries and is counted as United States by a fixed rule (`FIXED_COUNTRY` in `etf_geo.py`, noted on the dashboard)
- By region (continent) and by market (MSCI Developed / Emerging, with regions under each), grouped from the countries; MSCI list as of the June 2026 review (Greece moves to Developed in May 2027 — one line in `etf_geo.py`)

- **ETF overlap:** share of two ETFs invested in the same companies (sum of the smaller weights), from the full holdings lists (the top 30 alone would show 0.5 % instead of about 13 % for SPYY / EUNK). Companies are matched by name, so it is a minimum. If a list cannot be downloaded, the last value stays, with its date

### 🗂 ETF Holdings
- Top 30 holdings per ETF with proportional weight % bar
- A **source line** under each ETF shows where the list came from and its date (e.g. `Source: iShares, as of 2026-12-03`); it turns amber for a partial list (yfinance top 10) or cached data older than 7 days
- **EUNK, IS3N, QDVE, SEMI** (iShares): downloaded from the same BlackRock `get-fund-document` endpoint the *Herunterladen* button on the German product page uses. It returns an Excel-2003 XML workbook; the `Positionen` sheet is parsed (German headers and number formats, cash/derivative rows dropped)
- **SPYY** (SPDR): SSGA daily xlsx (columns: ISIN, Security Name, Percent of Fund)
- Fallback chain: provider download → **cached last full list** (`etf_holdings_cache.json`) → yfinance `funds_data.top_holdings` (10 holdings)

### 🔔 Alerts
- Filterable log of all alerts: movement, rating change, consensus change, 52W high/low, earnings proximity, digest
- Last 500 entries with timestamp, ticker, type, message

### 📅 Weekly Report
- **Sentiment banner**: composite score + emoji, VIX level (colour-coded), one line of facts (indicators used, VIX, credit spread, S&P 500 / SOX / DAX / EUR/USD vs 50-day average, indicators not available)
- **What changed this week** (same as in the Saturday e-mail): consensus grade changes, analyst mean target changes of ±5% or more, new earnings / ex-dividend dates in the next 4 weeks, top 5 movers by 1-week change, open data problems. The first Saturday only saves the starting point (`weekly_state.json`)
- **Analyst Targets table**: all holdings sorted by analyst upside, with 52W range bar and consensus grade
- **Earnings Calls**: next 4 weeks — date, ticker, company, quarter, EPS estimate, revenue estimate
- **Ex-Dividend Calendar**: rolling 4-week forward view — ex-date, ticker, company, amount, currency, pay date; grouped by week
- **Stock Splits**: next week
- **Macro Event Calendar**: ECB decision + press conference, FOMC, US CPI, US NFP, Eurozone HICP — next 4 weeks, filterable by All / High Impact / EUR / USD / GBP

### Changing tickers or settings
There is no settings page (the Configure tab was removed in Dec 2026: it started empty, and its file would have overwritten the news settings). Edit `portfolio_config.json` on GitHub: add or remove a block `{"ticker": …, "name": …, "isin": …}` under `stocks` or `etfs`; the alert threshold is `movement_threshold_pct`. Share counts go into the `HOLDINGS` secret.

---

## 📧 Email Alerts

All emails are sent via SMTP through AgentMail (`smtp.agentmail.to`, fixed in `pmlib/notify.py`; change it there for another provider). A failed send is retried twice.

| Alert | Trigger |
|---|---|
| Morning Digest | Mon–Fri 06:03 CET — snapshot + top movers + news headlines |
| Movement Alert | A ticker moves ±3% (`movement_threshold_pct` in `portfolio_config.json`) from the **previous close** (in EUR, incl. currency) — checked 6× per day, independent of when GitHub starts the runs. One alert when the limit is crossed, another after each further 1 % since the last check; every trading day starts fresh. Bitcoin's day changes at midnight UTC |
| Rating Change | New broker upgrade/downgrade (not seen before, dated within the last 2 days; plain reiterations are ignored) - US stocks, yfinance |
| Consensus Change | A stock's analyst consensus grade flips (Buy / Hold / Sell) since the previous run — all stocks incl. watchlist, all exchanges; one e-mail per run listing every change |
| 52W High/Low | Ticker within 0.5% of its 52-week high or low — once per day per ticker, and not again while its price has not changed (holidays, weekends) |
| Earnings Alert | A stock reports earnings today or in the next 2 days - checked in the morning digest and in the 6 movement runs, **one e-mail per report** (`earnings_alerted.json`); if the date moves, one more e-mail "date moved from …". The date comes from Yahoo's company info saved by the Fundamentals job (no extra Yahoo call), EPS / revenue estimates from the Saturday list; a stock without a usable date there is asked directly. Estimates show the stock's currency, or "currency not certain" when it trades and reports in different ones (e.g. ASML in USD / EUR) |
| Weekly Summary | Saturday 10:02 CET — "What changed this week", 1W / 1M change per stock and ETF, movers, rating changes, news, next-week calendar |
| Data Health Warning | A data problem persists for 2 runs in a row (see below) - sent once per problem |

---

## 🩺 Data health

Sources like Yahoo can go stale without any error - the broker-rating feed once stopped updating for weeks and nothing said so. After every run `pmlib/health.py` checks:

| Check | Raised when |
|---|---|
| Stale / dead price | A `+0.00%` quote has no recent price history (wrong ticker, delisted). Logged as `STALE`, never as `OK`; never triggers movement or 52W alerts |
| Failed price | A ticker returns no price at all |
| ETF holdings fallback | An iShares or SSGA ETF fell back to yfinance's partial list (no split), or its cached copy is older than 14 days |
| Broker-rating feed stale | The newest broker rating across all holdings is older than 10 days |
| Revenue missing | No stock has quarterly revenue (Yahoo changed its income statement; checked by the Fundamentals workflow) |
| Exchange rate missing | Yahoo gave no rate for a currency: the one of the last snapshot is used (`fx_rates` in `snapshot.json`); if there is none, the ticker shows an error - never a made-up rate |
| FRED calendar empty | `FRED_API_KEY` is set but FRED returned no CPI / payrolls / HICP date for the next 4 weeks |
| Central-bank dates run out | Fewer than 2 future ECB or FOMC dates are left in `macro_calendar.py` (checked by the Fundamentals workflow) |

Issues are written to `docs/data/health.json` and shown as a banner on the dashboard. You get **one e-mail per problem**, and only if it is seen in **two consecutive runs**, so a single Yahoo hiccup stays quiet. When a problem disappears it is forgotten, so it alerts again if it returns.

---

## ⚠ Known limitations

- **Yahoo's broker-rating feed can go stale** (it stopped updating in November 2026). The code cannot fix that; the health banner reports it. The feed is still queried in case Yahoo fixes it. Meanwhile, **consensus change alerts** (monthly Buy/Hold/Sell counts, which kept updating) tell you when analyst opinion on a stock shifts — without the individual firm. Free per-firm alternatives checked in Dec 2026: Finnhub (upgrade/downgrade is premium-only), FMP free plan (limited fixed symbol list, few of these tickers), so none was added.
- **iShares blocks some URLs from GitHub's servers.** The old `…/latest-holdings.csv` links answer `400 Unknown site: uk` there; the Excel download endpoint above works. If a download ever fails, the cached copy is used. To refresh the cache from your own PC: `python scripts/refresh_etf_holdings.py`, then commit `docs/data/etf_holdings_cache.json`.
- Holdings weights come from the provider's own file and can differ noticeably from yfinance's top-10 numbers (different date and method).
- **ECB and FOMC dates are hardcoded** in `macro_calendar.py` and currently run until December 2027 (ECB) and November 2027 (FOMC). The data-health check warns when fewer than 2 future dates are left; then add the next year's dates from the ECB and Federal Reserve calendars. A test checks that every ECB date is a Thursday and every FOMC date a Wednesday.
- **Google News RSS can rate-limit** (`HTTP 429`) when many tickers are fetched in a row. The request is retried once after a short wait; if it is still refused, that ticker gets fewer articles.
- **Summer / winter time:** cron schedules are in UTC and are set for CET. Move every cron line 1 hour earlier in late March (CEST) and back in late October.

---

## 🧪 Development & tests

```bash
pip install -r requirements.txt pytest
python -m pytest tests -q
```

- Tests use fake data (no network) plus a trimmed copy of a real iShares workbook that keeps the raw `&` which once broke the parser.
- `tests/conftest.py` enforces this: any Yahoo request (yfinance) during a test fails that test and names the URL, and no test may write `docs/data/health.json`.
- `tests/test_review_dec25.py` covers the rules of the Dec 25 review (exchange-rate fallback, valid JSON, news, calendars, failed e-mails, overlapping runs, dashboard escaping).
- They cover ETF parsing and fallbacks, rating merge/alert logic, 1W / 1M change (weekends, holidays, currency effect, London pence), "what changed this week", consensus change alerts, e-mail addresses never written to the config, the ECB/FOMC date lists and their expiry warning, the HOLDINGS secret and that no share counts / EUR amounts reach public files or logs, the exposure calculation, stale-price detection, asset-kind detection, health alerting, end-to-end runs of `intelligence.py` and `price_digest.py`, and the `shared.py` facade.
- **Adding code:** put it in its own `scripts/pmlib/<module>.py` and import it where needed - do not grow `shared.py`. A test fails if any module exceeds 400 lines.

---

## 🌐 webapp (Next.js)

`webapp/` is a separate Next.js 15 app ("Portfolio Monitor"): a stock list with an investment score, filters, sorting, a detail page per symbol and PDF export (jsPDF). Its API route `/api/stocks` reads `docs/data/fundamentals.json` and `docs/data/snapshot.json` from `raw.githubusercontent.com`. Since these files no longer contain share counts or EUR values, its shares / value fields show 0.

No workflow in this repository builds or deploys it. To run it locally:

```bash
cd webapp
npm install
npm run dev
```

---

## 🔐 Security

- All API keys and SMTP credentials are stored as GitHub Secrets — never committed to the repo.
- **The private part is really encrypted** (AES-256-GCM, key from your password with PBKDF2-SHA256, 600,000 rounds, new salt every run). The password is only in the `DASHBOARD_PASSWORD` secret and in your head: in no file, no log. The browser keeps it until you close the tab or click "Lock again".
- Anyone can download `private.json` and try passwords, so use a long one (at least 14 characters are required; several random words are good) that you use nowhere else. To change it, change the secret and run Price Digest; **older versions of the file in the git history still open with the old password**.
- Without the secret, or with a shorter password, nothing private is published and the health banner says so.
- The repository, GitHub Pages and the Actions logs are public, so `portfolio_config.json`, every file in `docs/data/` and every log line can be read by anyone. They therefore contain **no share counts, no EUR amounts and nothing that shows what is owned**: no weights, tickers sorted alphabetically (also in `portfolio_config.json`), no portfolio change in the log. A test runs the digest with two different sets of holdings and compares every public file and the log. Older commits still contain weights, share counts and EUR values.
- **Share counts live only in the `HOLDINGS` secret** (`{"TICKER": shares, …}`; tickers not listed = watchlist). Workflows read it while they run; when the config is saved, share counts are left out. If the secret is missing or not valid JSON, the share counts are still read from `portfolio_config.json` (nothing breaks) and the data-health banner warns that they are public.
- The e-mails (private) still show shares and EUR values. Older commits in the git history still contain the share counts and EUR values that were stored before.
- The e-mail addresses come only from the `EMAIL_FROM` / `EMAIL_TO` secrets. When a workflow saves `portfolio_config.json`, the e-mail fields are written empty; older commits in the git history still contain the addresses that were stored before.

---

## 💹 Tracked tickers

`portfolio_config.json` lists 27 stocks/other assets and 5 ETFs. A ticker listed in the `HOLDINGS` secret with shares > 0 is a holding; every other ticker is a **watchlist** entry — it is priced, scored and monitored like a holding but adds nothing to the portfolio value.

### Stocks, crypto and commodities (27)

| Ticker | Name | Exchange |
|---|---|---|
| MSFT | Microsoft | NASDAQ |
| GOOG | Alphabet (Google) Class C | NASDAQ |
| NVDA | NVIDIA | NASDAQ |
| AMZN | Amazon | NASDAQ |
| AAPL | Apple | NASDAQ |
| AMD | Advanced Micro Devices | NASDAQ |
| INTC | Intel | NASDAQ |
| MU | Micron Technology | NASDAQ |
| AVGO | Broadcom | NASDAQ |
| MRVL | Marvell Technology | NASDAQ |
| ASML | ASML Holding | NASDAQ |
| ANET | Arista Networks | NYSE |
| ORCL | Oracle | NYSE |
| NOK | Nokia | NYSE |
| ENR.DE | Siemens Energy | XETRA |
| SIE.DE | Siemens | XETRA |
| IFX.DE | Infineon Technologies | XETRA |
| ALV.DE | Allianz | XETRA |
| VH2.DE | Friedrich Vorwerk Group | XETRA |
| AIR.PA | Airbus | Euronext Paris |
| HO.PA | Thales | Euronext Paris |
| SU.PA | Schneider Electric | Euronext Paris |
| SMSN.L | Samsung Electronics GDR | LSE (USD) |
| MILDEF.ST | MilDef Group | Nasdaq Stockholm |
| BTC-USD | Bitcoin | Crypto |
| GC=F | Gold (futures) | COMEX |
| SI=F | Silver (futures) | COMEX |

> BTC-USD, GC=F and SI=F get prices and news only — no fundamentals, ratings, consensus, earnings or dividends.
> ETFs get price, 52W range and (where Yahoo has it) P/E in `fundamentals.py`, but no earnings, dividends or analyst ratings.

### ETFs (5)

| Ticker | Name | Exchange | Holdings Source |
|---|---|---|---|
| SPYY.DE | SPDR MSCI ACWI UCITS ETF | XETRA | SSGA xlsx |
| EUNK.DE | iShares Core MSCI Europe UCITS ETF | XETRA | iShares Excel |
| QDVE.DE | iShares S&P 500 IT Sector UCITS ETF | XETRA | iShares Excel |
| IS3N.DE | iShares Core MSCI EM IMI UCITS ETF | XETRA | iShares Excel |
| SEMI.AS | iShares MSCI Global Semiconductors UCITS ETF | Euronext Amsterdam | iShares Excel |

---

## 🛠 Tech Stack

| Component | Technology |
|---|---|
| Prices, fundamentals, ratings, earnings, dividends | yfinance (free, no key) |
| News | yfinance, Yahoo RSS, Google News RSS, Bing News RSS, Seeking Alpha (free, no key) |
| ETF holdings — iShares products | BlackRock `get-fund-document` Excel endpoint (free, no key) |
| ETF holdings — SPDR products | SSGA daily xlsx (free, no key) |
| Macro event dates (CPI, NFP, HICP) | FRED API (free key — fred.stlouisfed.org) |
| Email delivery | SMTP via AgentMail (`smtp.agentmail.to`, fixed in `pmlib/notify.py`) |
| Hosting | GitHub Pages (free) |
| CI/CD | GitHub Actions (free tier) |
| Language | Python 3.11 + vanilla HTML/JS/CSS for the dashboard; Next.js/TypeScript for `webapp/` |
| Python dependencies | `yfinance`, `requests`, `lxml`, `openpyxl`, `curl_cffi`, `cryptography` (tests: `pytest`) |

---

## ⚙ GitHub Secrets Required

| Secret | Required | Used by | Description |
|---|---|---|---|
| `EMAIL_FROM` | ✅ | Price Digest, Movement & Intelligence, Saturday Summary, Fundamentals (health e-mail only) | SMTP sender address — not stored in the repo |
| `EMAIL_PASSWORD` | ✅ | Price Digest, Movement & Intelligence, Saturday Summary, Fundamentals (health e-mail only) | SMTP app password |
| `EMAIL_TO` | ✅ | Price Digest, Movement & Intelligence, Saturday Summary, Fundamentals (health e-mail only) | Recipient email address — not stored in the repo |
| `DASHBOARD_PASSWORD` | ✅ for the private part | Price Digest, Movement & Intelligence | Password for the private part of the dashboard, at least 14 characters |
| `HOLDINGS` | ✅ | Price Digest, Movement & Intelligence, Saturday Summary | Share counts as JSON, e.g. `{"MSFT": 5, "SPYY.DE": 30}` — never stored in the repo |
| `FRED_API_KEY` | Optional | Fundamentals Update (`macro_calendar.py`) | FRED key — for CPI/NFP/HICP release dates; without it only ECB + FOMC are shown |

---

## 📅 Summer / Winter Time Note

Cron schedules are in UTC. Austria (CET = UTC+1, CEST = UTC+2):

- **Winter (CET)**: UTC cron = local time − 1h (e.g. `07:41 UTC` = `08:41 CET`)
- **Summer (CEST)**: UTC cron = local time − 2h (e.g. `06:41 UTC` = `08:41 CEST`)

The workflows are currently set for **CET (winter)**. Adjust all cron lines by −1h in late March when CEST begins, and revert in late October.
