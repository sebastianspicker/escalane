"""Validate and atomically replace versioned escalation policies."""

from __future__ import annotations

import ipaddress
import re
from dataclasses import asdict, dataclass, replace
from typing import Literal, get_args
from urllib.parse import urlsplit

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from escalane.config.errors import ConflictError, ValidationError
from escalane.config.settings import Settings
from escalane.configuration.audit import add_admin_audit_event
from escalane.persistence.models import EscalationPolicy, EscalationStep, EscalationTarget

# The one list of notification channels; the API schema and the seed import both check it.
TargetChannel = Literal["email", "sms", "signal", "webhook"]
TARGET_CHANNELS = frozenset(get_args(TargetChannel))
# The worker reads this one policy.
DEFAULT_POLICY_ID = "default"
MAX_STEP_NO = 100
# An alarm is escalated for at most a day.
MAX_STEP_DELAY_SECONDS = 86_400
_PHONE = re.compile(r"\+[0-9]{7,15}")
_EMAIL = re.compile(r"[^@\s,;<>]+@[^@\s,;<>]+")


@dataclass(frozen=True, slots=True)
class TargetCommand:
    """Describe one escalation destination for a policy replacement."""

    id: str
    label: str
    channel: str
    address: str
    enabled: bool = True


@dataclass(frozen=True, slots=True)
class StepCommand:
    """Describe one delay and its escalation targets."""

    step_no: int
    after_seconds: int
    target_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class EscalationPolicyCommand:
    """Describe a complete versioned escalation-policy replacement."""

    policy_id: str
    name: str
    targets: tuple[TargetCommand, ...]
    steps: tuple[StepCommand, ...]


def require_default_policy(*policy_ids: str) -> None:
    """Refuse other policies: they would be stored, never used, and share their targets."""
    for policy_id in policy_ids:
        if policy_id != DEFAULT_POLICY_ID:
            raise ValidationError(
                f"Unknown escalation policy {policy_id!r}. Only {DEFAULT_POLICY_ID!r} is used."
            )


def _webhook_problem(address: str, settings: Settings) -> str | None:
    try:
        url = urlsplit(address)
        host, _port = url.hostname, url.port
    except ValueError:
        return "is not a valid URL"
    schemes = {"https", "http"} if settings.simulation_enabled else {"https"}
    if url.scheme not in schemes or not host:
        return "must be an https:// URL"
    allowed = {item.strip().lower() for item in settings.webhook_allowed_hosts.split(",")}
    if host.lower() not in allowed:
        return f"uses host {host!r}, which is not in WEBHOOK_ALLOWED_HOSTS"
    if url.username is not None or url.password is not None:
        return "must not contain a user name or password"
    try:
        public = ipaddress.ip_address(host).is_global
    except ValueError:
        return None  # A name. The worker checks its addresses before each delivery.
    return None if public else "must not use a private or local address"


def normalised_target_address(
    target_id: str, channel: str, address: str, settings: Settings
) -> str:
    """Return an address its channel can use, or explain what is wrong with it.

    A wrong address would otherwise show up only during an alarm, when nobody is paged.
    """
    address = address.strip()
    problem: str | None = None
    if not address:
        problem = "is missing"
    elif channel == "sms":
        address = re.sub(r"[\s()/-]", "", address)
        if not _PHONE.fullmatch(address):
            problem = "must be a phone number in international form, such as +4915112345678"
    elif channel == "email":
        if not _EMAIL.fullmatch(address):
            problem = "must be one email address"
    elif channel == "signal":
        # A group ID or a user name passes through; a phone number needs its country code.
        if re.search(r"\s", address) or address.isdigit():
            problem = "must be a group ID from the Signal bridge or a number that starts with +"
    elif channel == "webhook":
        problem = _webhook_problem(address, settings)
    if problem:
        raise ValidationError(f"Address of escalation target {target_id!r} {problem}")
    return address


async def ensure_first_step_pages(session: AsyncSession, settings: Settings) -> None:
    """Refuse a stored schedule that pages nobody when an alarm starts."""
    rows = (
        await session.execute(
            select(EscalationStep.step_no, EscalationTarget.enabled, EscalationTarget.channel)
            .join(EscalationTarget, EscalationTarget.id == EscalationStep.target_id)
            .where(EscalationStep.policy_id == DEFAULT_POLICY_ID)
        )
    ).all()
    first = {channel for step_no, enabled, channel in rows if step_no == 0 and enabled}
    if rows and not first:
        raise ValidationError(
            "Step 0 needs at least one enabled target. Otherwise nobody is paged when an "
            "alarm starts."
        )
    # Without any channel a policy can only be prepared. The API and the worker report
    # that at startup.
    usable = set(settings.notification_channels())
    if first and usable and not settings.simulation_enabled and not first & usable:
        raise ValidationError(
            f"Step 0 uses only {', '.join(sorted(first))}, which this server is not set up for. "
            f"Add a target for one of: {', '.join(sorted(usable))}."
        )


