"""Define validated API request and response payloads."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any

from pydantic import (
    AfterValidator,
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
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


def _utc_if_naive(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


# PostgreSQL cannot store NUL.
FreeText = Annotated[str, AfterValidator(_without_nul)]
# A time without an offset means UTC, whatever zone the server runs in.
UtcDatetime = Annotated[datetime, AfterValidator(_utc_if_naive)]
# A blank name or ID is never meant.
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

    @field_validator("meta")
    @classmethod
    def drop_token_digest(cls, value: dict[str, Any]) -> dict[str, Any]:
        """Hide the hash of the device token (older versions) and of the responder's page."""
        return {k: item for k, item in value.items() if k not in {"idempotency", "ack_browser"}}


class _StrictIn(BaseModel):
    """Reject unknown fields: a misspelt one would otherwise be lost without a word."""

    model_config = ConfigDict(extra="forbid")


ActorName = Annotated[FreeText | None, Field(max_length=120)]
# Acknowledgements call this field acked_by, the other transitions call it actor.
AckedBy = Annotated[ActorName, Field(validation_alias=AliasChoices("acked_by", "actor"))]
TransitionNote = Annotated[FreeText | None, Field(max_length=2000)]


class AckIn(_StrictIn):
    acked_by: AckedBy = None
    note: TransitionNote = None


class TransitionIn(_StrictIn):
    actor: ActorName = None
    note: TransitionNote = None


class DeviceUpsertIn(_StrictIn):
    """Only the fields that are sent change a known device; ``null`` clears one."""

    device_token: StoredText
    id: StoredText | None = None
    vendor: StoredText = "yealink"
    model_family: StoredText = "T5"
    mac: StoredText | None = None
    account_ext: StoredText | None = None
    person_id: StoredText | None = None
    room_id: StoredText | None = None


class TargetIn(_StrictIn):
    id: StoredText
    label: StoredText
    channel: TargetChannel
    address: str = Field(max_length=1000)
    enabled: bool = True


class StepIn(_StrictIn):
    step_no: int = Field(ge=0, le=MAX_STEP_NO)
    after_seconds: int = Field(ge=0, le=MAX_STEP_DELAY_SECONDS)
    target_ids: list[StoredText] = Field(min_length=1)


class EscalationPolicyIn(_StrictIn):
    """A complete policy. Every request replaces all steps, so none may be left out."""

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


class AlarmNoteIn(_StrictIn):
    """Input schema for creating an alarm note."""

    note: Annotated[
        FreeText, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)
    ]
    created_by: ActorName = None


class AlarmNoteOut(BaseModel):
    """Output schema for alarm notes."""

    id: uuid.UUID
    alarm_id: uuid.UUID
    created_at: datetime
    created_by: str | None
    note: str
    note_type: str

    model_config = {"from_attributes": True}


class BulkAckIn(_StrictIn):
    alarm_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    acked_by: AckedBy = None
    note: TransitionNote = None


class BulkTransitionIn(_StrictIn):
    alarm_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    actor: ActorName = None
    note: TransitionNote = None


class BulkOperationOut(BaseModel):
    """``conflicts`` lists the unchanged alarms whose state does not allow the action."""

    requested: int
    changed: int
    unchanged: int
    missing: list[uuid.UUID] = Field(default_factory=list)
    conflicts: list[uuid.UUID] = Field(default_factory=list)


class ExportFormat(StrEnum):
    """Supported export formats."""

    JSON = "json"
    CSV = "csv"


class AlarmFilterIn(_StrictIn):
    """Common optional filters for list and export alarm requests."""

    status: AlarmStatus | None = None
    severity: FreeText | None = None
    person_id: FreeText | None = None
    room_id: FreeText | None = None
    site_id: FreeText | None = None
    device_id: FreeText | None = None
    source: FreeText | None = None
    created_after: UtcDatetime | None = None
    created_before: UtcDatetime | None = None


class AlarmPatchSchema(_StrictIn):
    """Schema for partial alarm updates."""

    title: Annotated[FreeText | None, Field(max_length=500)] = None
    description: Annotated[FreeText | None, Field(max_length=5000)] = None
    severity: str | None = None
    tags: list[Annotated[FreeText, Field(max_length=100)]] | None = Field(
        default=None, max_length=20
    )

    @model_validator(mode="after")
    def validate_fields(self):
        """Reject priorities outside the canonical application priority set."""
        if self.severity is not None and self.severity not in PRIORITY_ALL:
            raise ValueError(f"Invalid severity. Must be one of: {PRIORITY_ALL}")
        return self
