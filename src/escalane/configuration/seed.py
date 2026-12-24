"""Reconcile YAML seed data into versioned master-data and policy tables."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from escalane.config.errors import ValidationError
from escalane.config.settings import Settings
from escalane.configuration.master_data import (
    active_dependency_count,
    lock_active_referenced_parents,
)
from escalane.configuration.policy import (
    DEFAULT_POLICY_ID,
    StepCommand,
    ensure_first_step_pages,
    normalised_target_address,
    require_default_policy,
    require_known_targets,
    validate_steps,
)
from escalane.configuration.seed_schema import (
    DeviceSeed,
    PersonSeed,
    PolicySeed,
    RoomSeed,
    Seed,
    SiteSeed,
    StepSeed,
    parse_seed,
)
from escalane.persistence.models import (
    Device,
    EscalationPolicy,
    EscalationStep,
    EscalationTarget,
    Person,
    Room,
    Site,
)

_ENV_PATTERN = re.compile(r"^\$\{([A-Z0-9_]+)\}$")


def _placeholder_name(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    match = _ENV_PATTERN.match(value.strip())
    return match.group(1) if match else None


def _resolve_placeholder(value: Any, *, allowed_name: str, resolved: Any) -> Any:
    name = _placeholder_name(value)
    if name is None:
        return value
    if name != allowed_name or resolved in (None, ""):
        raise ValidationError("Seed contains an unknown or unresolved placeholder")
    return resolved


def _reject_unplaced_placeholders(value: Any) -> None:
    if isinstance(value, str) and _placeholder_name(value) is not None:
        raise ValidationError("Seed placeholder is not allowed at this field")
    if isinstance(value, list):
        for item in value:
            _reject_unplaced_placeholders(item)
    elif isinstance(value, dict):
        for item in value.values():
            _reject_unplaced_placeholders(item)


def _copy_seed_records(key: str, value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise ValidationError(f"Seed section {key} must be a list of records")
    return [dict(item) for item in value]


def _expand_device_tokens(devices: list[dict[str, Any]], settings: Settings) -> None:
    for device in devices:
        device["device_token"] = _resolve_placeholder(
            device.get("device_token"),
            allowed_name="YEALINK_DEVICE_TOKEN",
            resolved=settings.yealink_device_token,
        )


def _expand_signal_target_addresses(targets: list[dict[str, Any]], settings: Settings) -> None:
    for target in targets:
        address = target.get("address")
        if _placeholder_name(address) is not None and target.get("channel") != "signal":
            raise ValidationError("SIGNAL_TARGET_GROUP_ID is only allowed for Signal targets")
        target["address"] = _resolve_placeholder(
            address,
            allowed_name="SIGNAL_TARGET_GROUP_ID",
            resolved=settings.signal_target_group_id,
        )


def _step_placeholder_values(settings: Settings) -> dict[str, int]:
    return {
        "ESCALATE_T1": settings.escalate_t1,
        "ESCALATE_T2": settings.escalate_t2,
        "ESCALATE_T3": settings.escalate_t3,
    }


def _expand_step_delays(steps: list[dict[str, Any]], step_values: Mapping[str, int]) -> None:
    for step in steps:
        name = _placeholder_name(step.get("after_seconds"))
        if name is not None:
            if name not in step_values:
                raise ValidationError("Unknown escalation-step placeholder")
            step["after_seconds"] = step_values[name]


def _expand_seed_records[ExpansionValue](
    data: dict[str, Any],
    key: str,
    expand: Callable[[list[dict[str, Any]], ExpansionValue], None],
    expansion_value: ExpansionValue,
) -> None:
    records = _copy_seed_records(key, data.get(key))
    expand(records, expansion_value)
    data[key] = records


def _expand_env(raw: dict[str, Any], settings: Settings) -> dict[str, Any]:
    """Resolve only the documented, field-bound seed placeholders."""
    data = dict(raw)
    if "devices" in data:
        _expand_seed_records(data, "devices", _expand_device_tokens, settings)

    if "escalation_targets" in data:
        _expand_seed_records(data, "escalation_targets", _expand_signal_target_addresses, settings)

    step_values = _step_placeholder_values(settings)
    if "escalation_steps" in data:
        _expand_seed_records(data, "escalation_steps", _expand_step_delays, step_values)

    _reject_unplaced_placeholders(data)
    return data


@dataclass(slots=True)
class _Summary:
    """How many records of one section an import adds and changes."""

    created: int = 0
    updated: int = 0


type SeedSummary = dict[str, _Summary]


async def _locked(session: AsyncSession, model: Any, condition: Any) -> Any:
    """Lock one row FOR NO KEY UPDATE.

    Imports change these rows but never delete them, so a press or a delivery record that
    refers to them (a foreign key check) does not wait for this lock. A press still waits
    for an import that renames a person or a room, because both then change the one
    dashboard revision row, and for an import that changes the pressed device.
    """
    return await session.scalar(select(model).where(condition).with_for_update(key_share=True))


def _write(session: AsyncSession, model: Any, row: Any, record: Any, summary: _Summary) -> None:
    """Insert a record with its defaults, or change only the fields that the seed names.

    A field that is left out keeps its stored value, so re-importing a seed does not
    switch a deactivated device back on. An explicit ``null`` clears an optional field.
    """
    if row is None:
        session.add(model(**record.model_dump()))
        summary.created += 1
        return
    for field, value in record.model_dump(exclude_unset=True, exclude={"id"}).items():
        setattr(row, field, value)
    if hasattr(row, "version"):
        row.version += 1
    summary.updated += 1


def _with_stored(record: Any, row: Any, *fields: str) -> dict[str, Any]:
    """Return the values a record will have after the import."""
    return {
        field: getattr(record, field)
        if row is None or field in record.model_fields_set
        else getattr(row, field)
        for field in fields
    }


async def _device_row(session: AsyncSession, device: DeviceSeed) -> Device | None:
    """Find a device by ID, so that its token can change, or else by its token."""
    by_id: Device | None = await _locked(session, Device, Device.id == device.id)
    by_token: Device | None = await _locked(
        session, Device, Device.device_token == device.device_token
    )
    if by_id is not None and by_token is not None and by_id.id != by_token.id:
        raise ValidationError(f"Device {device.id!r} uses the token of device {by_token.id!r}")
    return by_id or by_token


async def _refuse_orphans(
    session: AsyncSession, resource_name: str, records: Sequence[SiteSeed | RoomSeed | PersonSeed]
) -> None:
    """Apply the rule of the Deactivate button once every record of the seed is in place."""
    for record in records:
        if record.active:
            continue
        count = await active_dependency_count(session, resource_name, record.id)
        if count:
            raise ValidationError(
                f"{resource_name}: {record.id!r} cannot be inactive while {count} active "
                f"{'room(s)' if resource_name == 'sites' else 'device(s)'} use it"
            )


async def _upsert_master_data(
    session: AsyncSession, seed: Seed, summary: dict[str, _Summary]
) -> None:
    for site in seed.sites:
        row = await _locked(session, Site, Site.id == site.id)
        _write(session, Site, row, site, summary["sites"])
    for person in seed.persons:
        row = await _locked(session, Person, Person.id == person.id)
        _write(session, Person, row, person, summary["persons"])
    for room in seed.rooms:
        row = await _locked(session, Room, Room.id == room.id)
        await lock_active_referenced_parents(
            session, resource_name="rooms", values=_with_stored(room, row, "site_id", "active")
        )
        _write(session, Room, row, room, summary["rooms"])
    for device in seed.devices:
        row = await _device_row(session, device)
        await lock_active_referenced_parents(
            session,
            resource_name="devices",
            values=_with_stored(device, row, "person_id", "room_id", "active"),
        )
        _write(session, Device, row, device, summary["devices"])
    await session.flush()
    await _refuse_orphans(session, "sites", seed.sites)
    await _refuse_orphans(session, "people", seed.persons)
    await _refuse_orphans(session, "rooms", seed.rooms)


async def _advance_policy(session: AsyncSession, policy: PolicySeed | None) -> bool:
    """Lock the policy and give it a new version, also when only its parts change.

    An editor that is open in the console then notices that it is out of date.
    """
    row = await session.scalar(
        select(EscalationPolicy).where(EscalationPolicy.id == DEFAULT_POLICY_ID).with_for_update()
    )
    if row is None:
        name = policy.name if policy else "Default"
        session.add(EscalationPolicy(id=DEFAULT_POLICY_ID, name=name))
        await session.flush()
        return True
    if policy is not None and "name" in policy.model_fields_set:
        row.name = policy.name
    row.version += 1
    return False


def _step_commands(seed: Seed) -> tuple[StepCommand, ...]:
    return tuple(
        StepCommand(step.step_no, step.after_seconds, tuple(step.target_ids))
        for step in seed.escalation_steps
    )


async def _replace_steps(session: AsyncSession, steps: Sequence[StepSeed]) -> None:
    existing = await session.scalars(
        select(EscalationStep)
        .where(EscalationStep.policy_id == DEFAULT_POLICY_ID)
        .with_for_update()
    )
    for row in existing:
        await session.delete(row)
    await session.flush()
    session.add_all(
        EscalationStep(
            policy_id=DEFAULT_POLICY_ID,
            step_no=step.step_no,
            after_seconds=step.after_seconds,
            target_id=target_id,
        )
        for step in steps
        for target_id in step.target_ids
    )


async def _apply_policy(
    session: AsyncSession, seed: Seed, settings: Settings, summary: dict[str, _Summary]
) -> None:
    if not (seed.escalation_policy or seed.escalation_targets or seed.escalation_steps):
        return
    created = await _advance_policy(session, seed.escalation_policy)
    if seed.escalation_policy:
        summary["escalation_policy"] = _Summary(created=int(created), updated=int(not created))
    for target in seed.escalation_targets:
        target.address = normalised_target_address(
            target.id, target.channel, target.address, settings
        )
        row = await session.scalar(
            select(EscalationTarget)
            .where(EscalationTarget.id == target.id)
            .with_for_update(key_share=True)
        )
        _write(session, EscalationTarget, row, target, summary["escalation_targets"])
    await session.flush()
    if seed.escalation_steps:
        await require_known_targets(session, targets=(), steps=_step_commands(seed))
        await _replace_steps(session, seed.escalation_steps)
        await session.flush()
        summary["escalation_steps"].updated = len(seed.escalation_steps)
    await ensure_first_step_pages(session, settings)


async def apply_seed(
    session: AsyncSession, raw: dict[str, Any], settings: Settings, *, commit: bool = True
) -> SeedSummary:
    """Check a seed completely, reconcile it in one transaction and report what changed.

    ``commit=False`` rolls back at the end, so a preview runs exactly what an import runs.
    """
    seed = parse_seed(_expand_env(raw or {}, settings))
    require_default_policy(
        *([seed.escalation_policy.id] if seed.escalation_policy else []),
        *(step.policy_id for step in seed.escalation_steps),
    )
    validate_steps(_step_commands(seed))

    summary: SeedSummary = defaultdict(_Summary)
    await _upsert_master_data(session, seed, summary)
    await _apply_policy(session, seed, settings, summary)
    if commit:
        await session.commit()
    else:
        await session.rollback()
    return dict(summary)