async def _upsert_policy(
    session: AsyncSession,
    command: EscalationPolicyCommand,
    *,
    expected_version: int | None,
) -> None:
    """Create or atomically advance the policy version before replacing its contents."""
    if expected_version == 0:
        session.add(EscalationPolicy(id=command.policy_id, name=command.name, version=1))
        try:
            await session.flush()
        except IntegrityError as exc:
            await session.rollback()
            raise ConflictError("Policy has changed since it was loaded") from exc
        return

    conditions = [EscalationPolicy.id == command.policy_id]
    if expected_version is not None:
        conditions.append(EscalationPolicy.version == expected_version)

    result = await session.execute(
        update(EscalationPolicy)
        .where(*conditions)
        .values(name=command.name, version=EscalationPolicy.version + 1)
    )
    if bool(getattr(result, "rowcount", 0)):
        return

    if expected_version is not None:
        raise ConflictError("Policy has changed since it was loaded")

    # The API upsert has no client-supplied version. Create only when no row
    # exists; a concurrent creator is retried by the caller as an update.
    session.add(EscalationPolicy(id=command.policy_id, name=command.name, version=1))
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("Policy changed while it was being updated") from exc


async def _upsert_policy_targets(session: AsyncSession, targets: tuple[TargetCommand, ...]) -> None:
    for target_in in targets:
        target = await session.get(EscalationTarget, target_in.id)
        if not target:
            session.add(
                EscalationTarget(
                    id=target_in.id,
                    label=target_in.label,
                    channel=target_in.channel,
                    address=target_in.address,
                    enabled=target_in.enabled,
                )
            )
            continue

        target.label = target_in.label
        target.channel = target_in.channel
        target.address = target_in.address
        target.enabled = target_in.enabled


def validate_steps(steps: tuple[StepCommand, ...]) -> None:
    """Reject steps that repeat a target or disagree about their delay."""
    seen_pairs: set[tuple[int, str]] = set()
    delays_by_step: dict[int, int] = {}
    for step in steps:
        if len(step.target_ids) != len(set(step.target_ids)):
            raise ValidationError(f"Duplicate target ids in step {step.step_no}")

        for target_id in step.target_ids:
            pair = (step.step_no, target_id)
            if pair in seen_pairs:
                duplicate_pair = f"step {step.step_no}, target {target_id}"
                raise ValidationError(f"Duplicate step/target pair: {duplicate_pair}")
            seen_pairs.add(pair)

        previous_delay = delays_by_step.setdefault(step.step_no, step.after_seconds)
        if previous_delay != step.after_seconds:
            raise ValidationError(
                f"Conflicting after_seconds values for step {step.step_no}: "
                f"{previous_delay} and {step.after_seconds}"
            )


async def require_known_targets(
    session: AsyncSession,
    *,
    targets: tuple[TargetCommand, ...],
    steps: tuple[StepCommand, ...],
) -> None:
    """Refuse steps that name a target which is neither submitted nor stored."""
    incoming_target_ids = {target.id for target in targets}
    referenced_target_ids = {target_id for step in steps for target_id in step.target_ids}
    if referenced_target_ids:
        existing_target_ids = set(
            await session.scalars(
                select(EscalationTarget.id).where(EscalationTarget.id.in_(referenced_target_ids))
            )
        )
        missing_target_ids = referenced_target_ids - incoming_target_ids - existing_target_ids
        if missing_target_ids:
            missing_targets = ", ".join(sorted(missing_target_ids))
            raise ValidationError(f"Unknown escalation target ids: {missing_targets}")


async def _replace_policy_steps(
    session: AsyncSession,
    *,
    policy_id: str,
    steps: tuple[StepCommand, ...],
) -> None:
    existing_steps = await session.scalars(
        select(EscalationStep).where(EscalationStep.policy_id == policy_id)
    )
    for existing_step in existing_steps:
        await session.delete(existing_step)

    for step in steps:
        for target_id in step.target_ids:
            session.add(
                EscalationStep(
                    policy_id=policy_id,
                    step_no=step.step_no,
                    after_seconds=step.after_seconds,
                    target_id=target_id,
                )
            )


