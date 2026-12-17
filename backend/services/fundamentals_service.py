"""Fundamental metrics pulled from the yfinance info dictionary."""

from services.stock_service import get_info


def _round(value, digits: int = 2):
    return round(float(value), digits) if isinstance(value, (int, float)) else None


def _week52(history, column: str, pick):
    """52-week high or low from daily price history, when Yahoo's profile lacks it."""
    if history is None or history.empty or column not in history:
        return None
    values = history[column].dropna().tail(252)
    return pick(values) if not values.empty else None


def fundamentals(ticker: str, history=None) -> dict:
    info = get_info(ticker)
    week52_high = info.get("fiftyTwoWeekHigh")
    if week52_high is None:
        week52_high = _week52(history, "High", lambda v: v.max())
    week52_low = info.get("fiftyTwoWeekLow")
    if week52_low is None:
        week52_low = _week52(history, "Low", lambda v: v.min())
    debt_to_equity = info.get("debtToEquity")
    return {
        "name": info.get("longName") or info.get("shortName"),
        "sector": info.get("sector"),
        "industry": info.get("industry"),
        "market_cap": info.get("marketCap"),
        "pe_ratio": _round(info.get("trailingPE")),
        "forward_pe": _round(info.get("forwardPE")),
        "pb_ratio": _round(info.get("priceToBook")),
        "eps": _round(info.get("trailingEps")),
        "roe_pct": _round(info.get("returnOnEquity", 0) * 100) if info.get("returnOnEquity") is not None else None,
        # Yahoo reports debt-to-equity as a percentage (e.g. 45.2 means 0.452x).
        "debt_to_equity": _round(debt_to_equity / 100) if isinstance(debt_to_equity, (int, float)) else None,
        "current_ratio": _round(info.get("currentRatio")),
        "revenue_growth_pct": _round(info.get("revenueGrowth", 0) * 100) if info.get("revenueGrowth") is not None else None,
        "earnings_growth_pct": _round(info.get("earningsGrowth", 0) * 100) if info.get("earningsGrowth") is not None else None,
        "dividend_yield_pct": _round(info.get("dividendYield")),
        "week52_high": _round(week52_high),
        "week52_low": _round(week52_low),
    }
