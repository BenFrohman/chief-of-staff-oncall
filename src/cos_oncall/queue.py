"""Append-only JSONL queue with rewrite for status updates."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .models import QueueItem

OPEN_STATUSES = {"pending", "held"}


class Queue:
    def __init__(self, path: str | os.PathLike[str]):
        self.path = Path(path)

    def load(self) -> list[QueueItem]:
        if not self.path.exists():
            return []
        items: list[QueueItem] = []
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                items.append(QueueItem.from_dict(json.loads(line)))
        return items

    def append(self, item: QueueItem) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(item.to_dict(), ensure_ascii=False) + "\n")

    def save(self, items: list[QueueItem]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".queue-", suffix=".jsonl", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                for item in items:
                    fh.write(json.dumps(item.to_dict(), ensure_ascii=False) + "\n")
            os.replace(tmp, self.path)
        except Exception:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    def get(self, item_id: str) -> QueueItem | None:
        for item in self.load():
            if item.id == item_id:
                return item
        return None

    def update(self, updated: QueueItem) -> None:
        items = self.load()
        found = False
        for i, item in enumerate(items):
            if item.id == updated.id:
                items[i] = updated
                found = True
                break
        if not found:
            raise KeyError(updated.id)
        self.save(items)
