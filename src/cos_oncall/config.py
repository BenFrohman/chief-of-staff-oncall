"""Runtime configuration. Every credential comes from an environment variable."""

from __future__ import annotations

import os
from dataclasses import dataclass
from zoneinfo import ZoneInfo

DEFAULT_TZ = "America/Chicago"
DEFAULT_QUEUE = "queue.jsonl"

CREDENTIAL_VARS = (
    "TWILIO_ACCOUNT_SID",
    "TWILIO_AUTH_TOKEN",
    "TWILIO_FROM_NUMBER",
    "ONCALL_TO_NUMBER",
)


@dataclass(frozen=True)
class Config:
    account_sid: str | None
    auth_token: str | None
    from_number: str | None
    to_number: str | None
    queue_path: str
    tz_name: str

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.tz_name)

    @property
    def has_credentials(self) -> bool:
        return all((self.account_sid, self.auth_token, self.from_number, self.to_number))

    def missing_credentials(self) -> list[str]:
        values = {
            "TWILIO_ACCOUNT_SID": self.account_sid,
            "TWILIO_AUTH_TOKEN": self.auth_token,
            "TWILIO_FROM_NUMBER": self.from_number,
            "ONCALL_TO_NUMBER": self.to_number,
        }
        return [name for name, value in values.items() if not value]


def _env(name: str) -> str | None:
    value = os.environ.get(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def load_config() -> Config:
    return Config(
        account_sid=_env("TWILIO_ACCOUNT_SID"),
        auth_token=_env("TWILIO_AUTH_TOKEN"),
        from_number=_env("TWILIO_FROM_NUMBER"),
        to_number=_env("ONCALL_TO_NUMBER"),
        queue_path=_env("QUEUE_PATH") or DEFAULT_QUEUE,
        tz_name=_env("TZ_NAME") or DEFAULT_TZ,
    )
