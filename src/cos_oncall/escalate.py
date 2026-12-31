"""Escalation: P0 call (voicemail + SMS fallback), P1 SMS, quiet-hours hold."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from .config import DEFAULT_TZ, Config
from .models import QueueItem
from .queue import OPEN_STATUSES, Queue
from .quiet import should_hold
from .script import build_script, check_script

UNANSWERED_STATUSES = {"no-answer", "busy", "failed", "canceled"}
TERMINAL_STATUSES = UNANSWERED_STATUSES | {"completed"}
POLL_INTERVAL_SECONDS = 2
DEFAULT_MAX_POLLS = 90  # 180 seconds, enough for ringing, a voicemail greeting and the script


def say_twiml(script: str) -> str:
    return f"<Response><Say>{escape(script)}</Say></Response>"


def mask_number(number: str | None) -> str:
    if not number:
        return "<unset>"
    digits = "".join(ch for ch in number if ch.isdigit())
    if len(digits) <= 4:
        return "***"
    return "***" + digits[-4:]


def script_for(
    item: QueueItem,
    items: list[QueueItem],
    *,
    now: datetime | None = None,
    tz: ZoneInfo | None = None,
) -> tuple[str, list[QueueItem]]:
    tz = tz or ZoneInfo(DEFAULT_TZ)
    now = now or datetime.now(tz)
    related: list[QueueItem] = []
    if item.bundle_key:
        related = [
            other
            for other in items
            if other.id != item.id
            and other.bundle_key == item.bundle_key
            and other.status in OPEN_STATUSES
            and other.tier in {"P0", "P1"}
            and not should_hold(other.tier, other.category, now, tz)
        ]
    text = build_script(
        headline=item.summary,
        ask=item.ask,
        options=item.options,
        deadline=item.deadline,
        if_nothing=item.if_nothing,
        related=[r.summary for r in related],
    )
    return text, related


@dataclass
class EscalationResult:
    item_id: str
    tier: str
    action: str
    dry_run: bool
    script: str = ""
    detail: str = ""
    bundled_ids: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "item_id": self.item_id,
            "tier": self.tier,
            "action": self.action,
            "dry_run": self.dry_run,
            "script": self.script,
            "detail": self.detail,
            "bundled_ids": self.bundled_ids,
            "steps": self.steps,
        }


class TwilioGateway:
    """Thin wrapper so tests can substitute a fake client."""

    def __init__(self, client, from_number: str, to_number: str, poll: Callable[[], None] | None = None, max_polls: int = DEFAULT_MAX_POLLS):
        self.client = client
        self.from_number = from_number
        self.to_number = to_number
        self.poll = poll
        self.max_polls = max_polls

    def call(self, script: str) -> tuple[str, str]:
        call = self.client.calls.create(
            to=self.to_number,
            from_=self.from_number,
            twiml=say_twiml(script),
            machine_detection="DetectMessageEnd",
        )
        status = getattr(call, "status", "") or ""
        answered_by = getattr(call, "answered_by", "") or ""
        sid = getattr(call, "sid", None)
        polls = 0
        while sid and status not in TERMINAL_STATUSES and polls < self.max_polls:
            if self.poll:
                self.poll()
            fetched = self.client.calls(sid).fetch()
            status = getattr(fetched, "status", "") or status
            answered_by = getattr(fetched, "answered_by", "") or answered_by
            polls += 1
        return status, answered_by

    def sms(self, script: str) -> str:
        msg = self.client.messages.create(to=self.to_number, from_=self.from_number, body=script)
        return getattr(msg, "sid", "") or ""


def default_gateway(config: Config) -> TwilioGateway:
    from twilio.rest import Client  # imported lazily so dry-run works without the SDK

    client = Client(config.account_sid, config.auth_token)
    import time

    return TwilioGateway(client, config.from_number or "", config.to_number or "", poll=lambda: time.sleep(POLL_INTERVAL_SECONDS))


def _is_voicemail(answered_by: str) -> bool:
    return answered_by.startswith("machine") or answered_by == "fax"


def escalate(
    item_id: str,
    config: Config,
    *,
    dry_run: bool | None = None,
    now: datetime | None = None,
    gateway: TwilioGateway | None = None,
    gateway_factory: Callable[[Config], TwilioGateway] = default_gateway,
) -> EscalationResult:
    queue = Queue(config.queue_path)
    items = queue.load()
    item = next((i for i in items if i.id == item_id), None)
    if item is None:
        raise KeyError(f"no queue item with id {item_id}")

    now = now or datetime.now(config.tz)
    forced_dry = bool(dry_run)
    effective_dry = forced_dry or not config.has_credentials

    if item.tier in {"P2", "P3"}:
        return EscalationResult(
            item.id, item.tier, "not_escalated", effective_dry,
            detail="P2 goes to the twice-daily digest and P3 is record only; neither is called or texted.",
        )
    if item.status not in OPEN_STATUSES:
        return EscalationResult(item.id, item.tier, "skipped", effective_dry, detail=f"item status is {item.status}")

    if should_hold(item.tier, item.category, now, config.tz):
        item.status = "held"
        queue.update(item)
        return EscalationResult(
            item.id, item.tier, "held", effective_dry,
            detail="quiet hours (10 PM-7 AM); held until 7 AM unless it is a P0 security or money item",
        )

    script, related = script_for(item, items, now=now, tz=config.tz)
    check = check_script(script)
    if not check["ok"]:
        return EscalationResult(
            item.id, item.tier, "script_too_long", effective_dry, script=script,
            detail=f"script is {check['words']} words; limit is {check['max_words']} words (about 45 seconds spoken)",
            bundled_ids=[r.id for r in related],
        )

    to_label = mask_number(config.to_number)
    steps: list[str] = []
    if item.tier == "P1":
        steps.append(f"SMS to {to_label}")
    else:
        steps.append(f"CALL to {to_label} with TwiML <Say>, MachineDetection=DetectMessageEnd")
        steps.append("if no-answer/busy/failed: second call with DetectMessageEnd to leave the voicemail")
        steps.append("if unanswered, voicemail or no final call status: SMS with the same script")

    if effective_dry:
        reason = "dry-run requested" if forced_dry else "Twilio credentials missing: " + ", ".join(config.missing_credentials())
        return EscalationResult(
            item.id, item.tier, "dry_run", True, script=script, detail=reason,
            bundled_ids=[r.id for r in related], steps=steps,
        )

    gw = gateway or gateway_factory(config)
    done: list[str] = []
    if item.tier == "P1":
        gw.sms(script)
        done.append("sms_sent")
        action = "sms"
    else:
        status, answered_by = gw.call(script)
        done.append(f"call status={status or 'unknown'} answered_by={answered_by or 'unknown'}")
        unanswered = status in UNANSWERED_STATUSES
        voicemail = _is_voicemail(answered_by)
        timed_out = status not in TERMINAL_STATUSES
        vm_timed_out = False
        if unanswered:
            vm_status, vm_answered = gw.call(script)
            done.append(f"voicemail call status={vm_status or 'unknown'} answered_by={vm_answered or 'unknown'}")
            vm_timed_out = vm_status not in TERMINAL_STATUSES
        if unanswered or voicemail or timed_out:
            gw.sms(script)
            done.append("sms_sent")
            if timed_out or vm_timed_out:
                action = "call_timeout_and_sms"
                done.append("call outcome not confirmed; sent SMS")
            else:
                action = "voicemail_and_sms" if (voicemail or not unanswered) else "unanswered_voicemail_attempt_and_sms"
        else:
            action = "call_answered"

    deferred = [
        other
        for other in items
        if item.bundle_key
        and other.id != item.id
        and other.bundle_key == item.bundle_key
        and other.status in OPEN_STATUSES
        and other.tier in {"P0", "P1"}
        and should_hold(other.tier, other.category, now, config.tz)
    ]
    deferred_ids = {other.id for other in deferred}
    for other in deferred:
        other.status = "held"
    related = [r for r in related if r.id not in deferred_ids]

    item.status = "escalated"
    item.related_ids = sorted(set(item.related_ids) | {r.id for r in related})
    for other in items:
        if other.id == item.id:
            other.status = "escalated"
            other.related_ids = item.related_ids
        elif other.id in {r.id for r in related}:
            other.status = "bundled"
            other.bundled_into = item.id
    queue.save(items)
    return EscalationResult(
        item.id, item.tier, action, False, script=script, detail="; ".join(done),
        bundled_ids=[r.id for r in related], steps=steps,
    )


def release_held(
    config: Config,
    *,
    dry_run: bool | None = None,
    now: datetime | None = None,
    gateway: TwilioGateway | None = None,
) -> list[EscalationResult]:
    """At or after 7 AM, release items held during quiet hours."""
    from .quiet import in_quiet_hours

    now = now or datetime.now(config.tz)
    if in_quiet_hours(now, config.tz):
        return []
    queue = Queue(config.queue_path)
    results: list[EscalationResult] = []
    held_ids = [i.id for i in queue.load() if i.status == "held"]
    for item_id in held_ids:
        current = queue.get(item_id)
        if current is None or current.status != "held":
            continue
        current.status = "pending"
        if not dry_run and config.has_credentials:
            queue.update(current)
        results.append(escalate(item_id, config, dry_run=dry_run, now=now, gateway=gateway))
    return results
