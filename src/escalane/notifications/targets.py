"""Escalation-target and schedule queries."""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from escalane.persistence.models import EscalationStep, EscalationTarget

logger = logging.getLogger("escalane")


async def get_escalation_targets(
    session: AsyncSession,
    policy_id: str,
    step_no: int,
) -> list[EscalationTarget]:
    """Fetch enabled escalation targets for a policy step."""
    steps = (
        await session.scalars(
            select(EscalationStep)
            .options(selectinload(EscalationStep.target))
            .where(EscalationStep.policy_id == policy_id)
            .where(EscalationStep.step_no == step_no)
            .order_by(EscalationStep.target_id)
        )
    ).all()
    return [step.target for step in steps if step.target is not None and step.target.enabled]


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
