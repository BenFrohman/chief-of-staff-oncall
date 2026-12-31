from __future__ import annotations

import errno
import io
import json
import re
from pathlib import Path

import pytest

from cos_oncall import escalate as escalation
from cos_oncall.cli import _load_json_arg, main
from cos_oncall.escalate import TwilioGateway, escalate, release_held, script_for
from cos_oncall.queue import Queue
from test_oncall import FakeClient, at, cfg, enqueue

ROOT = Path(__file__).resolve().parents[1]


def clean_env(monkeypatch, tmp_path):
    path = tmp_path / "q.jsonl"
    monkeypatch.setenv("QUEUE_PATH", str(path))
    for name in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER", "ONCALL_TO_NUMBER"):
        monkeypatch.delenv(name, raising=False)
    return path


@pytest.mark.parametrize("prefix", ["", "  \n\t"])
def test_cli_long_inline_readme_json(tmp_path, monkeypatch, capsys, prefix):
    queue = clean_env(monkeypatch, tmp_path)
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    block = re.search(r"### Triage input\s+\x60\x60\x60json\s+(.*?)\x60\x60\x60", readme, re.S)
    assert block
    example = block.group(1)
    assert len(example) > 255

    def no_probe(*args, **kwargs):
        raise AssertionError("inline JSON must not be probed as a file path")

    with monkeypatch.context() as m:
        m.setattr(Path, "exists", no_probe)
        m.setattr(Path, "is_file", no_probe)
        assert _load_json_arg(prefix + example) == json.loads(example)
        assert _load_json_arg(prefix + '[{"a": 1}]') == [{"a": 1}]

    assert main(["triage", prefix + example]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert Queue(queue).load()[0].summary == json.loads(example)["summary"]


@pytest.mark.parametrize("method", ["exists", "is_file"])
def test_cli_path_probe_oserror_falls_back_to_json(monkeypatch, method):
    calls = []

    def fail(self, *args, **kwargs):
        calls.append(method)
        raise OSError(errno.ENAMETOOLONG, "File name too long")

    monkeypatch.setattr(Path, "exists", fail if method == "exists" else lambda self: True)
    monkeypatch.setattr(Path, "is_file", fail)
    assert _load_json_arg('"a JSON string"') == "a JSON string"
    with pytest.raises(json.JSONDecodeError):
        _load_json_arg("x" * 400)
    assert calls == [method, method]


def test_cli_triage_file_and_stdin(tmp_path, monkeypatch, capsys):
    queue = clean_env(monkeypatch, tmp_path)
    file = tmp_path / "item.json"
    file.write_text(json.dumps({"source": "chat", "summary": "From a file"}), encoding="utf-8")
    assert main(["triage", str(file)]) == 0
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"source": "chat", "summary": "From stdin"})))
    assert main(["triage", "-"]) == 0
    capsys.readouterr()
    assert [i.summary for i in Queue(queue).load()] == ["From a file", "From stdin"]


@pytest.mark.parametrize("already_held", [True, False])
@pytest.mark.parametrize("answered", [True, False])
def test_quiet_hours_bundle_keeps_other_items_until_morning(tmp_path, already_held, answered):
    config = cfg(tmp_path)
    p1 = enqueue(config, tier="P1", summary="Sign the vendor form", bundle_key="incident")["id"]
    p0 = enqueue(config, deadline_today=True, summary="Meet the filing deadline", bundle_key="incident")["id"]
    urgent = enqueue(config, security_at_risk=True, summary="Unrecognized sign-in", bundle_key="incident")["id"]
    money = enqueue(config, money_at_risk=True, summary="Suspicious card charge", bundle_key="incident")["id"]

    first = ("completed", "human") if answered else ("completed", "machine_end_beep")
    client = FakeClient([first])
    gw = TwilioGateway(client, "f", "t")
    queue = Queue(config.queue_path)
    if already_held:
        assert escalate(p1, config, now=at(23), gateway=gw).action == "held"
        assert escalate(p0, config, now=at(23), gateway=gw).action == "held"

    items = queue.load()
    text, related = script_for(queue.get(urgent), items, now=at(23), tz=config.tz)
    assert [r.id for r in related] == [money]
    assert "Sign the vendor form" not in text

    dry = escalate(urgent, config, now=at(23), dry_run=True, gateway=gw)
    assert dry.bundled_ids == [money]

    result = escalate(urgent, config, now=at(23), gateway=gw)
    assert result.bundled_ids == [money]
    delivered = [c["twiml"] for c in client.calls.created] + [m["body"] for m in client.messages.sent]
    assert delivered
    for content in delivered:
        assert "Suspicious card charge" in content
        assert "Sign the vendor form" not in content
        assert "Meet the filing deadline" not in content

    assert queue.get(money).status == "bundled"
    for held in (p1, p0):
        saved = queue.get(held)
        assert saved.status == "held"
        assert saved.bundled_into is None

    assert release_held(config, now=at(6), gateway=gw) == []
    morning = FakeClient([("completed", "human")])
    released = release_held(config, now=at(7), gateway=TwilioGateway(morning, "f", "t"))
    assert len(released) == 1
    assert "Sign the vendor form" in released[0].script
    assert "Meet the filing deadline" in released[0].script
    assert {queue.get(p1).status, queue.get(p0).status} == {"escalated", "bundled"}


