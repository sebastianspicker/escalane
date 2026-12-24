"""Escalation-target and schedule queries."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from escalane.persistence.models import EscalationStep, EscalationTarget

logger = logging.getLogger("escalane")


@dataclass(frozen=True, slots=True)
class PageTarget:
    """One address to page.

    These are plain values on purpose. Several targets are paged at once over one
    database session, and a failed write there makes every loaded row unreadable.
    """

    id: str
    channel: str
    address: str


async def get_escalation_targets(
    session: AsyncSession,
    policy_id: str,
    step_no: int,
) -> list[PageTarget]:
    """Fetch enabled escalation targets for a policy step."""
    rows = await session.execute(
        select(EscalationTarget.id, EscalationTarget.channel, EscalationTarget.address)
        .join(EscalationStep, EscalationStep.target_id == EscalationTarget.id)
        .where(
            EscalationStep.policy_id == policy_id,
            EscalationStep.step_no == step_no,
            EscalationTarget.enabled.is_(True),
        )
        .order_by(EscalationTarget.id)
    )
    return [PageTarget(*row) for row in rows.all()]


async def get_escalation_schedule(
    session: AsyncSession,
    policy_id: str,
) -> list[tuple[int, int]]:
    """Return each scheduled escalation step with its delay.

    Write paths reject different delays for one step. Rows saved before that check
    must not stop all paging, so the shortest delay wins and the conflict is logged.
    """
    rows = (
        await session.execute(
            select(EscalationStep.step_no, EscalationStep.after_seconds)
            .where(EscalationStep.policy_id == policy_id)
            .where(EscalationStep.step_no > 0)
            .distinct()
            .order_by(EscalationStep.step_no, EscalationStep.after_seconds)
        )
    ).all()
    schedule: dict[int, int] = {}
    for step_no, after_seconds in rows:
        if schedule.setdefault(step_no, after_seconds) != after_seconds:
            logger.error(
                "escalation_step_delays_conflict",
                extra={"policy_id": policy_id, "step_no": step_no},
            )
    return list(schedule.items())
