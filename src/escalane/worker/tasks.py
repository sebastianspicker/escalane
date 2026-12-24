"""arq worker tasks: alarm fan-out, escalation, ACK handling, webhooks."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from functools import wraps
from typing import Any, NoReturn, Protocol, TypedDict

import httpx
from arq import Retry
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from escalane.alarms.lifecycle import load_alarm
from escalane.alarms.outbox import (
    EVENT_ALARM_ACKNOWLEDGED,
    EVENT_ALARM_CREATED,
    EVENT_ALARM_STATE_CHANGED,
    dispatch_pending_alarm_events,
    record_published_alarm_event_failure,
)
from escalane.config.settings import Settings
from escalane.notifications import targets as notification_targets
from escalane.notifications.delivery import NotificationDeliveryError, log_notification
from escalane.notifications.dispatch import STEP_AUDIT_CHANNEL, NotificationService
from escalane.notifications.recovery import (
    finished_steps,
    rearm_stale_acknowledgement_events,
    recover_open_alarm_pages,
)
from escalane.notifications.workflows import (
    deliver_acknowledgement_note,
    deliver_escalation_step,
    deliver_new_alarm,
    deliver_state_webhook,
)
from escalane.operations.worker_snapshot import publish_worker_snapshot
from escalane.persistence.models import Alarm
from escalane.providers.base import SignalGroupProvider, SmsProvider, ZammadTicketProvider
from escalane.providers.webhook import WebhookClientPool
from escalane.security.url_validation import RetryableSSRFError
from escalane.telemetry.metrics import record_event

logger = logging.getLogger("escalane")
# About six minutes of retries: waits double from 1 s and are capped at 60 s.
MAX_DELIVERY_ATTEMPTS = 12
# ARQ ends a job at its timeout and never retries it, so each task stops itself a
# little earlier. One run needs at most three provider calls in a row, 30 s each.
JOB_TIMEOUT_SECONDS = 150
_TASK_DEADLINE_SECONDS = 135
_MAX_RECOVERY_SECONDS = 100
WorkerTask = Callable[..., Coroutine[Any, Any, None]]


class JobEnqueuer(Protocol):
    """Subset of an ARQ Redis client used by worker tasks."""

    async def enqueue_job(self, name: str, *args: object, **kwargs: object) -> object | None:
        """Enqueue one job, returning its handle when accepted."""


class WorkerContext(TypedDict, total=False):
    """Resources initialized by the ARQ worker lifecycle hooks."""

    settings: Settings
    engine: AsyncEngine
    sessionmaker: async_sessionmaker[AsyncSession]
    http: httpx.AsyncClient
    redis: JobEnqueuer
    zammad: ZammadTicketProvider
    sendxms: SmsProvider
    signal: SignalGroupProvider
    webhook_pool: WebhookClientPool
    job_try: int


class _RecordedDeliveryFailure(NotificationDeliveryError):
    """Terminal failure whose telemetry was already emitted by the task body."""


async def _load_active_alarm(
    session: AsyncSession, alarm_id: uuid.UUID, *, log_extra: dict[str, Any]
) -> Alarm | None:
    """Load an alarm unless it was removed, logging a worker-side no-op condition."""
    alarm = await load_alarm(session, alarm_id)
    if not alarm:
        logger.warning("alarm_not_found", extra=log_extra)
        return None
    if alarm.deleted_at is not None:
        logger.info("alarm_deleted", extra=log_extra)
        return None
    return alarm


async def _enqueue_escalation(
    redis: JobEnqueuer, alarm_id: str, step_no: int, delay_seconds: int
) -> bool:
    """Queue one step under its fixed ID; False when that job is already waiting."""
    job = await redis.enqueue_job(
        "escalate",
        alarm_id,
        step_no,
        _defer_by=delay_seconds,
        _job_id=f"escalate:{alarm_id}:{step_no}",
    )
    return job is not None


def _seconds_since(created_at: datetime | None) -> float:
    if created_at is None:
        return 0.0
    aware = created_at if created_at.tzinfo else created_at.replace(tzinfo=UTC)
    return max(0.0, (datetime.now(UTC) - aware).total_seconds())


async def _enqueue_escalations(
    redis: JobEnqueuer,
    schedule: list[tuple[int, int]],
    *,
    alarm_id: str,
    created_at: datetime | None,
) -> None:
    """Queue every step before anything is sent, counted from the time of the alarm."""
    age = _seconds_since(created_at)
    for step_no, after_seconds in schedule:
        try:
            await _enqueue_escalation(
                redis, alarm_id, step_no, max(0, round(int(after_seconds) - age))
            )
        except Exception as exc:
            raise NotificationDeliveryError("Escalation scheduling failed") from exc
        logger.info(
            "escalation_scheduled",
            extra={"alarm_id": alarm_id, "step_no": step_no, "after_seconds": after_seconds},
        )


def _record_delivery_attempt_failure(ctx: WorkerContext, *, operation: str, alarm_id: str) -> None:
    """Expose retry versus exhausted delivery failures to logs and metrics."""
    raw_attempt = ctx.get("job_try", 1)
    attempt = raw_attempt if isinstance(raw_attempt, int) and raw_attempt > 0 else 1
    exhausted = attempt >= MAX_DELIVERY_ATTEMPTS
    event = "notification_delivery_exhausted" if exhausted else "notification_delivery_retry"
    record_event(event)
    log = logger.error if exhausted else logger.warning
    log(
        event,
        extra={"alarm_id": alarm_id, "operation": operation, "attempt": attempt},
    )


def _raise_delivery_retry(
    ctx: WorkerContext,
    *,
    operation: str,
    alarm_id: str,
    cause: Exception,
    source: Exception | None = None,
) -> NoReturn:
    """Ask ARQ to retry a transient delivery failure within its configured budget."""
    raw_attempt = ctx.get("job_try", 1)
    attempt = raw_attempt if isinstance(raw_attempt, int) and raw_attempt > 0 else 1
    _record_delivery_attempt_failure(ctx, operation=operation, alarm_id=alarm_id)
    if attempt >= MAX_DELIVERY_ATTEMPTS:
        terminal = _RecordedDeliveryFailure(str(cause))
        raise terminal from (source or cause)
    retry = Retry(defer=min(2 ** (attempt - 1), 60))
    if source is None:
        raise retry from cause
    raise retry from source


def _retry_delivery_errors(operation: str) -> Callable[[WorkerTask], WorkerTask]:
    """Give every failure of a delivery task the same bounded number of retries.

    ARQ drops a job for good on any exception except ``Retry``. A page must not
    depend on whether somebody foresaw the exception type: a database restart alone
    raises several that SQLAlchemy does not wrap.
    """

    def decorate(task: WorkerTask) -> WorkerTask:
        """Wrap one worker task without changing its externally registered identity."""

        @wraps(task)
        async def wrapped(ctx: WorkerContext, alarm_id: str, *args: Any, **kwargs: Any) -> None:
            """Retry failures and leave a durable trace when the tries are used up."""
            try:
                try:
                    async with asyncio.timeout(_TASK_DEADLINE_SECONDS):
                        await task(ctx, alarm_id, *args, **kwargs)
                except Retry, _RecordedDeliveryFailure:
                    raise
                except Exception as exc:
                    if not isinstance(exc, NotificationDeliveryError):
                        logger.exception(
                            "worker_task_failed",
                            extra={"alarm_id": alarm_id, "operation": operation},
                        )
                    _raise_delivery_retry(ctx, operation=operation, alarm_id=alarm_id, cause=exc)
            except _RecordedDeliveryFailure as failure:
                step_no = {"alarm_created": 0, "escalate": args[0] if args else None}.get(operation)
                await _record_exhausted_delivery(
                    ctx, alarm_id, operation=operation, step_no=step_no, error=failure
                )
                raise

        return wrapped

    return decorate


async def _record_exhausted_delivery(
    ctx: WorkerContext,
    alarm_id: str,
    *,
    operation: str,
    step_no: int | None,
    error: _RecordedDeliveryFailure,
) -> None:
    """Show in the alarm timeline and in the metrics that the retries have ended."""
    payload: dict[str, Any] = {"operation": operation}
    if step_no is not None:
        payload["step_no"] = step_no
    try:
        async with ctx["sessionmaker"]() as session:
            await log_notification(
                session,
                alarm_id=uuid.UUID(alarm_id),
                channel=STEP_AUDIT_CHANNEL,
                target_id=None,
                payload=payload,
                result="exhausted",
                error=str(error),
            )
    except Exception:
        logger.exception(
            "exhausted_delivery_record_failed",
            extra={"alarm_id": alarm_id, "operation": operation},
        )


async def _record_terminal_acknowledgement_failure(
    ctx: WorkerContext, alarm_id: str, error: _RecordedDeliveryFailure
) -> None:
    """Persist terminal ACK delivery failure without masking its retry outcome."""
    try:
        async with ctx["sessionmaker"]() as session:
            recorded = await record_published_alarm_event_failure(
                session,
                alarm_id=uuid.UUID(alarm_id),
                event_type=EVENT_ALARM_ACKNOWLEDGED,
                error=str(error),
            )
    except Exception:
        logger.exception(
            "alarm_acknowledgement_failure_record_failed", extra={"alarm_id": alarm_id}
        )
        return
    logger.error(
        "alarm_acknowledgement_failure_recorded",
        extra={"alarm_id": alarm_id, "outbox_events": recorded},
    )


async def _process_acknowledged_event(
    ctx: WorkerContext, alarm_id: str, payload: dict[str, Any]
) -> None:
    """Deliver one ACK event and retain terminal failures for stale-event recovery."""
    acked_by = payload.get("acknowledged_by")
    note = payload.get("note")
    try:
        await alarm_acked(
            ctx, alarm_id, str(acked_by) if acked_by else None, str(note) if note else None
        )
    except _RecordedDeliveryFailure as exc:
        await _record_terminal_acknowledgement_failure(ctx, alarm_id, exc)
        raise


async def process_alarm_event(ctx: WorkerContext, payload: dict[str, Any]) -> None:
    """Process a generic alarm event from the durable alarm outbox.

    This is the worker-side half of the alarm-event queue contract. The current
    event types are `alarm.created`, `alarm.acknowledged`, and
    `alarm.state_changed`; resolved/cancelled lifecycle updates arrive through
    `alarm.state_changed` with the new state in the payload.

    Args:
        ctx: Worker context dictionary
        payload: Event payload containing event_type and event data
    """
    event_type = payload.get("event_type")
    alarm_id = payload.get("alarm_id")

    if not event_type or not alarm_id:
        logger.warning("process_alarm_event_invalid_payload", extra={"payload": payload})
        return

    if event_type == EVENT_ALARM_CREATED:
        await alarm_created(ctx, str(alarm_id))
    elif event_type == EVENT_ALARM_ACKNOWLEDGED:
        await _process_acknowledged_event(ctx, str(alarm_id), payload)
    elif event_type == EVENT_ALARM_STATE_CHANGED:
        state = payload.get("new_state", "")
        occurred_at = payload.get("occurred_at")
        await alarm_state_changed(
            ctx, str(alarm_id), str(state), str(occurred_at) if occurred_at else None
        )
    else:
        logger.warning(
            "process_alarm_event_unknown_type",
            extra={"event_type": event_type, "alarm_id": str(alarm_id)},
        )


def _get_notification_service(ctx: WorkerContext) -> NotificationService:
    """Get notification service from worker context.

    Args:
        ctx: Worker context dictionary

    Returns:
        NotificationService instance
    """
    return NotificationService(
        zammad=ctx["zammad"],
        sendxms=ctx["sendxms"],
        signal=ctx["signal"],
        webhook_pool=ctx.get("webhook_pool"),
    )


@_retry_delivery_errors("alarm_created")
async def alarm_created(ctx: WorkerContext, alarm_id: str) -> None:
    """Schedule escalations, then perform retry-safe initial notification delivery."""
    notification = _get_notification_service(ctx)
    async with ctx["sessionmaker"]() as session:
        alarm = await _load_active_alarm(
            session, uuid.UUID(alarm_id), log_extra={"alarm_id": alarm_id}
        )
        if alarm is None:
            return
        schedule = await notification_targets.get_escalation_schedule(session, "default")
        if ctx.get("job_try", 1) > 1:
            # Later steps may have run while this job was waiting for its next try.
            done = await finished_steps(session, alarm.id)
            schedule = [(step_no, delay) for step_no, delay in schedule if step_no not in done]
        await _enqueue_escalations(
            ctx["redis"], schedule, alarm_id=alarm_id, created_at=alarm.created_at
        )
        error = await deliver_new_alarm(
            session,
            alarm,
            notification=notification,
            settings=ctx["settings"],
            alarm_id=alarm_id,
        )
        if error:
            _raise_delivery_retry(ctx, operation="alarm_created", alarm_id=alarm_id, cause=error)


@_retry_delivery_errors("escalate")
async def escalate(ctx: WorkerContext, alarm_id: str, step_no: int) -> None:
    """Execute an escalation step.

    This task is scheduled by alarm_created for future execution.
    It only sends notifications if the alarm is still in triggered state.

    Args:
        ctx: Worker context with sessionmaker, settings, and connectors
        alarm_id: UUID string of the alarm
        step_no: Escalation step number to execute
    """
    settings = ctx["settings"]
    notification = _get_notification_service(ctx)
    extra = {"alarm_id": alarm_id, "step_no": step_no}
    async with ctx["sessionmaker"]() as session:
        alarm = await _load_active_alarm(session, uuid.UUID(alarm_id), log_extra=extra)
        if alarm is None:
            return
        try:
            await deliver_escalation_step(
                session,
                alarm,
                notification=notification,
                step_no=step_no,
                settings=settings,
                alarm_id=alarm_id,
            )
        except NotificationDeliveryError as exc:
            _raise_delivery_retry(
                ctx,
                operation=f"escalate:{step_no}",
                alarm_id=alarm_id,
                cause=exc,
            )


@_retry_delivery_errors("alarm_acked")
async def alarm_acked(
    ctx: WorkerContext, alarm_id: str, acked_by: str | None = None, note: str | None = None
) -> None:
    """Deliver an alarm acknowledgment note to its Zammad ticket."""
    notification = _get_notification_service(ctx)
    async with ctx["sessionmaker"]() as session:
        alarm = await _load_active_alarm(
            session, uuid.UUID(alarm_id), log_extra={"alarm_id": alarm_id}
        )
        if alarm is None:
            return
        delivery_error = await deliver_acknowledgement_note(
            session,
            alarm,
            notification=notification,
            acked_by=acked_by,
            note=note,
            alarm_id=alarm_id,
        )
        if delivery_error is not None:
            _raise_delivery_retry(
                ctx,
                operation="alarm_acked",
                alarm_id=alarm_id,
                cause=delivery_error,
            )


@_retry_delivery_errors("alarm_state_changed")
async def alarm_state_changed(
    ctx: WorkerContext, alarm_id: str, state: str, occurred_at: str | None = None
) -> None:
    """Send state-change webhook callbacks with retry and audit logging.

    Args:
        ctx: Worker context with settings, sessionmaker and HTTP client
        alarm_id: UUID string of the alarm
        state: New alarm state value
        occurred_at: ISO time of the state change; absent in jobs queued by older versions
    """
    settings = ctx["settings"]
    if not settings.is_webhook_enabled():
        return

    extra = {"alarm_id": alarm_id, "state": state, "channel": "webhook"}
    async with ctx["sessionmaker"]() as session:
        alarm = await _load_active_alarm(session, uuid.UUID(alarm_id), log_extra=extra)
        if alarm is None:
            return
        try:
            await deliver_state_webhook(
                session,
                alarm,
                state=state,
                settings=settings,
                http=ctx["http"],
                webhook_client_pool=ctx.get("webhook_pool"),
                occurred_at=occurred_at,
            )
        except RetryableSSRFError as exc:
            _raise_delivery_retry(
                ctx,
                operation=f"alarm_state_changed:{state}",
                alarm_id=alarm_id,
                cause=NotificationDeliveryError("Webhook DNS resolution failed"),
                source=exc,
            )
        except NotificationDeliveryError as exc:
            _raise_delivery_retry(
                ctx, operation=f"alarm_state_changed:{state}", alarm_id=alarm_id, cause=exc
            )


async def _requeue_lost_pages(ctx: WorkerContext) -> None:
    """Rebuild lost paging work; a failure here must not hold back pending events."""
    try:
        async with ctx["sessionmaker"]() as session:
            pending = await recover_open_alarm_pages(session)
        for step in pending:
            alarm_id = str(step.alarm_id)
            if await _enqueue_escalation(ctx["redis"], alarm_id, step.step_no, step.delay_seconds):
                logger.warning(
                    "lost_escalation_requeued",
                    extra={"alarm_id": alarm_id, "step_no": step.step_no},
                )
    except Exception:
        logger.exception("open_alarm_page_recovery_failed")


async def recover_incomplete_alarm_events(ctx: WorkerContext) -> None:
    """Rebuild lost pages, rearm stale ACK work, and publish pending lifecycle events."""
    sessionmaker = ctx["sessionmaker"]
    redis = ctx["redis"]
    settings = ctx["settings"]

    try:
        await _requeue_lost_pages(ctx)
        async with sessionmaker() as session:
            zammad = ctx.get("zammad")
            if zammad is not None and zammad.enabled():
                rearmed = await rearm_stale_acknowledgement_events(
                    session, limit=settings.recovery_event_limit
                )
                if rearmed:
                    logger.warning("stale_alarm_acknowledgements_rearmed", extra={"count": rearmed})

            published = await dispatch_pending_alarm_events(
                session,
                redis,
                logger=logger,
                limit=settings.recovery_event_limit,
                batch_size=settings.outbox_batch_size,
                budget_seconds=min(settings.recovery_budget_seconds, _MAX_RECOVERY_SECONDS),
            )
            if published:
                logger.info("alarm_event_outbox_recovered", extra={"published": published})
    finally:
        await publish_worker_heartbeat(ctx)


async def publish_worker_heartbeat(ctx: WorkerContext) -> None:
    """Publish best-effort worker liveness without affecting delivery work."""
    redis = ctx.get("redis")
    engine = ctx.get("engine")
    if redis is None or engine is None:
        return
    try:
        await publish_worker_snapshot(redis, engine)
    except Exception:
        logger.exception("worker_snapshot_publish_failed")
