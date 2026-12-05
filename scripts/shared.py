"""
shared.py -- backwards-compatible facade.

The code lives in scripts/pmlib/ (one module per concern). Existing scripts keep using
`from shared import ...`; new code should import from pmlib.<module> directly.
"""

import json, os, re, smtplib
from datetime import date, datetime, timedelta
import yfinance as yf

from pmlib.core import (  # noqa: F401
    log,
    ROOT,
    CONFIG_F,
    DATA_DIR,
    ALERTS_F,
    SNAPSHOT_F,
    INTEL_F,
    RATINGS_F,
    DEFAULT_CONFIG,
    load_config,
    save_config,
    load_json,
    save_json,
)
from pmlib.assets import (  # noqa: F401
    _CRYPTO,
    asset_kind,
    has_analyst_coverage,
    etf_tickers_from_config,
)
from pmlib.prices import (  # noqa: F401
    _fx_cache,
    _get_fx_rate,
    to_eur,
    get_stock_data,
)
from pmlib.freshness import (  # noqa: F401
    MAX_AGE_DAYS,
    classify_freshness,
    last_bar_date,
    check_quote,
)
from pmlib.ratings import (  # noqa: F401
    _rec_oldest_to_newest,
    _yahoo_action,
    get_analyst_upgrades,
    _grade_action,
    get_analyst_consensus,
)
from pmlib.ratings_history import (  # noqa: F401
    _DATE_RE,
    rating_key,
    clean_history,
    is_alertable,
    merge_ratings,
    newest_broker_date,
)
from pmlib.morningstar import (  # noqa: F401
    get_morningstar_data,
)
from pmlib.etf_common import (  # noqa: F401
    ISHARES_PRODUCTS,
    ETF_CACHE_F,
    _etf_cache_load,
    _etf_cache_store,
    SSGA_PRODUCTS,
    safe_weight,
    safe_str,
)
from pmlib.etf_spreadsheet import (  # noqa: F401
    _SS_NS,
    _num_str,
    _spreadsheetml_to_csv,
)
from pmlib.etf_ishares import (  # noqa: F401
    HOST,
    API,
    _UA,
    _SKIP_ASSET,
    _get,
    _looks_like_csv,
    download_ishares_table,
    parse_ishares_csv,
    get_ishares_holdings,
)
from pmlib.etf_ssga import (  # noqa: F401
    _weight,
    parse_ssga_rows,
    get_ssga_holdings,
)
from pmlib.etf_yfinance import (  # noqa: F401
    get_yfinance_holdings,
)
from pmlib.etf_holdings import (  # noqa: F401
    _meta,
    get_etf_holdings_with_meta,
    get_etf_holdings,
)
from pmlib.news import (  # noqa: F401
    get_company_news,
    to_finnhub_symbol,
)
from pmlib.events import (  # noqa: F401
    get_earnings_calendar,
    get_dividends,
    get_stock_splits,
)
from pmlib.notify import (  # noqa: F401
    send_email,
    append_alert,
)
from pmlib.health import (  # noqa: F401
    HEALTH_F,
    RATINGS_STALE_DAYS,
    CACHE_STALE_DAYS,
    PERSIST_RUNS,
    _issue,
    snapshot_issues,
    intelligence_issues,
    update_health,
    _notify,
)
from pmlib.html_emails import (  # noqa: F401
    _BASE,
    _TH,
    _td,
    _holding_row,
    _table,
    digest_html,
    movement_html,
    rating_change_html,
    news_digest_html,
)
from pmlib.html_saturday import (  # noqa: F401
    saturday_summary_html,
    next_week_calendar_html,
)
from pmlib.sentiment import (  # noqa: F401
    get_perplexity_sentiment,
    sentiment_html,
)
