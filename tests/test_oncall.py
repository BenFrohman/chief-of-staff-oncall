from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from cos_oncall.config import Config
from cos_oncall.escalate import TwilioGateway, escalate, release_held
from cos_oncall.quiet import in_quiet_hours, should_hold
from cos_oncall.queue import Queue
from cos_oncall.script import build_script, check_script
from cos_oncall.service import build_digest, triage_item
from cos_oncall.triage import classify

TZ = ZoneInfo("America/Chicago")


def cfg(tmp_path, creds=True) -> Config:
    return Config(
        account_sid="ACtest" if creds else None,
        auth_token="token" if creds else None,
        from_number="+15555550100" if creds else None,
        to_number="+15555550101" if creds else None,
        queue_path=str(tmp_path / "queue.jsonl"),
        tz_name="America/Chicago",
    )


def at(hour, minute=0) -> datetime:
    return datetime(2026, 12, 28, hour, minute, tzinfo=TZ)


class FakeCall:
    def __init__(self, sid, status, answered_by=""):
        self.sid = sid
        self.status = status
        self.answered_by = answered_by


class FakeCalls:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.created = []
        self._by_sid = {}

    def create(self, **kwargs):
        self.created.append(kwargs)
        outcome = self.outcomes.pop(0)
        call = FakeCall(f"CA{len(self.created)}", outcome[0], outcome[1])
        self._by_sid[call.sid] = call
        return call

    def __call__(self, sid):
        parent = self

        class _Ctx:
            def fetch(self_inner):
                return parent._by_sid[sid]

        return _Ctx()


class FakeMessages:
    def __init__(self):
        self.sent = []

    def create(self, **kwargs):
        self.sent.append(kwargs)
        return FakeCall("SM1", "sent")


class FakeClient:
    def __init__(self, outcomes=()):
        self.calls = FakeCalls(outcomes)
        self.messages = FakeMessages()


def enqueue(config, **payload):
    base = {
        "source": "email",
        "summary": "Something happened",
        "ask": "Decide",
        "options": ["Yes", "No"],
        "deadline": "today",
        "if_nothing": "it waits",
    }
    base.update(payload)
    return triage_item(base, config, now=at(12))


# --- tiering ---

def test_p0_within_hour():
    assert classify({"needs_within_hour": True})[0] == "P0"


def test_p0_blocks_work():
    assert classify({"blocks_work": True})[0] == "P0"


def test_p0_money_and_security():
    assert classify({"money_at_risk": True})[0] == "P0"
    assert classify({"security_at_risk": True})[0] == "P0"


def test_p0_deadline_today():
    assert classify({"deadline_today": True})[0] == "P0"


def test_p1_needed_today():
    assert classify({"needed_today": True})[0] == "P1"


def test_p2_default_and_p3_log_only():
    assert classify({"summary": "fyi"})[0] == "P2"
    assert classify({"log_only": True})[0] == "P3"


def test_volume_alone_does_not_escalate():
    tier, reason = classify({"tier": "P0", "high_volume": True, "volume": 50})
    assert tier == "P2"
    assert "volume" in reason
    assert classify({"volume": 100})[0] == "P2"


def test_explicit_tier_kept_when_justified():
    assert classify({"tier": "P1"})[0] == "P1"
    assert classify({"tier": "P3"})[0] == "P3"


# --- quiet hours ---

@pytest.mark.parametrize(
    "hour,minute,expected",
    [(21, 59, False), (22, 0, True), (23, 30, True), (0, 0, True), (6, 59, True), (7, 0, False), (12, 0, False)],
)
def test_quiet_hours_window(hour, minute, expected):
    assert in_quiet_hours(at(hour, minute), TZ) is expected


def test_quiet_hours_hold_except_p0_security_or_money():
    night = at(23)
    assert should_hold("P1", "general", night, TZ)
    assert should_hold("P2", "general", night, TZ)
    assert should_hold("P0", "deadline", night, TZ)
    assert should_hold("P0", "work", night, TZ)
    assert not should_hold("P0", "security", night, TZ)
    assert not should_hold("P0", "money", night, TZ)
    assert not should_hold("P1", "general", at(8), TZ)


