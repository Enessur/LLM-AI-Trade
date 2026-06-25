from datetime import datetime, timedelta

from bot.llm.ratelimit import RateLimiter

T0 = datetime(2026, 6, 20, 18, 0, 0)  # 18:00 UTC = 11:00 Pacific


def test_allows_until_rpm_then_blocks():
    rl = RateLimiter(rpm_limit=3, rpd_limit=100)
    for i in range(3):
        ok, _ = rl.allow(T0 + timedelta(seconds=i))
        assert ok
        rl.record(T0 + timedelta(seconds=i))
    ok, reason = rl.allow(T0 + timedelta(seconds=3))
    assert not ok
    assert "RPM" in reason


def test_rpm_window_rolls_off():
    rl = RateLimiter(rpm_limit=2, rpd_limit=100)
    rl.record(T0)
    rl.record(T0 + timedelta(seconds=1))
    assert not rl.allow(T0 + timedelta(seconds=2))[0]
    # after 60s the early calls fall out of the window
    ok, _ = rl.allow(T0 + timedelta(seconds=62))
    assert ok


def test_rpd_blocks_even_with_rpm_headroom():
    rl = RateLimiter(rpm_limit=100, rpd_limit=2)
    rl.record(T0)
    rl.record(T0 + timedelta(seconds=1))
    ok, reason = rl.allow(T0 + timedelta(seconds=2))
    assert not ok
    assert "RPD" in reason


def test_rpd_resets_next_pacific_day():
    rl = RateLimiter(rpm_limit=100, rpd_limit=1)
    rl.record(T0)
    assert not rl.allow(T0 + timedelta(seconds=1))[0]
    # next day in Pacific time
    ok, _ = rl.allow(T0 + timedelta(days=1))
    assert ok


def test_five_minute_loop_fits_daily_budget():
    # 288 ticks/day at one call each must stay under a 900 RPD budget.
    rl = RateLimiter(rpm_limit=100, rpd_limit=900)
    now = T0
    for _ in range(288):
        assert rl.allow(now)[0]
        rl.record(now)
        now += timedelta(minutes=5)
    assert rl.day_count <= 900
