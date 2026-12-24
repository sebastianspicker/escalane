"""Recover notification work from what PostgreSQL knows about each alarm."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import String, and_, cast, exists, func, literal, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from escalane.alarms.outbox import EVENT_ALARM_ACKNOWLEDGED, EVENT_ALARM_CREATED
from escalane.persistence.models import (
    Alarm,
    AlarmEventOutbox,
    AlarmNotification,
    AlarmStatus,
    EscalationStep,
    EscalationTarget,
)

ACK_EVENT_REPLAY_STALE_SECONDS = 600
ACK_EVENT_REPLAY_MAX_AGE = timedelta(days=7)
# Lost pages are rebuilt for alarms up to this age; older ones need a person to look.
PAGE_RECOVERY_MAX_AGE = timedelta(hours=24)
# The regular job gets this long before a due page counts as lost.
PAGE_RECOVERY_GRACE = timedelta(minutes=2)
# Waiting time after a failed round. It grows with the age of the alarm.
PAGE_RECOVERY_MIN_INTERVAL = timedelta(minutes=10)
PAGE_RECOVERY_MAX_ALARMS = 200
_FINAL_RESULTS = frozenset({"ok", "permanent_error", "skipped"})


@dataclass(frozen=True, slots=True)
class PendingEscalation:
    """One escalation step of an open alarm that still has someone to page."""

    alarm_id: uuid.UUID
    step_no: int
    delay_seconds: int


def _aware(value: datetime) -> datetime:
    """SQLite returns naive UTC timestamps; PostgreSQL returns aware ones."""
    return value if value.tzinfo else value.replace(tzinfo=UTC)


async def _enabled_targets_by_step(
    session: AsyncSession, policy_id: str
) -> dict[int, tuple[int, set[str]]]:
    """Map each step to its shortest delay and its enabled targets."""
    steps: dict[int, tuple[int, set[str]]] = {}
    for step_no, after_seconds, target_id in (
        await session.execute(
            select(EscalationStep.step_no, EscalationStep.after_seconds, EscalationStep.target_id)
            .join(EscalationTarget, EscalationTarget.id == EscalationStep.target_id)
            .where(EscalationStep.policy_id == policy_id, EscalationTarget.enabled.is_(True))
        )
    ).all():
        delay, targets = steps.get(step_no, (after_seconds, set()))
        steps[step_no] = (min(delay, after_seconds), targets | {target_id})
    return steps


async def _attempts(
    session: AsyncSession, alarm_ids: Sequence[uuid.UUID], steps: Iterable[int]
) -> tuple[dict[tuple[uuid.UUID, str], set[str]], dict[tuple[uuid.UUID, str], datetime]]:
    """Return the finished targets and the time of the last attempt per alarm and step."""
    finished: dict[tuple[uuid.UUID, str], set[str]] = defaultdict(set)
    last_attempt: dict[tuple[uuid.UUID, str], datetime] = {}
    for alarm_id, key, target_id, result, attempted_at in (
        await session.execute(
            select(
                AlarmNotification.alarm_id,
                AlarmNotification.logical_delivery_key,
                AlarmNotification.target_id,
                AlarmNotification.result,
                func.max(AlarmNotification.created_at),
            )
            .where(
                AlarmNotification.alarm_id.in_(alarm_ids),
                AlarmNotification.logical_delivery_key.in_([f"step:{no}" for no in steps]),
            )
            .group_by(
                AlarmNotification.alarm_id,
                AlarmNotification.logical_delivery_key,
                AlarmNotification.target_id,
                AlarmNotification.result,
            )
        )
    ).all():
        identity = (alarm_id, key)
        if target_id is not None and result in _FINAL_RESULTS:
            finished[identity].add(target_id)
        attempted_at = _aware(attempted_at)
        last_attempt[identity] = max(last_attempt.get(identity, attempted_at), attempted_at)
    return finished, last_attempt


async def finished_steps(
    session: AsyncSession, alarm_id: uuid.UUID, *, policy_id: str = "default"
) -> set[int]:
    """Return the steps of one alarm that have nobody left to page."""
    steps = await _enabled_targets_by_step(session, policy_id)
    finished, _ = await _attempts(session, [alarm_id], steps)
    return {no for no, (_, targets) in steps.items() if targets <= finished[alarm_id, f"step:{no}"]}


async def recover_open_alarm_pages(
    session: AsyncSession, *, policy_id: str = "default", now: datetime | None = None
) -> list[PendingEscalation]:
    """Find open alarms that still owe someone a page and make their work due again.

    ``published_at`` only says that Redis accepted a job. If Redis loses its data, a
    job expires, or every retry fails, PostgreSQL still knows the alarm, the policy,
    and each delivery, so the missing work follows from those three.

    A lost first page is made due by reopening its ``alarm.created`` event. Later
    steps are returned for the caller to enqueue under their usual job IDs. Both are
    harmless while the regular job still exists, because ARQ refuses a known ID.
    """
    now = now or datetime.now(UTC)
    steps = await _enabled_targets_by_step(session, policy_id)
    alarms = (
        await session.execute(
            select(Alarm.id, Alarm.created_at)
            .where(
                Alarm.status == AlarmStatus.TRIGGERED,
                Alarm.deleted_at.is_(None),
                Alarm.created_at >= now - PAGE_RECOVERY_MAX_AGE,
            )
            .order_by(Alarm.created_at.desc())
            .limit(PAGE_RECOVERY_MAX_ALARMS)
        )
    ).all()
    if not steps or not alarms:
        await session.commit()
        return []

    finished, last_attempt = await _attempts(session, [alarm_id for alarm_id, _ in alarms], steps)

    first_pages: list[uuid.UUID] = []
    escalations: list[PendingEscalation] = []
    for alarm_id, created_at in alarms:
        age = now - _aware(created_at)
        interval = max(PAGE_RECOVERY_MIN_INTERVAL, age / 4)
        for step_no, (after_seconds, targets) in sorted(steps.items()):
            identity = (alarm_id, f"step:{step_no}")
            if targets <= finished[identity]:
                continue
            overdue = age - timedelta(seconds=after_seconds)
            if step_no > 0 and overdue < timedelta(0):
                escalations.append(
                    PendingEscalation(alarm_id, step_no, int(-overdue.total_seconds()))
                )
                continue
            attempted = last_attempt.get(identity)
            if overdue < PAGE_RECOVERY_GRACE or (attempted and now - attempted < interval):
                continue
            if step_no == 0:
                first_pages.append(alarm_id)
            else:
                escalations.append(PendingEscalation(alarm_id, step_no, 0))

    if first_pages:
        await session.execute(
            update(AlarmEventOutbox)
            .where(
                AlarmEventOutbox.alarm_id.in_(first_pages),
                AlarmEventOutbox.event_type == EVENT_ALARM_CREATED,
                AlarmEventOutbox.published_at <= now - PAGE_RECOVERY_GRACE,
            )
            .values(published_at=None)
            .execution_options(synchronize_session=False)
        )
    await session.commit()
    return escalations


async def rearm_stale_acknowledgement_events(
    session: AsyncSession,
    *,
    limit: int = 500,
) -> int:
    """Reopen stale ACK events that still need a Zammad acknowledgement note.

    A note is a courtesy to the help desk, so the attempts end after a week.
    """
    now = datetime.now(UTC)
    cutoff = now - timedelta(seconds=ACK_EVENT_REPLAY_STALE_SECONDS)
    completed = aliased(AlarmNotification)
    current_delivery_key = literal("ack_update:") + cast(Alarm.zammad_ticket_id, String)
    has_terminal_delivery = exists(
        select(1).where(
            completed.alarm_id == AlarmEventOutbox.alarm_id,
            completed.channel == "zammad",
            completed.target_id.is_(None),
            completed.result.in_(("ok", "permanent_error")),
            or_(
                completed.logical_delivery_key == current_delivery_key,
                and_(
                    completed.logical_delivery_key.is_(None),
                    completed.payload["action"].as_string() == "ack_update",
                    completed.payload["ticket_id"].as_integer() == Alarm.zammad_ticket_id,
                ),
            ),
        )
    )
    rows = (
        await session.scalars(
            select(AlarmEventOutbox)
            .join(Alarm, Alarm.id == AlarmEventOutbox.alarm_id)
            .where(
                AlarmEventOutbox.event_type == EVENT_ALARM_ACKNOWLEDGED,
                AlarmEventOutbox.published_at <= cutoff,
                AlarmEventOutbox.created_at >= now - ACK_EVENT_REPLAY_MAX_AGE,
                Alarm.zammad_ticket_id.is_not(None),
                Alarm.deleted_at.is_(None),
                ~has_terminal_delivery,
            )
            .order_by(AlarmEventOutbox.published_at, AlarmEventOutbox.id)
            .limit(limit)
        )
    ).all()
    for event in rows:
        event.published_at = None
    await session.commit()
    return len(rows)
