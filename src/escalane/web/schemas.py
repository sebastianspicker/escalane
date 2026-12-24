"""Define validated API request and response payloads."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from escalane.alarms.severity import PRIORITY_ALL
from escalane.configuration.policy import (
    MAX_STEP_DELAY_SECONDS,
    MAX_STEP_NO,
    EscalationPolicyCommand,
    StepCommand,
    TargetChannel,
    TargetCommand,
)
from escalane.persistence.models import AlarmStatus


def _without_nul(value: str) -> str:
    if "\x00" in value:
        raise ValueError("must not contain NUL characters")
    return value


# PostgreSQL cannot store NUL, and a blank name or ID is never meant.
StoredText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=1000),
    AfterValidator(_without_nul),
]


class TriggerResponse(BaseModel):
    ok: bool = True
    alarm_id: uuid.UUID
    status: AlarmStatus


class AlarmOut(BaseModel):
    id: uuid.UUID
    status: AlarmStatus
    source: str
    event: str
    created_at: datetime
    person_id: str | None
    room_id: str | None
    site_id: str | None
    device_id: str | None
    severity: str
    silent: bool
    zammad_ticket_id: int | None
    acked_at: datetime | None
    acked_by: str | None
    resolved_at: datetime | None
    resolved_by: str | None
    cancelled_at: datetime | None
    cancelled_by: str | None
    meta: dict[str, Any] = Field(default_factory=dict)


class AckIn(BaseModel):
    acked_by: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=2000)


class TransitionIn(BaseModel):
    actor: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=2000)


class DeviceUpsertIn(BaseModel):
    """Only the fields that are sent change a known device; ``null`` clears one."""

    model_config = ConfigDict(extra="forbid")

    device_token: StoredText
    id: StoredText | None = None
    vendor: StoredText = "yealink"
    model_family: StoredText = "T5"
    mac: StoredText | None = None
    account_ext: StoredText | None = None
    person_id: StoredText | None = None
    room_id: StoredText | None = None


class TargetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: StoredText
    label: StoredText
    channel: TargetChannel
    address: str = Field(max_length=1000)
    enabled: bool = True


class StepIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_no: int = Field(ge=0, le=MAX_STEP_NO)
    after_seconds: int = Field(ge=0, le=MAX_STEP_DELAY_SECONDS)
    target_ids: list[str] = Field(min_length=1)


class EscalationPolicyIn(BaseModel):
    """A complete policy. Every request replaces all steps, so none may be left out."""

    model_config = ConfigDict(extra="forbid")

    policy_id: str = "default"
    name: StoredText = "Default"
    targets: list[TargetIn]
    steps: list[StepIn] = Field(min_length=1)


def to_escalation_policy_command(payload: EscalationPolicyIn) -> EscalationPolicyCommand:
    """Map the HTTP policy payload to the configuration use-case command."""
    return EscalationPolicyCommand(
        policy_id=payload.policy_id,
        name=payload.name,
        targets=tuple(
            TargetCommand(
                id=target.id,
                label=target.label,
                channel=target.channel,
                address=target.address,
                enabled=target.enabled,
            )
            for target in payload.targets
        ),
        steps=tuple(
            StepCommand(
                step_no=step.step_no,
                after_seconds=step.after_seconds,
                target_ids=tuple(step.target_ids),
            )
            for step in payload.steps
        ),
    )


class AlarmNoteIn(BaseModel):
    """Input schema for creating an alarm note."""

    note: str = Field(..., min_length=1, max_length=5000)
    created_by: str | None = Field(default=None, max_length=120)


class AlarmNoteOut(BaseModel):
    """Output schema for alarm notes."""

    id: uuid.UUID
    alarm_id: uuid.UUID
    created_at: datetime
    created_by: str | None
    note: str
    note_type: str

    model_config = {"from_attributes": True}


class BulkAckIn(BaseModel):
    alarm_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    acked_by: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=2000)


class BulkTransitionIn(BaseModel):
    alarm_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    actor: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=2000)


class BulkOperationOut(BaseModel):
    requested: int
    changed: int
    unchanged: int
    missing: list[uuid.UUID] = Field(default_factory=list)


class ExportFormat(StrEnum):
    """Supported export formats."""

    JSON = "json"
    CSV = "csv"


class AlarmFilterIn(BaseModel):
    """Common optional filters for list and export alarm requests."""

    status: AlarmStatus | None = None
    severity: str | None = None
    person_id: str | None = None
    room_id: str | None = None
    site_id: str | None = None
    device_id: str | None = None
    source: str | None = None
    created_after: datetime | None = None
    created_before: datetime | None = None


class AlarmPatchSchema(BaseModel):
    """Schema for partial alarm updates."""

    title: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, max_length=5000)
    severity: str | None = None
    tags: list[Annotated[str, Field(max_length=100)]] | None = Field(default=None, max_length=20)

    @model_validator(mode="after")
    def validate_fields(self):
        """Reject priorities outside the canonical application priority set."""
        if self.severity and self.severity not in PRIORITY_ALL:
            raise ValueError(f"Invalid severity. Must be one of: {PRIORITY_ALL}")
        return self
