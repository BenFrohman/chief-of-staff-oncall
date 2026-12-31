"""Command line: cos triage | escalate | digest | check-script | release-held."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from .config import load_config
from .escalate import escalate, release_held
from .script import check_script
from .service import build_digest, triage_item


def _load_json_arg(value: str) -> dict:
    if value == "-":
        return json.loads(sys.stdin.read())
    if value.lstrip().startswith(("{", "[")):
        return json.loads(value)
    path = Path(value)
    try:
        is_file = path.exists() and path.is_file()
    except OSError:
        is_file = False
    if is_file:
        return json.loads(path.read_text(encoding="utf-8"))
    return json.loads(value)


def _parse_now(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cos", description="Chief-of-staff on-call triage and escalation")
    sub = parser.add_subparsers(dest="command", required=True)

    p_triage = sub.add_parser("triage", help="classify, validate and enqueue a JSON item")
    p_triage.add_argument("json", help="JSON object, path to a JSON file, or - for stdin")

    p_esc = sub.add_parser("escalate", help="escalate a queued P0 (call) or P1 (SMS) item")
    p_esc.add_argument("id")
    p_esc.add_argument("--dry-run", action="store_true", help="print planned call/SMS without contacting Twilio")
    p_esc.add_argument("--now", help="ISO timestamp override, for testing quiet hours")

    p_digest = sub.add_parser("digest", help="print pending P2 items and mark them digested")
    p_digest.add_argument("--peek", action="store_true", help="print without marking items digested")

    p_check = sub.add_parser("check-script", help="check a P0/P1 script against the 45-second limit")
    p_check.add_argument("text")

    p_rel = sub.add_parser("release-held", help="release items held by quiet hours (run at 7 AM)")
    p_rel.add_argument("--dry-run", action="store_true")
    p_rel.add_argument("--now", help="ISO timestamp override")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = load_config()

    if args.command == "triage":
        try:
            payload = _load_json_arg(args.json)
            result = triage_item(payload, config)
        except (ValueError, json.JSONDecodeError) as exc:
            print(json.dumps({"ok": False, "error": str(exc)}))
            return 2
        print(json.dumps({"ok": True, **result}, indent=2))
        return 0

    if args.command == "escalate":
        try:
            result = escalate(args.id, config, dry_run=args.dry_run, now=_parse_now(args.now))
        except KeyError as exc:
            print(json.dumps({"ok": False, "error": str(exc)}))
            return 2
        print(json.dumps(result.to_dict(), indent=2))
        return 0 if result.action not in {"script_too_long"} else 1

    if args.command == "digest":
        result = build_digest(config, mark=not args.peek)
        print(result["text"])
        return 0

    if args.command == "check-script":
        result = check_script(args.text)
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1

    if args.command == "release-held":
        results = release_held(config, dry_run=args.dry_run, now=_parse_now(args.now))
        print(json.dumps([r.to_dict() for r in results], indent=2))
        return 0

    return 2