class MissingTargetAddressError(ValidationError):
    """Raised when a blank address is submitted for a target that does not exist yet."""


@dataclass(frozen=True, slots=True)
class PolicyConsoleTarget:
    """Describe a target for the editor; its stored address is intentionally omitted."""

    id: str
    label: str
    channel: str
    enabled: bool


@dataclass(frozen=True, slots=True)
class PolicyConsoleView:
    """Read model of the default policy for the administrative editor."""

    name: str
    version: int
    targets: tuple[PolicyConsoleTarget, ...]
    steps: tuple[StepCommand, ...]


async def load_policy_console(session: AsyncSession) -> PolicyConsoleView:
    """Load the default policy, its targets, and its steps without target addresses."""
    policy = await session.get(EscalationPolicy, "default")
    targets = list((await session.scalars(select(EscalationTarget))).all())
    steps = list(
        (
            await session.scalars(
                select(EscalationStep)
                .where(EscalationStep.policy_id == "default")
                .order_by(EscalationStep.step_no)
            )
        ).all()
    )
    return PolicyConsoleView(
        name=policy.name if policy else "Default",
        version=policy.version if policy else 0,
        targets=tuple(
            PolicyConsoleTarget(
                id=item.id, label=item.label, channel=item.channel, enabled=item.enabled
            )
            for item in targets
        ),
        steps=tuple(
            StepCommand(
                step_no=step.step_no,
                after_seconds=step.after_seconds,
                target_ids=(step.target_id,),
            )
            for step in steps
        ),
    )


async def retain_masked_target_addresses(
    session: AsyncSession, command: EscalationPolicyCommand
) -> EscalationPolicyCommand:
    """Keep stored addresses when the browser resubmits intentionally blank masked fields."""
    targets: list[TargetCommand] = []
    for target in command.targets:
        if target.address.strip():
            targets.append(target)
            continue
        existing_target = await session.get(EscalationTarget, target.id)
        if existing_target is None:
            raise MissingTargetAddressError("New escalation targets require an address")
        if existing_target.channel != target.channel:
            raise ValidationError(
                f"Escalation target {target.id!r} needs a new address for its new channel"
            )
        targets.append(replace(target, address=existing_target.address))
    return replace(command, targets=tuple(targets))


async def apply_escalation_policy(
    session: AsyncSession,
    command: EscalationPolicyCommand,
    *,
    settings: Settings,
    expected_version: int | None = None,
    operator_name: str = "api",
    request_id: str | None = None,
) -> str:
    """Persist and audit a policy and advance its version for every successful write.

    Browser edits provide ``expected_version`` for compare-and-swap semantics;
    API upserts omit it and atomically advance the current version instead.
    """
    require_default_policy(command.policy_id)
    if not command.steps:
        raise ValidationError("An escalation policy needs at least one step")
    validate_steps(command.steps)
    command = replace(
        command,
        targets=tuple(
            replace(
                target,
                address=normalised_target_address(
                    target.id, target.channel, target.address, settings
                ),
            )
            for target in command.targets
        ),
    )
    add_admin_audit_event(
        session,
        operator_name=operator_name,
        action="update",
        resource_type="escalation_policy",
        resource_id=command.policy_id,
        changed_fields={"policy": asdict(command)},
        request_id=request_id,
    )
    await _upsert_policy(session, command, expected_version=expected_version)
    await _upsert_policy_targets(session, command.targets)
    await require_known_targets(session, targets=command.targets, steps=command.steps)
    await _replace_policy_steps(session, policy_id=command.policy_id, steps=command.steps)
    try:
        await session.flush()
        await ensure_first_step_pages(session, settings)
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("Policy references changed while it was being updated") from exc
    return command.policy_id


async def save_policy_from_console(
    session: AsyncSession,
    command: EscalationPolicyCommand,
    *,
    settings: Settings,
    expected_version: int,
    operator_name: str,
    request_id: str | None,
) -> str:
    """Apply an operator's policy edit and audit it in the same transaction.

    Raises:
        MissingTargetAddressError: A new target was submitted without an address.
    """
    command = await retain_masked_target_addresses(session, command)
    return await apply_escalation_policy(
        session,
        command,
        settings=settings,
        expected_version=expected_version,
        operator_name=operator_name,
        request_id=request_id,
    )
