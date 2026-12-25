# Portfolio-Manager — handoff for Claude Code

Read this whole file before doing anything. It summarises the sessions of 5–6 Dec and 13 Dec 2026 in
which the project was reviewed, fixed and extended. **This file contains no private data** (no
share counts, position values, e-mail addresses or passwords) and is safe to keep in the public repo.

---

## 1. How the owner wants to work (most important)

1. **If anything is unclear, ask first.** Don't guess, don't start building.
2. **Show a preview / plan for approval before building anything new** (mockup, layout or
   step list), then wait for a "yes". Bug fixes found along the way: say so clearly in the reply.
3. **Never hand over code changes without running the full test suite and fixing every failure.**
   Also check that the new tests actually fail when the feature is broken (see §7: mutation check).
4. Suggestions must be based on the real code and data (read first), not generic advice.
   When a fact comes from somewhere else (e.g. an old handoff), verify it — this handoff once
   said "SPYY has no sector data", which was wrong.
5. The owner wants **facts presented clearly to make their own decisions** — no buy/sell
   recommendations, no "business" ideas. When asked "does X make sense?", give the numbers.
6. **Free only:** no paid APIs or services.
7. **Delivery: one zip with the repo's folder structure**, cumulative since the original `main`,
   plus `FILES_TO_DELETE.txt`. Verify each zip by applying it to a clean copy of `main` and
   running the tests. Pushing from Claude Code failed: the session had no push access to
   `ionson121977/Portfolio-Manager` (the Claude GitHub App must be installed on the repo with
   write access, via https://claude.ai/connect-github). If the owner says access is fixed, try
   `add_repo` again; otherwise keep delivering zips.
8. Keep replies concise and in English.

---

## 2. Project in one paragraph

Python scripts run as scheduled GitHub Actions jobs, fetch data (yfinance, iShares/SSGA holdings
files, news RSS feeds, FRED), write JSON to `docs/data/`, and a static dashboard
(`docs/index.html`, vanilla JS) is served by GitHub Pages:
https://ionson121977.github.io/Portfolio-Manager/ . E-mails go out via SMTP. Library code lives
in `scripts/pmlib/` (one module per concern, max 400 lines per module — a test enforces this);
`scripts/shared.py` is only a facade. **The repo, GitHub Pages and the Actions logs are public.**
Owner's time zone: Europe/Vienna. Portfolio: 27 stocks/other + 5 ETFs in `portfolio_config.json` (SXRV.DE removed 13 Dec);
only ~10 are real positions (share counts only in the `HOLDINGS` secret), the rest is an
intentional **watchlist** (shares = 0).

Workflows: `price_digest.yml` (morning digest, cron `03 5` UTC Mon–Fri), `movement_check.yml`
(6×/day: price_digest in movement mode + intelligence.py), `fundamentals.yml` (6×/day:
fundamentals + market_sentiment + macro_calendar), `saturday_summary.yml` (Sat 10:02 CET),
`deploy.yml`, `tests.yml`.

---

## 3. Status — VERIFY FIRST

Delivered last: **`Portfolio-Manager-changes-v20.zip`** (only the files changed since v16, contains v17 – v19; needs v16 applied first). Before that: **`Portfolio-Manager-changes-v15.zip`** (sentiment rebuild, currency effect, test guard; cumulative
since the uploaded `main` of 13 Dec = v11: contains v12–v14 too; nothing to delete). Before that v14 (30 holdings
per ETF + SXRV.DE removed), v13 (revenue fix), v12 (earnings alerts). Before that `Portfolio-Manager-changes-v12.zip`
(earnings alerts, 8 files, on top of v11). v11 was confirmed applied on 13 Dec (204 passed on the uploaded `main`). Before that:
**`Portfolio-Manager-changes-v11.zip`** (4 files, on top of v10). Before that: **`Portfolio-Manager-changes-v10.zip`** (cumulative since the original `main`:
everything of v5 is assumed applied; v10 = 30 changed/new files + 2 to delete;
**193 tests passed** on a clean copy of `main` + v10). v6–v9 were intermediate zips; v10 contains
them all. **It is not known whether the owner has applied v10.** Check in the repo:

- [ ] v10 applied? Quick checks: `scripts/pmlib/scores.py`, `etf_breakdown.py`, `etf_geo.py`
      exist; `tests/fixtures/` has `ishares_eunk.xls`, `ishares_qdve.xls`, `ssga_spyy.xlsx`,
      `fundamentals_sample.json`; `docs/index.html` contains no `function calcScore`.
- [ ] Deleted: `docs/data/week_open.json`, `scripts/pmlib/pmlib_README.md`.
- [ ] `python -m pytest tests -q` → expected **371 passed** with v20, 353 with v19, 314 with v16, 261 with v15, 239 with v14, 231 with v13 (222 with v12, 204 with v11, 193 with v10 only).
- [ ] v13, after the next Fundamentals run: Market Intelligence → Revenue vs Net Income shows bars again
      (tooltip "gross profit + cost of revenue"); stocks without those rows (probably ALV.DE) say
      "Revenue not available from Yahoo". If NO stock has revenue, the health banner says so.
- [ ] v12, after the first runs: `fundamentals.json` stock rows have `next_earnings`; the Actions log of
      price_digest / movement runs says "asked Yahoo directly for 0 stock(s)" (or only a few). If it
      lists every stock, Yahoo's info has no earnings timestamp fields → the old per-stock check is used
      (nothing lost, just no speed-up). `docs/data/earnings_alerted.json` appears after the first alert.
- [ ] After the first runs on GitHub:
  - Stock Scores tab: scores present (before the first Fundamentals run it says "Scores appear
    after the next Fundamentals run"); Momentum filled (needs `chg_6m_pct` / `chg_12m_pct`);
    ⚠ on SMSN.L and ASML (currency mismatch); INTC shows "P/E Ratio (forward)".
  - Exposure tab: sector / currency / country / region / market tables; note says QDVE is
    "United States by a fixed rule"; no "(no breakdown)" lines unless a download failed.
  - Actions log: search for **"not in the map, kept as-is"** — a sector or country name the
    mapping does not know yet (add it to `etf_breakdown.py` / `etf_geo.py`).
  - `docs/data/etf_holdings_cache.json` entries get a `breakdown` (old entries have none until
    the next successful download); SPYY.DE now appears in it too.
  - Saturday e-mail: "Top Movers This Week" with columns 1W Ago / Now / 1W Chg.
  - Stock Scores "Div Yield" shows e.g. 0.87 % for MSFT (was 87 %).
- [ ] From v5 (owner must check, names only): GitHub Secrets `EMAIL_FROM`, `EMAIL_PASSWORD`,
      `EMAIL_TO`, `HOLDINGS`, optional `FRED_API_KEY`. In the 6 Dec data there was no
      "HOLDINGS secret is not set" warning, so `HOLDINGS` appears to be set.

---

## 4. What was changed

### v5 (first session, applied by the owner — confirmed 6 Dec)
Removed AI weekly brief, Perplexity sentiment, Morningstar, Finnhub leftovers. Fixed 52W in EUR,
London pence, ETF 404 spam, Saturday calendar passes, Google News 429, rounding, e-mail addresses
written to the config, ECB/FOMC 2027 dates. Added consensus change alerts, 1W/1M change in EUR,
"What changed this week", Option A privacy (`HOLDINGS` secret, public files with % only,
Exposure tab). Details: git history / earlier handoff.

### v6
- **Privacy fix:** `docs/data/week_open.json` (written on Mon 30 Nov, before v5) still contained
  share counts, EUR values and the total → cleaned, then deleted (see Q1).
- **Q1 – Saturday "Top Movers" by 1W:** `build_week_movements(snapshot)` in
  `saturday_summary.py` uses `chg_1w_pct` (price 1W ago = price / (1 + chg)); stale/error rows
  skipped; columns 1W Ago / Now / 1W Chg. `week_open.json` and the Monday save in
  `price_digest.py` removed (nothing else used it). `docs/email_preview.html` headers updated.
- **Q2 – Sector / currency look-through for ETFs:** new `pmlib/etf_breakdown.py`: split of the
  **whole** fund from every holding (not only the top 25); cash / FX / futures → "Cash & other"
  (net-negative bucket dropped); scaled to 100. iShares sector names (German "IT",
  "Gesundheitsversorgung", … and English GICS) mapped to Yahoo's names; unknown labels kept + logged.
  Validated: EUNK split from 379 holdings matches iShares' own "Portfolioallokation" within
  ±0.03 points. Breakdown travels via `holdings_meta["breakdown"]` → `price_digest` moves it to
  the ETF row → `exposure.py`; stored in the holdings cache.

### v7
- **SPYY (SSGA) fully split:** the SSGA xlsx has sector, currency and "Trade Country Name" for
  all ~2,229 holdings (`etf_ssga.ssga_breakdown`, same `breakdown_rows` with SSGA's percent
  weights). "Unassigned" sector → "Other". Lines rounding to 0.00 are dropped.
- **Country / region / market:** new `pmlib/etf_geo.py`. Countries: direct stocks = Yahoo
  `country` (HQ); SPYY = every holding; iShares = top countries from the workbook's
  "Portfolioallokation" tab (issuer's seat) + "ETF other countries". German names mapped to
  Yahoo's English names. Regions (continents) and MSCI market (Developed / Emerging with regions
  under each; Russia "Not classified"). MSCI list checked against the **2026 Market
  Classification Review (23 Jun 2026)**: Korea stays EM; **Greece moves to Developed with the
  May 2027 index review → change one line in `etf_geo.py` then.**
- `etf_spreadsheet.py` split into `spreadsheetml_sheets()` + `holdings_csv()` (one parse, all tabs);
  `etf_ishares.download_ishares()` returns (CSV, countries).
- Exposure tab: tables by sector, currency, country, region, market (owner chose: both region
  views, country kept next to region). Owner's real EUNK / SPYY files added as test fixtures
  (EUNK trimmed to the two tabs used).

### v8
- **SPYY fallback:** each successful SSGA download is cached (`_etf_cache_store`), used when the
  download fails (`source: "ssga-cache"`, dashboard label "SSGA (cached copy)").
- **Health check** (`health.py`) now covers SPYY too: fallback to yfinance, or cache > 14 days.
- **QDVE:** its iShares file has no country block (only sub-industries). Owner chose a **fixed
  rule**: `FIXED_COUNTRY = {"QDVE.DE": "United States"}` in `etf_geo.py`, used only when the
  provider gives no countries; dashboard says it is a fixed rule. Facts behind it: SSGA lists all
  QDVE holdings it also holds (99.3 % of QDVE) as United States; by legal seat Accenture,
  Seagate, TE (Ireland) and NXP (Netherlands) differ ≈ 1.9 % of QDVE. QDVE file added as fixture.

### v9 — stock score rebuilt (owner: "I'm not confident with the scores")
Verified by running the old browser `calcScore` on the real data. Findings and fixes:
- **A. Bug:** Yahoo's `debtToEquity` is a percentage (28.5 = 0.285); code treated it as a ratio
  → 23 of 24 stocks got 0/15 debt points. Now divided by 100.
- **B. Plausibility guard:** FCF yield outside ±50 %, P/S < 0.05, P/B outside 0.05–200,
  P/E between 0 and 1 → left out, flagged ⚠ (SMSN.L FCF yield 38,473 %, ASML P/B 1,136).
  Also ⚠ when Yahoo's `currency` ≠ `financialCurrency` (new field), e.g. SMSN.L USD vs KRW.
- **C. Missing ≠ 0:** missing values are left out; coverage "n of m metrics" shown; a pillar
  needs ≥ 50 % of its applicable weight, the total needs 2 of 3 pillars (weights rescaled).
- **D.** ETFs removed from the score table (owner's choice).
- **E.** "Financial Services": debt/equity, current ratio, gross margin = n/a.
- **F. Momentum** = 12M change 50 pts + 6M change 30 pts (EUR, `performance.get_long_changes`,
  2-year daily closes, that day's FX) + 52W position 20 pts. Analyst upside **shown only**
  (owner's choice). Quick ratio shown only.
- **G.** Score computed in Python, `scripts/pmlib/scores.py`, by `fundamentals.py` for stocks
  only (`data["score"]`); dashboard only displays it (breakdown shows each metric's points /
  status: ok, missing, implausible, n/a, info). Bands/weights otherwise unchanged; they are the
  project's own choices, not a published model (the code comment's research citations do not
  define them).
- **Also fixed:** "Div Yield" column — Yahoo's `dividendYield` is already a percentage, the
  dashboard multiplied by 100 (MSFT showed 87 %). README's score section rewritten (it listed
  beta / analyst upside as inputs and claimed a QVM column on the main dashboard).
- Duplicate `scripts/pmlib/pmlib_README.md` deleted (owner approved).
- Real Yahoo rows of 6 Dec frozen in `tests/fixtures/fundamentals_sample.json`.

### v10
- Forward P/E labelled: `fundamentals.py` stores `pe_source` ("trailing" / "forward" / "");
  breakdown shows "P/E Ratio (forward)" + note. Relevant for loss-makers (Yahoo has no trailing
  P/E then; e.g. INTC margin −20 %, forward P/E 32.7 → 10/30 pts).

### v11 (only the 4 files changed since v10; owner treats v10 as committed)
- **VSTOXX removed (option a2):** Yahoo returns "not found" for `V2TX.DE`, `OVS.EX` and `^V2TX`.
  `market_sentiment.py` now uses VIX 20 %, EUR/USD 15 %, Euro Stoxx 50 25 %, DAX 15 %.
- **Missing indicator ≠ neutral:** it is left out and the other weights are rescaled
  (`weight_pct` per component); `missing`, `used`, `of` in the JSON and logged as a warning.
  Fewer than 3 of 4 → score `None`, "Not available". Bands unchanged. 6 Dec data: 52 → 53.
- **Dashboard:** the banner read `vix.value` (the file stores `price`), so VIX always showed "—";
  fixed. Advice sentences ("consider position sizing", "defensive positioning may be prudent",
  "may outperform") replaced by one line of facts (`sentimentFacts()`), also used on the Market tab.
  VSTOXX card and banner item removed. Option a1 (STOXX's own `h_v2tx.txt` file) was not tried:
  stoxx.com is blocked from the sandbox; the owner would have to check the URL in a browser.
- Tests: `tests/test_market_sentiment.py` (11 tests; the JS fact line runs in node, skipped if node
  is missing). Mutation check 13/13 caught. **204 passed.**

### v12 (13 Dec) — earnings alerts (open question 1, owner: yes; also in movement runs; keep 2 days)
- `pmlib/earnings_alerts.py` (new): the date comes from `fundamentals.json` → `next_earnings`, which
  `fundamentals.py` takes from Yahoo's company info it loads anyway (`earningsTimestampStart` /
  `earningsTimestamp` / `earningsCallTimestampStart`, earliest date ≥ today, in the exchange's time zone;
  `isEarningsDateEstimate`). Field names could not be checked live (Yahoo blocked in the sandbox).
  Estimates from `weekly_report.json` (same report = ±7 days). Yahoo asked directly only when the row has
  no usable date (field missing / none / past / file older than 96 h).
- Runs in the morning digest **and the 6 movement runs**; window today … today+2.
- **Once per report:** `docs/data/earnings_alerted.json` (ticker → date). Date within 30 days of the
  alerted one = moved → one more e-mail "date moved from …". E-mail failure → retried next run;
  e-mail switched off → logged once.
- **Bug fixed:** estimates were always shown with "$" (ALV.DE, SIE.DE are EUR). Now the stock's currency,
  or "currency not certain" when trading ≠ reporting currency (ASML USD/EUR, SMSN.L).
- Before: same report alerted up to 3 mornings + every manual re-run (ALV.DE 7× for 12 Nov).
- Tests: `tests/test_earnings_alerts.py` (18); `test_option_a_privacy.py` stubs the earnings check.
  Mutation check 23/23 caught. README + `pmlib/README.md` updated (also removed the stale "Monday
  week-open snapshot" from the workflow table).

### v13 (13 Dec) — empty revenue bars
- Cause: Yahoo returns no values for `TotalRevenue` since early Dec 2026 (yfinance issue #3095, 8 Dec,
  yfinance 1.8.0); `OperatingRevenue`, `GrossProfit`, `CostOfRevenue` still come. 12 Dec data: revenue
  None in all 88 quarters, net income filled. (#3083: `Diluted EPS` gone too — not used here.)
- `fundamentals.quarter_revenue`: Total Revenue → Gross Profit + Cost Of Revenue (identical by
  definition; sum must be > 0) → none. **Owner: leave out Operating Revenue** (not total revenue for
  insurers etc.). Each quarter stores `revenue_source` (`total_revenue` / `gross_profit+cost_of_revenue` / "").
- Dashboard: no revenue → "Revenue not available from Yahoo", no stub bars; tooltip names the source.
- Health: `fundamentals_issues` → `revenue-missing` when no stock has any revenue (new scope
  "fundamentals", reported by `fundamentals.py`).
- Tests: `tests/test_revenue_trend.py` (9, JS part in node). `conftest.py`: autouse fixture points
  `health.HEALTH_F` to a temp file (a test run had written the real `health.json` once `fundamentals.main`
  reported to health). Mutation check 14/14 (+ v12 23/23 re-run).

### v14 (13 Dec) — 30 holdings per ETF, SXRV.DE removed
- `etf_common.ETF_TOP_N = 30` is the default of every holdings getter (iShares, SSGA, yfinance (Yahoo
  gives ≤ 10 anyway), cache fallback). ETF Holdings tab and companies "via ETFs" use 30. The cache keeps
  25 until the next successful download. Exposure company table: `TOP_COMPANIES = 30` (unchanged,
  separate setting).
- Effect measured on the fixtures: holdings 26–30 = SPYY +2.0, EUNK +4.3, SEMI +2.4, QDVE +2.4 points of
  each fund → ≈ 1.7 points of the portfolio move from "rest of the ETFs" to named companies.
- SXRV.DE removed (owner no longer follows it; it had no weight = watchlist): config (+ last / morning
  prices), `ISHARES_PRODUCTS` (comment says how to re-add), cache entry, README. snapshot / fundamentals /
  intelligence drop it on their next runs; alerts history kept. If it is in the `HOLDINGS` secret it is
  ignored with a log warning.
- Texts: "top 25" → "top 30" (dashboard, README, docstrings); README said providers publish only the top
  25 (wrong: the files list every holding) and "40 stocks/other assets and 6 ETFs" (it is 27 + 5).
- Tests: `tests/test_etf_top30.py` (8); 7 existing asserts 25 → 30. Mutation check 11/11 caught (+1
  harmless control not caught); v12 23/23 and v13 14/14 re-run.

### v15 (15 Dec) — sentiment rebuild (S1–S8), currency effect, test guard
- **Composite sentiment** (`market_sentiment.py`), owner's choices: SOX (not Nasdaq-100), DAX (not Euro
  Stoxx 50), EUR/USD kept as 50-day trend, fixed weights: VIX 15, VIX÷VIX3M 10, HY spread (FRED
  `BAMLH0A0HYM2`) 15, S&P 500 25, SOX 10, DAX 15, EUR/USD 10 (= 100 %). Bands for the new ones are the
  project's own choice (README table). MA50 needs 50 closes (6 months fetched). ≥ 5 of 7 indicators.
  FRED: API with `FRED_API_KEY` (now passed to the sentiment step in `fundamentals.yml`), else public
  CSV; value older than 10 days = missing; key never logged. Not verifiable from the sandbox: Yahoo
  `^VIX3M`, `^SOX`, `^GSPC` and FRED — check the first Fundamentals log ("left out of the score: …").
- History: `docs/data/market_sentiment_history.json` (one value per Vienna day, last run wins, 400 days);
  Market tab shows a 30-day line (inline SVG). Starts with v15 (older scores used other inputs).
- Facts found before: weights summed to 0.75 (real weights were 26.7/20/33.3/20, README said 20/15/25/15);
  EUR/USD one-day change was almost always 50; Euro Stoxx 50 + DAX = 53 % of the score, no US / tech trend.
- **Currency effect:** `performance.compute_changes` adds `local_1w/1m_pct` (trading currency) and
  `fx_1w/1m_pct`; (1+chg) = (1+local)(1+fx). ETFs: `pmlib/fx_effect.py` estimates fx from the
  holdings' currency split (currencies ≥ 0.5 % of the fund, EUR = 0, cash/small = 0; `fx_coverage_pct`).
  Portfolio: `public_data.portfolio_fx_split` → `portfolio.w1_split / m1_split`. Dashboard: tooltip
  on 1W/1M cells + line under the portfolio change. Extra Yahoo FX downloads per digest/movement run:
  one per currency (~30, cached per run).
- **Test guard:** `tests/conftest.py` fails any test that makes a yfinance request (names the URL). The
  old leak was `test_snapshot_marks_stale_quotes_and_keeps_etf_source` (17 requests, now stubbed); the
  guard also caught a new one during v15 work (`test_snapshot_row_gets_the_breakdown_not_the_meta`).
- Tests: `test_market_sentiment.py` rewritten (20), `test_currency_effect.py` (13). Mutation check
  28/29 caught (the miss was an equivalent mutation; its rule is covered by another case).

### v16 (25 Dec) — full review: bug fixes (no new features)
- **Prices:** `prices.fetch_quote` is shared by snapshot and fundamentals (was copied twice). NaN is no price.
  No live FX rate → rate of the last snapshot (`fx_rates` in `snapshot.json`) + health issue; none → error.
  Before: fixed rates from the code (USD 0.925) or **1.0** for unlisted currencies. Yahoo's
  recommendation "none" was shown as "hold".
- **`Ticker.fast_info` is deprecated by yfinance** (log of 25 Dec 19:14 UTC): no longer used. Price, previous close and
  FX rates come from `history()` daily closes (`auto_adjust=False`), else from `info`. Currency: history metadata, `info`,
  then the exchange suffix.
- **Files:** `save_json` always writes valid JSON, in one step.
- **Workflows:** `scripts/commit_data.sh` replaces `git push` (a run overtaken by another one lost its data).
- **E-mail:** 3 attempts; health and 52W alerts count as sent only when the mail went out. The Fundamentals step had
  no mail secrets, so its health e-mail could never be sent but was marked as sent. 52W alert not repeated at
  an unchanged price (holiday).
- **News:** yfinance's new format (`content`) is read; summaries are plain text (62 of 178 were cut-off HTML).
  Outside text is escaped in e-mails and dashboard (`esc`, `safeUrl`).
- **Calendars:** annual `forwardEps` was used as the quarter's EPS estimate; quarter label = quarter reported on;
  pay date before the ex-date dropped; "$" only for USD. ECB times 14:15 / 14:45 (were 1 h early). FOMC 27 Oct
  2027 = strategy meeting without a decision (Fed, 12 Nov 2026). FRED CPI / NFP / HICP: no dates on 25 Dec although
  the key works → open-ended request, FRED's error text is logged, health issue if still empty (**not tested live**).
- **Dashboard:** week labels were one day early in Vienna; filter value 0 works; missing P/E etc. sort last; files
  load in parallel; gifts / awards no longer red in the insider table.
- **Tests:** `tests/test_review_dec25.py`. `test_snapshot_etf_rows_get_the_estimate` used fixed dates and
  failed from late Dec on.
- **Deleted:** `docs/data/ratings_history.json` (nothing reads it).
- Movement baseline: decided in v19.

### v17 + v18 (25 Dec) — owner chose A, D, F + score fixes 1–3
- **A** Portfolio vs world index (`public_data.BENCHMARK` = SPYY.DE, `portfolio.benchmark`).
- **D** Day change in EUR: `performance.day_change` (`chg_day_pct`, `fx_day_pct`; FX move since the previous close), in snapshot
  and fundamentals; `change_pct` stays in the trading currency (e-mails, stale check).
- **F** ETF overlap: `pmlib/etf_overlap.py`, `snapshot.etf_overlap`; full lists only in memory.
- **Score validated first:** arithmetic right; P/E = price / EPS for 22 of 24 (INTC forward P/E, SMSN.L wrong); inputs ±5 % move most
  scores 0–4 points; quality saturates (mean 76), value is low for nearly all (mean 30). No evidence of predictive power (no history).
- **Score fixes:** (1) `contradiction()` → no score; (2) `fetch_margin_history` (average margin of 3–5 years in margin and P/E);
  (3) groups High / Middle / Low instead of a ranked number. Same group → sorted by ticker.
- **Check after the first Fundamentals run:** the log line says "average margin: n years" per stock. If it says "not available" for all,
  Yahoo has no yearly statements and fix 2 has no effect (could not be checked from the sandbox).
- **Public weights and exposure rounded to 1 decimal** (`public_data.WEIGHT_DECIMALS`; owner: yes): with 2 decimals the whole share counts
  could be worked out from the public prices.
- **Configure tab removed** (owner's choice): tickers are changed in `portfolio_config.json`.
- Tests: `tests/test_v17_features.py`.

### v19 (25 Dec) — movement alerts vs the previous close (owner's choice)
- Why: the digest set the baseline, but its first run of the day came after 08:00 UTC (EU open) on 29 of 32 weekdays and after 14:30 UTC
  (US open) on 14, so moves at the open never alerted.
- `check_movements`: move = `chg_day_pct` (EUR incl. currency, else `change_pct`). `last_closes` in the config marks a new trading day
  (then nothing counts as already alerted). The digest no longer writes `last_prices`. `morning_prices` is removed on the next run.
- Expect more alerts than before; a move can already be in the digest.

### v20 (25 Dec) — ownership hidden, new look, more charts (owner accepted "proposal 2")
- **Owner's rule: an outsider must not see what is owned.** Never put owned tickers, weights or the portfolio's change into a public file, log line
  or document. `test_public_files_and_log_are_the_same_whatever_is_owned` guards this.
- `pmlib/private_file.py` → `docs/data/private.json`, AES-256-GCM, secret `DASHBOARD_PASSWORD` (>= 14 characters), decrypted in the browser
  (`decryptPrivate`). `public_data.split_private` separates it. Old login screen (password in the source) removed.
- Everything is sorted by ticker (`core._sort_tickers`, also when the config is saved); e-mails list owned positions first (`own_first`).
- HOLDINGS log messages name no ticker and no value.
- Dashboard: same tabs, system font, text >= 12 px, Vienna time, tables scroll sideways on the phone; charts: day change of all tickers, 52-week range,
  1-month bar, bars in the Exposure tables. A first proposal (own holdings first, separate watchlist) was rejected.

**New / changed test files (v6–v10):** `test_top_movers_1w.py`, `test_etf_breakdown.py`,
`test_country_region.py`, `test_scores.py`; updated `test_option_a_privacy.py`,
`test_period_and_weekly.py`, `test_health.py`.

---

## 5. Open questions / decisions

**Answered this session:** Q1 switch movers to 1W + delete `week_open.json` (done);
Q2 ETF sector/currency look-through (done, extended to country/region/market);
**Q5 git history cleaning: owner said "don't do it"** — do not propose again.

**Still open (not yet discussed again):**
1. ~~Earnings alert speed~~ → done in v12.
2. **Morning digest time:** cron `03 5` UTC = **06:03 CET**, but the workflow comment says 08:03 (the
   README says 06:03). Also `fundamentals.yml`: 3 comments are 1 h off (say 08:16 / 10:05 / 12:04, run
   07:16 / 09:05 / 11:04 CET). Which is intended?
3. Remaining options from the "information to read" list: (2) profit/loss per position (needs
   purchase price/date, must stay private); (3) context in movement alerts (market/index move +
   headlines); (4) watchlist table with the owner's own price levels.
4. SMSN.L: after removing impossible values, its remaining Yahoo values (P/E 2.2, P/B 0.7,
   revenue growth +127 %) are inside the plausible ranges and give it the top score, with ⚠.
   Could not be checked live (Yahoo blocked in the cloud sandbox). Just facts so far — nothing asked.
5. Found 13 Dec, not yet decided: (a) ~~empty revenue bars~~ → done in v13; (b) ~~fewer movement alerts~~ declined; was: 333 movement alerts in ~5
   weeks, 26 on 4 Dec, one 3 % threshold for all; (c) ~~test making Yahoo connections~~ → fixed + guard in v15; (d) leftovers:
   "Finnhub" in `docs/email_preview.html`, `finnhub` config block (holds news settings), dashboard
   `api_key` field; (e) `datetime.utcnow()` deprecated (14 warnings), e-mails show UTC; (f) ~~daily score history~~ declined.
6. Finnhub free tier (13 Dec, third-party sources only, finnhub.io blocked in the sandbox): mostly US
   coverage, personal use, 60 calls/min; candles, upgrades/downgrades, price targets premium. Owner asked
   for options only; nothing decided.

**Declined by the owner (don't propose again):** automatic summer/winter-time cron handling,
pinning dependency versions, investigating the SMSN.L quote, "business"/product ideas,
cleaning the git history; (15 Dec) daily stock-score history, profit/loss per position, index move /
headline in movement alerts, own price levels for the watchlist, fewer movement alerts / per-symbol
thresholds. Schedule comments vs run times: "not yet" (may come back).
**Kept on purpose:** `webapp/` (Next.js, not deployed by any workflow; shows 0 for shares/value;
it has its own score code that was not changed).

---

## 6. Known limitations (facts, checked Dec 2026)

- Yahoo broker up/downgrade feed stale since 2026-11-12 (health check reports it). Free
  alternatives checked: Finnhub upgrade/downgrade = premium only; FMP free plan = fixed ~87
  symbols. None added.
- GitHub Pages on a free account requires a public repo; private Pages needs Enterprise Cloud.
- Companies "via ETFs" use each ETF's top 30 only (a minimum; `ETF_TOP_N`). Sector / currency use all
  holdings; iShares countries only the top countries (rest "ETF other countries", ≈ 0.7 % of the
  portfolio on 6 Dec); QDVE country is a fixed rule.
- Country definitions differ by source: Yahoo = HQ, iShares = issuer's seat, SSGA = trade country.
- iShares and SSGA give the trading currency per holding (TSMC → TWD), not the reporting currency.
- Cosmetic: exposure row "Taiwan Semiconductor Manufacturing Co. L" (SSGA name cut off).
- Cron times are UTC and set for CET (winter); manual change needed in late March / October.
- The private part is encrypted since v20; older commits still contain weights in clear.
- The cloud sandbox used for these sessions could not reach Yahoo or iShares (proxy 403), so
  live values could not be re-checked there; the owner's uploaded files were used instead.

---

## 7. How changes were verified (repeat this)

- Full suite: `pip install -r requirements.txt pytest`, `python -m pytest tests -q`.
- **Mutation check:** for each new rule, temporarily break the code (one small text replacement
  per case), run the tests, confirm at least one fails, restore. Every case in v6–v10 was caught
  (Q1/Q2 12, v7 18, v8 10, v9 18, v10 4). Mutations that slipped through led to new tests.
- Tests must not touch `docs/data/` (one test once wrote to the real ETF cache — fixed with the
  `cache` fixture) and must not call Yahoo (stub `get_long_changes`, `_download_rows`, `_get`).
- Dashboard: served `docs/` locally with test data and rendered the tab with headless Chromium
  (Playwright), checking for JS errors.
- Zip: applied to a clean copy of the uploaded `main`, deleted the listed files, ran the suite.
