"""Market data from Yahoo Finance via yfinance.

Indian listings use the .NS (NSE) or .BO (BSE) suffix, e.g. TCS.NS.

Yahoo limits requests from shared cloud servers such as Render, so every call
here retries a rate-limited request a couple of times, keeps good company data
for hours, and keeps failures only briefly so the next visit tries again.
"""

import logging
import re
import time

import pandas as pd
import yfinance as yf
from yfinance.exceptions import YFRateLimitError

from config import CACHE_TTL_SECONDS, FAILURE_TTL_SECONDS, INFO_TTL_SECONDS

logger = logging.getLogger(__name__)
TICKER_PATTERN = re.compile(r"^[A-Z0-9&\-]{1,15}(\.(NS|BO))?$")
RETRY_DELAYS_SECONDS = (1.5, 4.0)
_cache: dict[tuple, tuple[float, float, object]] = {}


class InvalidTicker(ValueError):
    pass


class MarketDataBusy(RuntimeError):
    """Yahoo is rate-limiting this server; the caller should try again shortly."""


def normalise_ticker(raw: str) -> str:
    ticker = raw.strip().upper()
    if not TICKER_PATTERN.match(ticker):
        raise InvalidTicker(f"Invalid ticker: {raw!r}")
    # Default to NSE for bare symbols so "TCS" means TCS.NS.
    return ticker if "." in ticker else f"{ticker}.NS"


def _cached(key: tuple, loader, ttl: float = CACHE_TTL_SECONDS, is_good=bool):
    """Cache loader() under key. Results that fail is_good are kept only briefly."""
    now = time.time()
    hit = _cache.get(key)
    if hit and now - hit[0] < hit[1]:
        return hit[2]
    value = loader()
    _cache[key] = (now, ttl if is_good(value) else FAILURE_TTL_SECONDS, value)
    return value


def clear_cache() -> None:
    _cache.clear()


def _with_retry(call, sleep=time.sleep):
    """Run call(), retrying when Yahoo answers 'Too Many Requests'."""
    for delay in RETRY_DELAYS_SECONDS:
        try:
            return call()
        except YFRateLimitError:
            logger.warning("Yahoo rate limit hit; retrying in %.1fs", delay)
            sleep(delay)
    return call()


def get_history(ticker: str, period: str = "1y", interval: str = "1d") -> pd.DataFrame:
    def load():
        try:
            return _with_retry(
                lambda: yf.Ticker(ticker).history(period=period, interval=interval, auto_adjust=True)
            )
        except YFRateLimitError as exc:
            raise MarketDataBusy("Yahoo Finance is busy. Please try again in a minute.") from exc

    return _cached(("history", ticker, period, interval), load, is_good=lambda df: not df.empty)


def _info_has_numbers(info: dict) -> bool:
    return any(info.get(key) is not None for key in ("marketCap", "trailingPE", "trailingEps"))


def _fallback_info(ticker: str) -> dict:
    """Fill the main numbers from Yahoo endpoints that need no session crumb.

    The full company profile needs a crumb, which Yahoo often refuses to cloud
    servers. Market cap comes from shares outstanding times price, and trailing
    EPS from the income statement time series; both use other endpoints.
    """
    info: dict = {}
    t = yf.Ticker(ticker)
    price = None
    try:
        fast = t.fast_info
        price = fast.last_price
        info["fiftyTwoWeekHigh"] = fast.year_high
        info["fiftyTwoWeekLow"] = fast.year_low
        info["marketCap"] = fast.market_cap
    except Exception:
        logger.exception("Quick quote failed for %s", ticker)
    try:
        income = t.get_income_stmt(freq="trailing")
        if income is not None and not income.empty:
            for row in ("DilutedEPS", "BasicEPS"):
                if row in income.index:
                    values = income.loc[row].dropna()
                    if not values.empty:
                        info["trailingEps"] = float(values.iloc[0])
                        break
    except Exception:
        logger.exception("Trailing EPS failed for %s", ticker)
    eps = info.get("trailingEps")
    if isinstance(price, (int, float)) and isinstance(eps, (int, float)) and eps > 0:
        info["trailingPE"] = price / eps
    return {key: value for key, value in info.items() if value is not None}


def get_info(ticker: str) -> dict:
    def load():
        try:
            info = _with_retry(lambda: yf.Ticker(ticker).info) or {}
        except Exception:
            logger.exception("Company info failed for %s", ticker)
            info = {}
        if not _info_has_numbers(info):
            logger.warning("Full company info missing for %s; using fallback endpoints", ticker)
            present = {key: value for key, value in info.items() if value is not None}
            info = {**_fallback_info(ticker), **present}
        return info

    return _cached(("info", ticker), load, ttl=INFO_TTL_SECONDS, is_good=_info_has_numbers)


def get_news(ticker: str, limit: int = 8) -> list[dict]:
    def load():
        try:
            items = _with_retry(lambda: yf.Ticker(ticker).news) or []
        except Exception:
            logger.exception("News failed for %s", ticker)
            return []
        if not items:
            logger.warning("Yahoo returned no news for %s", ticker)
        news = []
        for item in items[:limit]:
            content = item.get("content", item)
            url = (content.get("canonicalUrl") or {}).get("url") or content.get("link")
            news.append({
                "title": content.get("title"),
                "publisher": (content.get("provider") or {}).get("displayName") or content.get("publisher"),
                "url": url,
            })
        return news

    return _cached(("news", ticker), load, ttl=INFO_TTL_SECONDS)
