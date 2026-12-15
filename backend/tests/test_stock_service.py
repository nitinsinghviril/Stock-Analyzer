import sys
from pathlib import Path

import pandas as pd
import pytest
from yfinance.exceptions import YFRateLimitError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import stock_service as s  # noqa: E402
from services.fundamentals_service import _week52  # noqa: E402


def test_retry_recovers_after_rate_limit():
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise YFRateLimitError()
        return "ok"

    assert s._with_retry(flaky, sleep=lambda _: None) == "ok"
    assert len(calls) == 3


def test_retry_gives_up_after_last_attempt():
    def always_limited():
        raise YFRateLimitError()

    with pytest.raises(YFRateLimitError):
        s._with_retry(always_limited, sleep=lambda _: None)


def test_failed_results_are_cached_briefly(monkeypatch):
    s.clear_cache()
    clock = [1000.0]
    monkeypatch.setattr(s.time, "time", lambda: clock[0])
    results = iter([{}, {"marketCap": 5}])
    load = lambda: next(results)  # noqa: E731

    assert s._cached(("k",), load, ttl=3600, is_good=bool) == {}
    clock[0] += s.FAILURE_TTL_SECONDS + 1
    assert s._cached(("k",), load, ttl=3600, is_good=bool) == {"marketCap": 5}
    clock[0] += 600
    assert s._cached(("k",), load, ttl=3600, is_good=bool) == {"marketCap": 5}


def test_week52_from_history():
    history = pd.DataFrame({"High": [10.0, 30.0, 20.0], "Low": [5.0, 8.0, 2.0]})
    assert _week52(history, "High", lambda v: v.max()) == 30.0
    assert _week52(history, "Low", lambda v: v.min()) == 2.0
    assert _week52(None, "High", lambda v: v.max()) is None