def test_escalate_holds_p1_at_night(tmp_path):
    config = cfg(tmp_path)
    item = enqueue(config, tier="P1", summary="Sign the form today")
    client = FakeClient()
    result = escalate(item["id"], config, now=at(23), gateway=TwilioGateway(client, "f", "t"))
    assert result.action == "held"
    assert client.messages.sent == []
    assert Queue(config.queue_path).get(item["id"]).status == "held"


def test_escalate_p0_security_during_quiet_hours(tmp_path):
    config = cfg(tmp_path)
    item = enqueue(config, security_at_risk=True, summary="Unrecognized sign-in")
    client = FakeClient([("completed", "human")])
    result = escalate(item["id"], config, now=at(2), gateway=TwilioGateway(client, "f", "t"))
    assert result.action == "call_answered"
    assert len(client.calls.created) == 1


def test_release_held_after_7am(tmp_path):
    config = cfg(tmp_path)
    item = enqueue(config, tier="P1", summary="Reply to the vendor")
    client = FakeClient()
    gw = TwilioGateway(client, "f", "t")
    escalate(item["id"], config, now=at(23), gateway=gw)
    assert release_held(config, now=at(6), gateway=gw) == []
    results = release_held(config, now=at(7), gateway=gw)
    assert len(results) == 1
    assert results[0].action == "sms"
    assert len(client.messages.sent) == 1


# --- script limit ---

def test_script_limit_110_words():
    ok = " ".join(["word"] * 110)
    too_long = " ".join(["word"] * 111)
    assert check_script(ok)["ok"] is True
    assert check_script(too_long)["ok"] is False
    assert check_script(ok)["estimated_seconds"] <= 45


def test_built_script_has_required_parts():
    text = build_script(
        headline="Invoice is due",
        ask="approve payment",
        options=["Approve", "Hold"],
        deadline="3 PM",
        if_nothing="the payment is late",
    )
    for part in ("Invoice is due.", "Needed from you:", "Options:", "Deadline:", "If you do nothing:"):
        assert part in text
    assert check_script(text)["ok"]


def test_escalate_refuses_overlong_script(tmp_path):
    config = cfg(tmp_path)
    item = enqueue(config, tier="P1", summary=" ".join(["long"] * 120))
    client = FakeClient()
    result = escalate(item["id"], config, now=at(12), gateway=TwilioGateway(client, "f", "t"))
    assert result.action == "script_too_long"
    assert client.messages.sent == []


# --- dedupe and bundling ---

def test_dedupe_same_item(tmp_path):
    config = cfg(tmp_path)
    first = enqueue(config, summary="Contract needs signature", tier="P1")
    second = enqueue(config, summary="Contract needs signature!", tier="P1")
    assert second["duplicate"] is True
    assert second["id"] == first["id"]
    assert len(Queue(config.queue_path).load()) == 1


def test_bundle_related_items_into_one_ask(tmp_path):
    config = cfg(tmp_path)
    a = enqueue(config, tier="P1", summary="Vendor invoice is overdue", bundle_key="vendor-billing", dedupe_key="invoice")
    b = enqueue(config, tier="P1", summary="Vendor asked for a purchase order", bundle_key="vendor-billing", dedupe_key="po")
    assert b["bundled_with"] == [a["id"]]
    client = FakeClient()
    result = escalate(a["id"], config, now=at(12), gateway=TwilioGateway(client, "f", "t"))
    assert result.bundled_ids == [b["id"]]
    assert "purchase order" in result.script
    assert len(client.messages.sent) == 1
    items = {i.id: i for i in Queue(config.queue_path).load()}
    assert items[b["id"]].status == "bundled"
    assert items[b["id"]].bundled_into == a["id"]


# --- escalation and dry-run ---

def test_dry_run_does_not_call_twilio(tmp_path):
    config = cfg(tmp_path)
    item = enqueue(config, security_at_risk=True, summary="Key rotation required")
    client = FakeClient()
    result = escalate(item["id"], config, dry_run=True, now=at(12), gateway=TwilioGateway(client, "f", "t"))
    assert result.dry_run is True
    assert result.action == "dry_run"
    assert client.calls.created == []
    assert client.messages.sent == []
    assert Queue(config.queue_path).get(item["id"]).status == "pending"


