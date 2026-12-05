from .core import log


def get_morningstar_data(ticker: str, isin: str) -> dict:
    """
    Fetch Morningstar star rating and analyst rating via mstarpy.
    Uses ISIN for reliable lookup across all exchanges.
    Returns dict with star_rating (1-5) and analyst_rating (Gold/Silver/etc)
    """
    if not isin:
        return {}

    try:
        import mstarpy

        # Determine country code from ISIN prefix
        isin_upper  = isin.upper()
        country_map = {
            "US": "us", "DE": "de", "FR": "fr", "GB": "gb",
            "NL": "nl", "SE": "se", "IE": "ie", "CH": "ch",
            "IT": "it", "ES": "es", "BE": "be", "DK": "dk",
            "NO": "no", "FI": "fi", "AT": "at",
        }
        country_code = country_map.get(isin_upper[:2], "us")

        # Try as Fund first (ETFs), then as Stock
        ms_obj  = None
        is_fund = any(ticker.endswith(x) for x in
                      [".DE", ".PA", ".L", ".AS", ".ST", ".MI",
                       ".CO", ".HE", ".OL", ".VI", ".SW", ".MC", ".BR"])

        if is_fund:
            try:
                ms_obj = mstarpy.Funds(term=isin, country=country_code)
            except Exception:
                try:
                    ms_obj = mstarpy.Stock(term=isin, exchange=country_code)
                except Exception:
                    pass
        else:
            try:
                ms_obj = mstarpy.Stock(term=isin, exchange=country_code)
            except Exception:
                try:
                    ms_obj = mstarpy.Funds(term=isin, country=country_code)
                except Exception:
                    pass

        if ms_obj is None:
            return {}

        result = {}

        try:
            sr = ms_obj.starRating()
            if sr:
                result["star_rating"] = int(sr)
        except Exception:
            pass

        try:
            ar = ms_obj.analystRating()
            if ar:
                result["analyst_rating"] = str(ar)
        except Exception:
            pass

        if result:
            log.info("    Morningstar: stars=" + str(result.get("star_rating", "--")) +
                     " rating=" + str(result.get("analyst_rating", "--")))

        return result

    except ImportError:
        log.warning("  mstarpy not installed")
        return {}
    except Exception as e:
        log.warning("  Morningstar fetch failed for " + ticker + ": " + str(e))
        return {}
