"""Strict shape of a seed file: a typo or wrong type is an error, never a silent default."""

from __future__ import annotations

from typing import Annotated, Any

import pydantic
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints

from escalane.config.errors import ValidationError
from escalane.configuration.policy import MAX_STEP_DELAY_SECONDS, MAX_STEP_NO, TargetChannel

_FLAGS = {
    "1": True,
    "true": True,
    "yes": True,
    "on": True,
    "0": False,
    "false": False,
    "no": False,
    "off": False,
}


def _flag(value: Any) -> bool:
    """Accept the usual spellings; a blank or misspelt flag must not decide anything."""
    if isinstance(value, bool):
        return value
    flag = _FLAGS.get(str(value).strip().lower())
    if flag is None:
        raise ValueError("must be true or false")
    return flag


def _storable(value: str) -> str:
    if "\x00" in value:
        raise ValueError("must not contain NUL characters")
    return value


Flag = Annotated[bool, BeforeValidator(_flag)]
Text = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=1000),
    pydantic.AfterValidator(_storable),
]


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SiteSeed(_Record):
    id: Text
    name: Text
    active: Flag = True


class RoomSeed(_Record):
    id: Text
    site_id: Text
    label: Text
    floor: Text | None = None
    notes: Text | None = None
    active: Flag = True


class PersonSeed(_Record):
    id: Text
    display_name: Text
    role: Text | None = None
    phone_mobile: Text | None = None
    phone_ext: Text | None = None
    active: Flag = True


class DeviceSeed(_Record):
    id: Text
    device_token: Text
    vendor: Text = "yealink"
    model_family: Text = "T5"
    mac: Text | None = None
    account_ext: Text | None = None
    person_id: Text | None = None
    room_id: Text | None = None
    active: Flag = True


class PolicySeed(_Record):
    id: Text = "default"
    name: Text = "Default"


class TargetSeed(_Record):
    id: Text
    label: Text
    channel: TargetChannel
    address: Text
    enabled: Flag = True


class StepSeed(_Record):
    policy_id: Text = "default"
    step_no: int = Field(ge=0, le=MAX_STEP_NO)
    after_seconds: int = Field(ge=0, le=MAX_STEP_DELAY_SECONDS)
    target_ids: list[Text] = Field(min_length=1)


class Seed(_Record):
    """Every section is optional; an import changes only what it names."""

    sites: list[SiteSeed] = Field(default_factory=list)
    rooms: list[RoomSeed] = Field(default_factory=list)
    persons: list[PersonSeed] = Field(default_factory=list)
    devices: list[DeviceSeed] = Field(default_factory=list)
    escalation_policy: PolicySeed | None = None
    escalation_targets: list[TargetSeed] = Field(default_factory=list)
    escalation_steps: list[StepSeed] = Field(default_factory=list)


def _location(parts: tuple[int | str, ...]) -> str:
    text = ""
    for part in parts:
        text += f"[{part + 1}]" if isinstance(part, int) else f"{'.' if text else ''}{part}"
    return text


def parse_seed(data: dict[str, Any]) -> Seed:
    """Validate expanded seed data and name the first problems by section, entry and field."""
    # A section with a heading but no entries is empty, not wrong.
    present = {key: value for key, value in data.items() if value is not None}
    try:
        return Seed.model_validate(present)
    except pydantic.ValidationError as exc:
        # Only location and rule: the rejected value can be a device token.
        problems = [
            f"{_location(error['loc'])}: "
            + (
                "must be text, write it in quotes"
                if error["type"] == "string_type"
                else error["msg"].removeprefix("Value error, ")
            )
            for error in exc.errors(include_input=False, include_url=False, include_context=False)
        ]
        more = f" (and {len(problems) - 5} more)" if len(problems) > 5 else ""
        raise ValidationError("Invalid seed. " + "; ".join(problems[:5]) + more) from None
