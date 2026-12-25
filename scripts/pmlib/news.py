from datetime import date
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from html import unescape
import re
import yfinance as yf
from .assets import asset_kind
from .core import log


def plain_text(raw, limit: int = 200) -> str:
    """HTML snippet -> plain text. Google News puts a link with a very long address in the
    description; cutting that at 200 characters left broken HTML in the e-mails."""
    text = re.sub(r"</?[a-zA-Z][^>]*(>|$)", " ", unescape(str(raw or "")))
    return " ".join(unescape(text).split())[:limit]


def yf_article(item: dict) -> dict:
    """One yfinance news item -> {title, source, url, date, summary}. Newer yfinance versions put
    everything under "content"; the old flat fields are still understood."""
    c = item.get("content") or {}
    if c:
        link = c.get("canonicalUrl") or c.get("clickThroughUrl") or {}
        return {"title": (c.get("title") or "").strip(),
                "source": (c.get("provider") or {}).get("displayName") or "Yahoo Finance",
                "url": link.get("url") or "",
                "date": str(c.get("pubDate") or c.get("displayTime") or "")[:10],
                "summary": plain_text(c.get("summary") or c.get("description"))}
    ts = item.get("providerPublishTime") or item.get("publishedAt") or 0
    try:
        day = datetime.fromtimestamp(int(ts), timezone.utc).strftime("%Y-%m-%d") if ts else ""
    except (TypeError, ValueError, OverflowError, OSError):
        day = ""
    return {"title": (item.get("title") or "").strip(),
            "source": item.get("publisher") or "Yahoo Finance",
            "url": item.get("link") or item.get("url") or "",
            "date": day, "summary": plain_text(item.get("summary"))}


