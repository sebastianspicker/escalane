"""Tell for open alarms who has been paged, what failed, and who is next."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from escalane.persistence.models import Alarm, AlarmNotification, EscalationStep, EscalationTarget

_STEP_KEY = "step:"
# Lost pages are rebuilt for alarms up to this age; older ones need a person to look.
PAGE_RECOVERY_MAX_AGE = timedelta(hours=24)


@dataclass(slots=True)
class PageProgress:
    """What happened to one contact of a step. Without a result nobody has tried yet."""

    label: str
    channel: str
    result: str | None = None
    at: datetime | None = None


@dataclass(slots=True)
class StepProgress:
    """One step of the escalation as it applies to one alarm."""

    step_no: int
    due_at: datetime
    pages: dict[str, PageProgress] = field(default_factory=dict)

    @property
    def tried(self) -> bool:
        """Return whether anybody of this step was paged or attempted."""
        return any(page.result for page in self.pages.values())

    @property
    def settled(self) -> bool:
        """Return whether every contact of this step has a final result."""
        return all(
            page.result not in {None, "error", "pending", "exhausted"}
            for page in self.pages.values()
        )


def _aware(value: datetime) -> datetime:
    """SQLite returns naive UTC timestamps; PostgreSQL returns aware ones."""
    return value if value.tzinfo else value.replace(tzinfo=UTC)


async def _planned_steps(
    session: AsyncSession, policy_id: str
) -> dict[int, tuple[int, list[tuple[str, str, str]]]]:
    """Map each step to its shortest delay and its enabled contacts."""
    steps: dict[int, tuple[int, list[tuple[str, str, str]]]] = {}
    for step_no, after_seconds, target_id, label, channel in (
        await session.execute(
            select(
                EscalationStep.step_no,
                EscalationStep.after_seconds,
                EscalationTarget.id,
                EscalationTarget.label,
                EscalationTarget.channel,
            )
            .join(EscalationTarget, EscalationTarget.id == EscalationStep.target_id)
            .where(EscalationStep.policy_id == policy_id, EscalationTarget.enabled.is_(True))
            .order_by(EscalationStep.step_no, EscalationTarget.label, EscalationTarget.id)
        )
    ).all():
        delay, contacts = steps.get(step_no, (after_seconds, []))
        # The first page goes out at once, whatever delay is stored with step 0.
        steps[step_no] = (
            min(delay, after_seconds) if step_no else 0,
            [*contacts, (target_id, label, channel)],
        )
    return steps


async def escalation_progress(
    session: AsyncSession, alarms: Sequence[Alarm], *, policy_id: str = "default"
) -> dict[uuid.UUID, list[StepProgress]]:
    """Return the steps of each alarm in order: the current policy plus what was sent.

    A contact who was paged stays visible after a policy change removed them. One page
    that went out counts more than failed attempts before or after it.
    """
    if not alarms:
        return {}
    planned = await _planned_steps(session, policy_id)
    created = {alarm.id: _aware(alarm.created_at) for alarm in alarms}
    # Every alarm gets an entry, also when there is no policy at all.
    progress: dict[uuid.UUID, dict[int, StepProgress]] = {alarm_id: {} for alarm_id in created}
    for alarm_id, created_at in created.items():
        for step_no, (delay, contacts) in planned.items():
            progress[alarm_id][step_no] = StepProgress(
                step_no,
                created_at + timedelta(seconds=delay),
                {target: PageProgress(label, channel) for target, label, channel in contacts},
            )

    last_at = func.max(AlarmNotification.created_at)
    attempts = await session.execute(
        select(
            AlarmNotification.alarm_id,
            AlarmNotification.logical_delivery_key,
            AlarmNotification.target_id,
            EscalationTarget.label,
            AlarmNotification.channel,
            AlarmNotification.result,
            last_at,
        )
        .join(EscalationTarget, EscalationTarget.id == AlarmNotification.target_id)
        .where(
            AlarmNotification.alarm_id.in_(list(created)),
            AlarmNotification.logical_delivery_key.like(f"{_STEP_KEY}%"),
        )
        .group_by(
            AlarmNotification.alarm_id,
            AlarmNotification.logical_delivery_key,
            AlarmNotification.target_id,
            EscalationTarget.label,
            AlarmNotification.channel,
            AlarmNotification.result,
        )
        .order_by(last_at)
    )
    for alarm_id, key, target_id, label, channel, result, at in attempts.all():
        number = key.removeprefix(_STEP_KEY)
        if not number.isdigit():
            continue
        steps, at = progress[alarm_id], _aware(at)
        step = steps.setdefault(int(number), StepProgress(int(number), at))
        page = step.pages.setdefault(target_id, PageProgress(label, channel))
        if page.result != "ok":
            page.result, page.at = result or "pending", at
    return {
        alarm_id: [steps[number] for number in sorted(steps)]
        for alarm_id, steps in progress.items()
    }
