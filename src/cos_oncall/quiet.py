"""Quiet hours: 10 PM to 7 AM in the configured timezone."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

QUIET_START_HOUR = 22
QUIET_END_HOUR = 7


def in_quiet_hours(now: datetime, tz: ZoneInfo) -> bool:
    local = now.astimezone(tz)
    return local.hour >= QUIET_START_HOUR or local.hour < QUIET_END_HOUR


def quiet_exception(tier: str, category: str) -> bool:
    """Only a P0 that is security or money may break quiet hours."""
    return tier == "P0" and category in {"security", "money"}


def should_hold(tier: str, category: str, now: datetime, tz: ZoneInfo) -> bool:
    return in_quiet_hours(now, tz) and not quiet_exception(tier, category)