def get_company_news(ticker: str, _ignored: str = "",
                     days_back: int = 1, max_articles: int = 6,
                     holding_name: str = "") -> list:
    """
    Fetch news from multiple free sources in parallel.

    Sources (all no API key required):
      1. yfinance  .news       — Yahoo Finance JSON news, best ticker-specific coverage
      2. Yahoo Finance RSS     — RSS fallback / extra articles
      3. Google News RSS       — broad coverage, good for European names by company name
      4. Bing News RSS         — different index, catches EU/regional press well
      5. Seeking Alpha RSS     — in-depth analysis pieces, US stocks mainly

    Articles are deduplicated by normalised title, interleaved across sources
    so the final list always represents multiple outlets.
    """
    cutoff       = (date.today() - timedelta(days=days_back)).isoformat()
    holding_name = holding_name or ticker.split(".")[0]

    import urllib.request
    import urllib.parse
    import xml.etree.ElementTree as ET
    import threading

    is_european = any(ticker.endswith(x) for x in
                      [".DE", ".PA", ".L", ".AS", ".ST", ".MI", ".BR",
                       ".CO", ".HE", ".OL", ".VI", ".SW", ".MC"])

    # ── helpers ──────────────────────────────────────────────────────────────

    def _norm_title(t: str) -> str:
        """Lowercase + strip punctuation for dedup comparison."""
        return re.sub(r"[^a-z0-9 ]", "", t.lower()).strip()

    def _parse_rss(raw: bytes, default_source: str) -> list:
        try:
            root  = ET.fromstring(raw)
            items = root.findall(".//item")
        except Exception:
            return []
        results = []
        seen    = set()
        for item in items:
            title = (item.findtext("title") or "").strip()
            if not title or title in seen:
                continue
            seen.add(title)
            pub = item.findtext("pubDate") or ""
            d = ""
            for _fmt in ("%a, %d %b %Y %H:%M:%S %Z",
                         "%a, %d %b %Y %H:%M:%S %z",
                         "%a, %d %b %Y"):
                try:
                    d = datetime.strptime(pub.strip(), _fmt).strftime("%Y-%m-%d")
                    break
                except Exception:
                    continue
            if d and d < cutoff:
                continue
            # try <source> tag first, fall back to default
            src_el = item.find("source")
            summary = plain_text(item.findtext("description"))
            source = (src_el.text if src_el is not None and src_el.text else default_source)
            results.append({
                "title":   title,
                "source":  source,
                "url":     item.findtext("link") or "",
                "date":    d,
                "summary": "" if summary.startswith(title[:60]) else summary,   # Google: title again
            })
        return results

    def _fetch_rss(url: str, default_source: str) -> list:
        import time
        import urllib.error
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; portfolio-bot/1.0)"}
        )
        for attempt in (1, 2):
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    raw = resp.read()
                return _parse_rss(raw, default_source)
            except urllib.error.HTTPError as e:
                # 429 = rate limited (seen from Google News): wait once and try again
                if e.code == 429 and attempt == 1:
                    try:
                        wait = min(int(e.headers.get("Retry-After", 3)), 5)
                    except (TypeError, ValueError):
                        wait = 3
                    time.sleep(wait)
                    continue
                log.warning("  " + default_source + " RSS failed for " + ticker + ": " + str(e) +
                            (" (after 1 retry)" if attempt == 2 else ""))
                return []
            except Exception as e:
                log.warning("  " + default_source + " RSS failed for " + ticker + ": " + str(e))
                return []
        return []

    # ── source fetch functions (run in threads) ───────────────────────────────

    results: dict = {k: [] for k in
                     ["yf", "yahoo_rss", "google", "bing", "seekalpha"]}

    # 1. yfinance .news — best ticker-specific, works for EU stocks
    def _fetch_yf_news():
        try:
            t   = yf.Ticker(ticker)
            raw = t.news or []
            for item in raw:
                article = yf_article(item)
                if not article["title"] or (article["date"] and article["date"] < cutoff):
                    continue
                results["yf"].append(article)
        except Exception as e:
            log.warning("  yfinance news failed for " + ticker + ": " + str(e))

    # 2. Yahoo Finance RSS (supplement — sometimes has different articles)
    def _fetch_yahoo_rss():
        url = ("https://feeds.finance.yahoo.com/rss/2.0/headline?s="
               + ticker + "&region=US&lang=en-US")
        results["yahoo_rss"].extend(_fetch_rss(url, "Yahoo Finance"))

    # 3. Google News RSS — uses company name, great for European stocks
    def _fetch_google():
        words = holding_name.split()[:3]
        query = urllib.parse.quote(" ".join(words) + " stock")
        url   = ("https://news.google.com/rss/search?q="
                 + query + "&hl=en-US&gl=US&ceid=US:en")
        results["google"].extend(_fetch_rss(url, "Google News"))

    # 4. Bing News RSS — different corpus, catches European/regional press
    def _fetch_bing():
        # For European stocks use the local company name without "stock"
        # suffix — Bing indexes more regional language sources
        words = holding_name.split()[:3]
        query = urllib.parse.quote(" ".join(words) + (" stock" if not is_european else ""))
        url   = ("https://www.bing.com/news/search?q=" + query
                 + "&format=RSS&mkt=en-US")
        results["bing"].extend(_fetch_rss(url, "Bing News"))

    # 5. Seeking Alpha RSS — in-depth articles, mainly US but valuable
    def _fetch_seekalpha():
        if is_european:
            return   # SA has very limited EU stock coverage
        if asset_kind(ticker) != "stock":
            return   # no SA feed for futures (GC=F), crypto (BTC-USD), indices

        base_ticker = ticker.split(".")[0]
        url  = ("https://seekingalpha.com/api/sa/combined/"
                + base_ticker.upper() + ".xml")
        items = _fetch_rss(url, "Seeking Alpha")
        results["seekalpha"].extend(items)

    threads = [
        threading.Thread(target=_fetch_yf_news),
        threading.Thread(target=_fetch_yahoo_rss),
        threading.Thread(target=_fetch_google),
        threading.Thread(target=_fetch_bing),
        threading.Thread(target=_fetch_seekalpha),
    ]
    for t_ in threads:
        t_.start()
    for t_ in threads:
        t_.join(timeout=30)      # room for one 429 retry (up to 10 s + 5 s wait + 10 s)

    # ── merge: interleave across sources, dedup by normalised title ───────────
    # Priority order: yfinance news first (most relevant), then others
    source_order = ["yf", "google", "bing", "yahoo_rss", "seekalpha"]
    seen_norm  = set()
    merged     = []
    indices    = {k: 0 for k in source_order}

    while len(merged) < max_articles * 3:   # fetch more, trim at end
        added = False
        for src in source_order:
            pool = results[src]
            i    = indices[src]
            if i < len(pool):
                article = pool[i]
                indices[src] += 1
                norm = _norm_title(article["title"])
                if norm and norm not in seen_norm:
                    seen_norm.add(norm)
                    merged.append(article)
                    added = True
        if not added:
            break

    merged.sort(key=lambda x: x.get("date", ""), reverse=True)
    return merged[:max_articles]

