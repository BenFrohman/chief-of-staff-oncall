"""Queue item shape."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

TIERS = ("P0", "P1", "P2", "P3")
CATEGORIES = ("security", "money", "work", "deadline", "general")


@dataclass
class QueueItem:
    id: str
    received_at: str
    source: str
    tier: str
    summary: str
    ask: str
    options: list[str]
    deadline: str
    if_nothing: str
    digested: bool = False
    category: str = "general"
    dedupe_key: str = ""
    bundle_key: str = ""
    status: str = "pending"  # pending | held | escalated | digested | logged | bundled
    bundled_into: str | None = None
    related_ids: list[str] = field(default_factory=list)
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "QueueItem":
        options = data.get("options") or []
        if isinstance(options, str):
            options = [options]
        return cls(
            id=str(data["id"]),
            received_at=str(data.get("received_at", "")),
            source=str(data.get("source", "")),
            tier=str(data.get("tier", "P2")),
            summary=str(data.get("summary", "")),
            ask=str(data.get("ask", "")),
            options=[str(o) for o in options],
            deadline=str(data.get("deadline", "")),
            if_nothing=str(data.get("if_nothing", "")),
            digested=bool(data.get("digested", False)),
            category=str(data.get("category", "general") or "general"),
            dedupe_key=str(data.get("dedupe_key", "") or ""),
            bundle_key=str(data.get("bundle_key", "") or ""),
            status=str(data.get("status", "pending") or "pending"),
            bundled_into=data.get("bundled_into"),
            related_ids=[str(x) for x in (data.get("related_ids") or [])],
            notes=str(data.get("notes", "") or ""),
        )
