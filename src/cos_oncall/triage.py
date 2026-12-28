"""Tiering, dedupe and bundling rules."""

from __future__ import annotations

import re
from typing import Any

from .models import CATEGORIES, TIERS

TIER_RANK = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}


def _flag(payload: dict[str, Any], name: str) -> bool:
    if payload.get(name) is True:
        return True
    signals = payload.get("signals")
    if isinstance(signals, dict) and signals.get(name) is True:
        return True
    return False


def _text(payload: dict[str, Any], name: str) -> str:
    value = payload.get(name)
    if value is None and isinstance(payload.get("signals"), dict):
        value = payload["signals"].get(name)
    return str(value or "").strip().lower()


def normalize_tier(value: Any) -> str | None:
    if value is None or value == "":
        return None
    tier = str(value).strip().upper()
    aliases = {"CALL": "P0", "TEXT": "P1", "DIGEST": "P2", "LOG": "P3"}
    tier = aliases.get(tier, tier)
    if tier not in TIERS:
        raise ValueError(f"unknown tier {value!r}; expected one of {', '.join(TIERS)}")
    return tier


def classify(payload: dict[str, Any]) -> tuple[str, str]:
    """Return (tier, reason). Volume never raises a tier."""
    explicit = normalize_tier(payload.get("tier"))
    security = _flag(payload, "security_at_risk") or _text(payload, "category") == "security"
    money = _flag(payload, "money_at_risk") or _text(payload, "category") == "money"
    blocks = _flag(payload, "blocks_work")
    within_hour = _flag(payload, "needs_within_hour") or _text(payload, "urgency") in {"hour", "within_hour", "now"}
    deadline_today = _flag(payload, "deadline_today")
    needed_today = _flag(payload, "needed_today") or _text(payload, "urgency") == "today"
    log_only = _flag(payload, "log_only") or _text(payload, "urgency") in {"none", "log"}

    if security or money or blocks or within_hour or deadline_today:
        computed, reason = "P0", "decision or action needed within about an hour, work blocked, money or security at risk, or deadline today"
    elif needed_today:
        computed, reason = "P1", "needed today but not within the hour"
    elif log_only:
        computed, reason = "P3", "record only"
    else:
        computed, reason = "P2", "no same-day action; batch into the digest"

    if explicit is None:
        return computed, reason

    # An explicit tier is honored, except that volume alone cannot justify an upgrade.
    volume_only = _flag(payload, "volume_only") or (
        _flag(payload, "high_volume") and not (security or money or blocks or within_hour or deadline_today or needed_today)
    )
    if volume_only and TIER_RANK[explicit] < TIER_RANK[computed]:
        return computed, "volume alone does not escalate; kept at " + computed
    return explicit, "explicit tier"


def infer_category(payload: dict[str, Any]) -> str:
    category = _text(payload, "category")
    if category in CATEGORIES:
        return category
    if _flag(payload, "security_at_risk"):
        return "security"
    if _flag(payload, "money_at_risk"):
        return "money"
    if _flag(payload, "blocks_work"):
        return "work"
    if _flag(payload, "deadline_today"):
        return "deadline"
    return "general"


def normalize_key(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def dedupe_key_for(payload: dict[str, Any]) -> str:
    explicit = str(payload.get("dedupe_key") or "").strip()
    if explicit:
        return normalize_key(explicit)
    source = str(payload.get("source") or "")
    summary = str(payload.get("summary") or "")
    return normalize_key(f"{source} {summary}")


def bundle_key_for(payload: dict[str, Any]) -> str:
    return normalize_key(str(payload.get("bundle_key") or ""))


def validate_payload(payload: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not isinstance(payload, dict):
        return ["triage input must be a JSON object"]
    if not str(payload.get("summary") or "").strip():
        errors.append("summary is required")
    if not str(payload.get("source") or "").strip():
        errors.append("source is required")
    options = payload.get("options", [])
    if options is not None and not isinstance(options, (list, str)):
        errors.append("options must be a list of strings or a string")
    try:
        normalize_tier(payload.get("tier"))
    except ValueError as exc:
        errors.append(str(exc))
    return errors
