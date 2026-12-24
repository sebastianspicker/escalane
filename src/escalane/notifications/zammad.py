"""Zammad workflows with durable notification-audit outcomes."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any
from weakref import WeakValueDictionary

from sqlalchemy.ext.asyncio import AsyncSession

from escalane.notifications import delivery as notification_delivery
from escalane.persistence.models import Alarm
from escalane.providers.base import ZammadTicketProvider
from escalane.telemetry.metrics import observe_latency

logger = logging.getLogger("escalane")
# The first page and a due escalation step can want the ticket at the same moment.
# Both run in the one worker process, so a local lock is enough.
_ticket_locks: WeakValueDictionary[uuid.UUID, asyncio.Lock] = WeakValueDictionary()
# Tickets that exist in Zammad while the database could not record them. The next try
# records them instead of opening another one.
_unrecorded_tickets: dict[uuid.UUID, int] = {}


async def create_ticket(
    session: AsyncSession,
    alarm: Alarm,
    zammad: ZammadTicketProvider,
    ticket_payload: dict[str, Any],
) -> int | None:
    """Create at most one ticket per alarm and return its ID."""
    lock = _ticket_locks.setdefault(alarm.id, asyncio.Lock())
    async with lock:
        return await _create_ticket(session, alarm, zammad, ticket_payload)


async def _create_ticket(
    session: AsyncSession,
    alarm: Alarm,
    zammad: ZammadTicketProvider,
    ticket_payload: dict[str, Any],
) -> int | None:
    """Create a ticket unless a terminal outcome is already on record."""
    # A failed write makes the loaded alarm unreadable.
    alarm_id = alarm.id
    prior = await notification_delivery.completed_notification(
        session,
        alarm_id=alarm_id,
        channel="zammad",
        target_id=None,
        payload_matches={"action": "create_ticket"},
    )
    if prior is not None:
        ticket_id = prior.payload.get("ticket_id") if prior.result == "ok" else None
        return ticket_id if type(ticket_id) is int else None
    try:
        started_at = time.monotonic()
        try:
            if alarm_id not in _unrecorded_tickets:
                _unrecorded_tickets[alarm_id] = await zammad.create_ticket(ticket_payload)
        finally:
            observe_latency("provider_delivery", time.monotonic() - started_at)
    except Exception as error:
        safe_error = notification_delivery.safe_delivery_error(error)
        logger.error(
            "zammad_create_ticket_failed",
            extra={"alarm_id": str(alarm_id), "error": safe_error},
        )
        await notification_delivery.log_notification(
            session,
            alarm_id=alarm_id,
            channel="zammad",
            target_id=None,
            payload={"action": "create_ticket"},
            result=(
                "error"
                if notification_delivery.is_retryable_delivery_error(error)
                else "permanent_error"
            ),
            error=safe_error,
        )
        if notification_delivery.is_retryable_delivery_error(error):
            raise notification_delivery.NotificationDeliveryError(
                "Zammad ticket creation failed"
            ) from error
        return None
    ticket_id = _unrecorded_tickets[alarm_id]
    await notification_delivery.log_notification(
        session,
        alarm_id=alarm_id,
        channel="zammad",
        target_id=None,
        payload={"action": "create_ticket", "ticket_id": ticket_id},
        result="ok",
    )
    _unrecorded_tickets.pop(alarm_id, None)
    return ticket_id


async def add_ack_note(
    session: AsyncSession,
    alarm_id: uuid.UUID,
    ticket_id: int,
    acked_by: str | None,
    acked_at: Any,
    note: str | None,
    zammad: ZammadTicketProvider,
) -> bool:
    """Add an acknowledgment note, retaining the existing retry contract."""
    if await notification_delivery.completed_notification(
        session,
        alarm_id=alarm_id,
        channel="zammad",
        target_id=None,
        payload_matches={"action": "ack_update", "ticket_id": ticket_id},
    ):
        return True

    subject, body = notification_delivery.zammad_ack_note(acked_by, acked_at, note)
    try:
        started_at = time.monotonic()
        try:
            await zammad.add_internal_note(ticket_id, subject=subject, body=body)
        finally:
            observe_latency("provider_delivery", time.monotonic() - started_at)
    except Exception as error:
        retryable = notification_delivery.is_retryable_delivery_error(error)
        safe_error = notification_delivery.safe_delivery_error(error)
        logger.error(
            "zammad_ack_note_failed",
            extra={"ticket_id": ticket_id, "error": safe_error},
        )
        await notification_delivery.log_notification(
            session,
            alarm_id=alarm_id,
            channel="zammad",
            target_id=None,
            payload={"action": "ack_update", "ticket_id": ticket_id},
            result="error" if retryable else "permanent_error",
            error=safe_error,
        )
        return not retryable
    await notification_delivery.log_notification(
        session,
        alarm_id=alarm_id,
        channel="zammad",
        target_id=None,
        payload={"action": "ack_update", "ticket_id": ticket_id},
        result="ok",
    )
    return True
