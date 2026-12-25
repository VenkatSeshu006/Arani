from datetime import datetime, timezone

from core.rate_limiter import RateLimitConfig, RateLimiter
from core.savings import compute_savings
from core.time_context import (
    current_time_section,
    reset_request_timezone,
    set_request_timezone,
    valid_timezone,
)


def test_rate_limiter_burst_and_reset():
    rl = RateLimiter(RateLimitConfig(requests_per_minute=60, burst_size=2, enabled=True))
    assert rl.check("a:tool")[0] is True
    assert rl.check("a:tool")[0] is True
    allowed, wait_s = rl.check("a:tool")
    assert allowed is False and wait_s > 0
    rl.reset("a:tool")
    assert rl.check("a:tool")[0] is True


def test_savings_math():
    summary = compute_savings(prompt_tokens=1_000_000, completion_tokens=500_000, total_calls=10)
    assert summary.local_cost == 0.0
    assert summary.total_tokens == 1_500_000
    assert summary.per_provider[0].total_cost == 20.0  # 1M * $5 + 0.5M * $30


def test_timezone_context_isolation():
    assert valid_timezone("Asia/Kolkata") == "Asia/Kolkata"
    assert valid_timezone("Not/AZone") is None
    tok = set_request_timezone("Asia/Kolkata")
    try:
        text = current_time_section(now=datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc))
        assert "Asia/Kolkata" in text
        assert "UTC+05:30" in text
    finally:
        reset_request_timezone(tok)
