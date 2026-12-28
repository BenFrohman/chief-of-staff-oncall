"""P0/P1 spoken script construction and the 45-second limit."""

from __future__ import annotations

import re

MAX_WORDS = 110
MAX_SECONDS = 45
WORDS_PER_MINUTE = 150  # 110 words at 150 wpm is 44 seconds


def word_count(text: str) -> int:
    return len(re.findall(r"\S+", text.strip()))


def estimated_seconds(text: str) -> float:
    return word_count(text) / WORDS_PER_MINUTE * 60


def check_script(text: str) -> dict:
    words = word_count(text)
    seconds = estimated_seconds(text)
    ok = words <= MAX_WORDS and seconds <= MAX_SECONDS
    return {
        "ok": ok,
        "words": words,
        "max_words": MAX_WORDS,
        "estimated_seconds": round(seconds, 1),
        "max_seconds": MAX_SECONDS,
    }


def _sentence(text: str) -> str:
    text = " ".join(text.strip().split())
    if text and text[-1] not in ".!?":
        text += "."
    return text


def _options(options: list[str] | str) -> str:
    if isinstance(options, str):
        return options.strip()
    return "; ".join(o.strip() for o in options if str(o).strip())


def build_script(
    *,
    headline: str,
    ask: str,
    options: list[str] | str,
    deadline: str,
    if_nothing: str,
    related: list[str] | None = None,
) -> str:
    lines = [_sentence(headline)]
    if related:
        joined = "; ".join(r.strip().rstrip(".") for r in related if r.strip())
        if joined:
            lines.append(_sentence(f"Related: {joined}"))
    lines.append(_sentence(f"Needed from you: {ask or 'your decision'}"))
    opt = _options(options)
    lines.append(_sentence(f"Options: {opt or 'reply with your decision'}"))
    lines.append(_sentence(f"Deadline: {deadline or 'today'}"))
    lines.append(_sentence(f"If you do nothing: {if_nothing or 'the item stays open'}"))
    return " ".join(lines)
