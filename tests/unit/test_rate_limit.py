from storeops.http import RateLimiter


def test_rate_limiter_allows_up_to_limit_then_blocks() -> None:
    limiter = RateLimiter(2)
    assert limiter.allow("a", 0.0)
    assert limiter.allow("a", 1.0)
    assert not limiter.allow("a", 2.0)


def test_rate_limiter_resets_next_window() -> None:
    limiter = RateLimiter(1)
    assert limiter.allow("a", 0.0)
    assert not limiter.allow("a", 59.9)
    assert limiter.allow("a", 60.0)


def test_rate_limiter_is_per_key() -> None:
    limiter = RateLimiter(1)
    assert limiter.allow("a", 0.0)
    assert limiter.allow("b", 0.0)
    assert not limiter.allow("a", 1.0)


def test_rate_limiter_reports_seconds_until_window_end() -> None:
    limiter = RateLimiter(1)
    limiter.allow("a", 10.0)
    assert limiter.retry_after("a", 25.0) == 45
    assert limiter.retry_after("a", 69.99) == 1
