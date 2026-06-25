"""Rate limiter - keeps the bot inside the LLM provider's free-tier quota.

Two independent limits:
  * RPM: a rolling 60-second window (provider RPM uses a rolling window).
  * RPD: a daily counter that resets at midnight US/Pacific (Google's reset).

Deterministic: every method takes `now` explicitly, so it is fully testable and
the orchestrator can feed it the tick time. When the quota is exhausted,
`allow()` returns False and the caller must treat that as HOLD - never retry.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

try:  # zoneinfo is correct for DST; fall back to a fixed offset if tzdata is absent.
    from zoneinfo import ZoneInfo

    _PACIFIC = ZoneInfo("America/Los_Angeles")
except Exception:  # noqa: BLE001
    _PACIFIC = timezone(timedelta(hours=-8))


def _pacific_day_key(now: datetime) -> str:
    aware = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
    return aware.astimezone(_PACIFIC).date().isoformat()


class RateLimiter:
    def __init__(self, rpm_limit: int, rpd_limit: int) -> None:
        self._rpm_limit = rpm_limit
        self._rpd_limit = rpd_limit
        self._recent: list[datetime] = []      # timestamps within the RPM window
        self._day_key: str | None = None
        self._day_count = 0

    def _roll_day(self, now: datetime) -> None:
        key = _pacific_day_key(now)
        if key != self._day_key:
            self._day_key = key
            self._day_count = 0

    def _prune(self, now: datetime) -> None:
        cutoff = now - timedelta(seconds=60)
        self._recent = [t for t in self._recent if t > cutoff]

    def allow(self, now: datetime) -> tuple[bool, str]:
        """Returns (allowed, reason). Does NOT consume quota - call record() on use."""
        self._roll_day(now)
        self._prune(now)
        if self._day_count >= self._rpd_limit:
            return (False, f"RPD limit reached ({self._day_count}/{self._rpd_limit})")
        if len(self._recent) >= self._rpm_limit:
            return (False, f"RPM limit reached ({len(self._recent)}/{self._rpm_limit})")
        return (True, "ok")

    def record(self, now: datetime) -> None:
        """Count one request against both windows. Call once per provider call
        attempt (over-counting is safer than getting a surprise 429)."""
        self._roll_day(now)
        self._prune(now)
        self._recent.append(now)
        self._day_count += 1

    @property
    def day_count(self) -> int:
        return self._day_count