def test_missing_credentials_default_to_dry_run(tmp_path):
    config = cfg(tmp_path, creds=False)
    item = enqueue(config, tier="P1", summary="Approve the draft")
    result = escalate(item["id"], config, now=at(12))
    assert result.dry_run is True
    assert "credentials missing" in result.detail


def test_p0_answered_by_human_no_sms(tmp_path):
    config = cfg(tmp_path)
    item = enqueue(config, money_at_risk=True, summary="Card charge needs approval")
    client = FakeClient([("completed", "human")])
    result = escalate(item["id"], config, now=at(12), gateway=TwilioGateway(client, "+15555550100", "+15555550101"))
    assert result.action == "call_answered"
    assert client.calls.created[0]["machine_detection"] == "DetectMessageEnd"
    assert "<Say>" in client.calls.created[0]["twiml"]
    assert client.messages.sent == []


def test_p0_voicemail_then_sms(tmp_path):
    config = cfg(tmp_path)
    item = enqueue(config, money_at_risk=True, summary="Payment failed")
    client = FakeClient([("completed", "machine_end_beep")])
    result = escalate(item["id"], config, now=at(12), gateway=TwilioGateway(client, "f", "t"))
    assert result.action == "voicemail_and_sms"
    assert len(client.calls.created) == 1
    assert len(client.messages.sent) == 1
    assert client.messages.sent[0]["body"] == result.script


def test_p0_no_answer_leaves_voicemail_then_sms(tmp_path):
    config = cfg(tmp_path)
    item = enqueue(config, deadline_today=True, summary="Filing deadline is today")
    client = FakeClient([("no-answer", ""), ("completed", "machine_end_silence")])
    result = escalate(item["id"], config, now=at(12), gateway=TwilioGateway(client, "f", "t"))
    assert result.action == "unanswered_voicemail_attempt_and_sms"
    assert len(client.calls.created) == 2
    assert all(c["machine_detection"] == "DetectMessageEnd" for c in client.calls.created)
    assert len(client.messages.sent) == 1


def test_p1_sms_only(tmp_path):
    config = cfg(tmp_path)
    item = enqueue(config, tier="P1", summary="Choose a meeting slot")
    client = FakeClient()
    result = escalate(item["id"], config, now=at(12), gateway=TwilioGateway(client, "f", "t"))
    assert result.action == "sms"
    assert client.calls.created == []
    assert len(client.messages.sent) == 1


def test_p2_not_escalated(tmp_path):
    config = cfg(tmp_path)
    item = enqueue(config, summary="FYI article")
    result = escalate(item["id"], config, now=at(12), gateway=TwilioGateway(FakeClient(), "f", "t"))
    assert result.action == "not_escalated"


# --- digest ---

def test_digest_prints_and_marks(tmp_path):
    config = cfg(tmp_path)
    enqueue(config, summary="Read the weekly notes")
    enqueue(config, summary="Skim the changelog", dedupe_key="changelog")
    enqueue(config, tier="P1", summary="Reply today", dedupe_key="reply")
    first = build_digest(config)
    assert first["count"] == 2
    assert "weekly notes" in first["text"]
    assert "Reply today" not in first["text"]
    second = build_digest(config)
    assert second["count"] == 0


def test_cli_check_script(capsys):
    from cos_oncall.cli import main

    assert main(["check-script", "Short script."]) == 0
    assert main(["check-script", " ".join(["w"] * 111)]) == 1


def test_cli_triage(tmp_path, monkeypatch, capsys):
    from cos_oncall.cli import main

    monkeypatch.setenv("QUEUE_PATH", str(tmp_path / "q.jsonl"))
    for name in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER", "ONCALL_TO_NUMBER"):
        monkeypatch.delenv(name, raising=False)
    payload = json.dumps({"source": "chat", "summary": "Server is down", "blocks_work": True})
    assert main(["triage", payload]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["tier"] == "P0"