class PollingCalls:
    """Returns a sequence of fetched call states, repeating the last one."""

    def __init__(self, sequences):
        self.sequences = [list(s) for s in sequences]
        self.created = []
        self.fetches = []

    def create(self, **kwargs):
        from test_oncall import FakeCall

        self.created.append(kwargs)
        self.fetches.append(0)
        return FakeCall(f"CA{len(self.created)}", "queued")

    def __call__(self, sid):
        from test_oncall import FakeCall

        parent = self
        index = int(sid[2:]) - 1

        class Context:
            def fetch(self):
                seq = parent.sequences[index]
                n = parent.fetches[index]
                parent.fetches[index] += 1
                status, answered_by = seq[min(n, len(seq) - 1)]
                return FakeCall(sid, status, answered_by)

        return Context()


def polling_setup(tmp_path, monkeypatch, sequences):
    import sys
    import time
    import types

    from cos_oncall.escalate import default_gateway

    client = FakeClient()
    client.calls = PollingCalls(sequences)
    module = types.ModuleType("twilio.rest")
    module.Client = lambda *args: client
    monkeypatch.setitem(sys.modules, "twilio", types.ModuleType("twilio"))
    monkeypatch.setitem(sys.modules, "twilio.rest", module)
    sleeps = []
    monkeypatch.setattr(time, "sleep", sleeps.append)
    config = cfg(tmp_path)
    item = enqueue(config, security_at_risk=True, summary="Unrecognized sign-in")
    return config, item["id"], client, default_gateway(config), sleeps


@pytest.mark.parametrize("status,answered_by", [("in-progress", "human"), ("in-progress", ""), ("ringing", ""), ("queued", "")])
def test_call_polling_timeout_falls_back_to_sms(tmp_path, monkeypatch, status, answered_by):
    config, item_id, client, gw, sleeps = polling_setup(tmp_path, monkeypatch, [[(status, answered_by)]])
    result = escalate(item_id, config, now=at(12), gateway=gw)
    assert result.action == "call_timeout_and_sms"
    assert "not confirmed" in result.detail
    assert len(client.calls.created) == 1
    assert [m["body"] for m in client.messages.sent] == [result.script]
    assert client.calls.fetches == [escalation.DEFAULT_MAX_POLLS]
    assert sum(sleeps) == 180


@pytest.mark.parametrize(
    "final,answered_by,action,sms_count",
    [
        ("completed", "human", "call_answered", 0),
        ("completed", "machine_end_beep", "voicemail_and_sms", 1),
    ],
)
def test_call_polling_waits_past_one_minute_for_final_status(tmp_path, monkeypatch, final, answered_by, action, sms_count):
    sequence = [("in-progress", answered_by)] * 59 + [(final, answered_by)]
    config, item_id, client, gw, sleeps = polling_setup(tmp_path, monkeypatch, [sequence])
    result = escalate(item_id, config, now=at(12), gateway=gw)
    assert result.action == action
    assert client.calls.fetches == [60]
    assert len(client.messages.sent) == sms_count


def test_second_voicemail_call_timeout_is_reported(tmp_path, monkeypatch):
    sequences = [[("no-answer", "")], [("in-progress", "")]]
    config, item_id, client, gw, sleeps = polling_setup(tmp_path, monkeypatch, sequences)
    result = escalate(item_id, config, now=at(12), gateway=gw)
    assert result.action == "call_timeout_and_sms"
    assert len(client.calls.created) == 2
    assert len(client.messages.sent) == 1


def test_call_without_sid_or_final_status_falls_back_to_sms(tmp_path):
    config = cfg(tmp_path)
    item = enqueue(config, security_at_risk=True, summary="Unrecognized sign-in")
    client = FakeClient([("queued", "")])
    client.calls.create = lambda **kwargs: type("Call", (), {"sid": None, "status": "queued", "answered_by": ""})()
    result = escalate(item["id"], config, now=at(12), gateway=TwilioGateway(client, "f", "t"))
    assert result.action == "call_timeout_and_sms"
    assert len(client.messages.sent) == 1
