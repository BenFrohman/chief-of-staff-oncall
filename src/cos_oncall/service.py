"""Triage intake and digest."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from .config import Config
from .models import QueueItem
from .queue import OPEN_STATUSES, Queue
from .triage import bundle_key_for, classify, dedupe_key_for, infer_category, validate_payload


def triage_item(payload: dict[str, Any], config: Config, *, now: datetime | None = None) -> dict[str, Any]:
    errors = validate_payload(payload)
    if errors:
        raise ValueError("; ".join(errors))
    now = now or datetime.now(config.tz)
    tier, reason = classify(payload)
    queue = Queue(config.queue_path)
    items = queue.load()
    dkey = dedupe_key_for(payload)
    bkey = bundle_key_for(payload)

    duplicate = next(
        (
            i
            for i in items
            if i.dedupe_key == dkey and i.status in OPEN_STATUSES | {"escalated", "bundled"} and not i.digested
        ),
        None,
    )
    if duplicate is not None:
        return {
            "id": duplicate.id,
            "tier": duplicate.tier,
            "duplicate": True,
            "reason": "duplicate of an existing open item; not enqueued again",
            "bundled_with": duplicate.bundled_into,
        }

    options = payload.get("options") or []
    if isinstance(options, str):
        options = [options]
    item = QueueItem(
        id=uuid.uuid4().hex[:12],
        received_at=str(payload.get("received_at") or now.isoformat(timespec="seconds")),
        source=str(payload.get("source")).strip(),
        tier=tier,
        summary=str(payload.get("summary")).strip(),
        ask=str(payload.get("ask") or "").strip(),
        options=[str(o) for o in options],
        deadline=str(payload.get("deadline") or "").strip(),
        if_nothing=str(payload.get("if_nothing") or "").strip(),
        digested=False,
        category=infer_category(payload),
        dedupe_key=dkey,
        bundle_key=bkey,
        status="logged" if tier == "P3" else "pending",
    )
    related = [i.id for i in items if bkey and i.bundle_key == bkey and i.status in OPEN_STATUSES]
    item.related_ids = related
    queue.append(item)
    if related:
        for other in items:
            if other.id in related and item.id not in other.related_ids:
                other.related_ids.append(item.id)
        items.append(item)
        queue.save(items)
    return {
        "id": item.id,
        "tier": item.tier,
        "duplicate": False,
        "reason": reason,
        "category": item.category,
        "bundled_with": related,
        "status": item.status,
    }


def build_digest(config: Config, *, mark: bool = True) -> dict[str, Any]:
    queue = Queue(config.queue_path)
    items = queue.load()
    pending = [i for i in items if i.tier == "P2" and not i.digested and i.status in OPEN_STATUSES | {"held"}]
    groups: dict[str, list[QueueItem]] = {}
    singles: list[QueueItem] = []
    for item in pending:
        if item.bundle_key:
            groups.setdefault(item.bundle_key, []).append(item)
        else:
            singles.append(item)

    lines: list[str] = []
    if not pending:
        lines.append("No pending P2 items.")
    else:
        lines.append(f"P2 digest: {len(pending)} item(s).")
        n = 1
        for item in singles:
            lines.append(_digest_line(n, item))
            n += 1
        for key, group in groups.items():
            if len(group) == 1:
                lines.append(_digest_line(n, group[0]))
            else:
                lines.append(f"{n}. [{key}] {len(group)} related items:")
                for g in group:
                    lines.append("   - " + _digest_line(None, g))
            n += 1

    if mark and pending:
        ids = {i.id for i in pending}
        for item in items:
            if item.id in ids:
                item.digested = True
                item.status = "digested"
        queue.save(items)

    return {"count": len(pending), "ids": [i.id for i in pending], "text": "\n".join(lines)}


def _digest_line(n: int | None, item: QueueItem) -> str:
    prefix = f"{n}. " if n is not None else ""
    bits = [item.summary]
    if item.ask:
        bits.append(f"Ask: {item.ask}")
    if item.deadline:
        bits.append(f"Deadline: {item.deadline}")
    return prefix + f"({item.source}) " + " | ".join(bits)
