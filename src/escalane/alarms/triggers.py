"""Alarm intake: one stored alarm for every button press that needs one."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from arq.connections import ArqRedis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from escalane.alarms.outbox import (
    EVENT_ALARM_CREATED,
    EVENT_ALARM_STATE_CHANGED,
    dispatch_pending_alarm_events,
    has_pending_alarm_events,
    new_outbox_event,
)
from escalane.alarms.severity import DEFAULT_SEVERITY
from escalane.config.settings import Settings
from escalane.persistence.models import (
    Alarm,
    AlarmEventOutbox,
    AlarmStatus,
    Device,
    Person,
    Room,
    Site,
)
from escalane.runtime.rate_limit import rate_limit_key
from escalane.runtime.redis_atomic import increment_with_expiry

logger = logging.getLogger("escalane")

# A second press within this time belongs to the same open alarm.
DUPLICATE_WINDOW = timedelta(seconds=30)
_MAX_EVENT_LENGTH = 200
_MAX_USER_AGENT_LENGTH = 500


@dataclass(kw_only=True)
class TriggerResult:
    """Outcome of a trigger operation."""

    success: bool = True
    alarm_id: uuid.UUID | None = None
    status: AlarmStatus | None = None
    is_duplicate: bool = False
    error_code: int | None = None
    error_message: str | None = None

    @classmethod
    def ok(
        cls, alarm_id: uuid.UUID, status: AlarmStatus, is_duplicate: bool = False
    ) -> TriggerResult:
        """Create a successful result, including duplicate-trigger state."""
        return cls(success=True, alarm_id=alarm_id, status=status, is_duplicate=is_duplicate)

    @classmethod
    def error(cls, code: int, message: str) -> TriggerResult:
        """Create a failed result without raising across the ingress boundary."""
        return cls(success=False, error_code=code, error_message=message)


@dataclass(frozen=True, slots=True)
class _StoredAlarm:
    """The committed alarm behind a press, kept apart from the ORM session."""

    alarm_id: uuid.UUID
    status: AlarmStatus
    is_duplicate: bool


def _hash_token_for_logging(token: str) -> str:
    """Create a safe hash of the token for logging purposes."""
    return hashlib.sha256(token.encode()).hexdigest()[:16]


def _storable(text: str, limit: int) -> str:
    """Keep caller-supplied text from failing the write: PostgreSQL rejects NUL."""
    return text.replace("\x00", "")[:limit]


def _now() -> datetime:
    return datetime.now(UTC)


def _initial_alarm_outbox_events(alarm: Alarm) -> list[AlarmEventOutbox]:
    """Build the ordered lifecycle events persisted with a new alarm."""
    return [
        new_outbox_event(alarm.id, EVENT_ALARM_CREATED),
        new_outbox_event(
            alarm.id,
            EVENT_ALARM_STATE_CHANGED,
            sequence=1,
            old_state="none",
            new_state=AlarmStatus.TRIGGERED.value,
        ),
    ]


class TriggerService:
    """Turn button presses into stored alarms and hand them to the worker.

    PostgreSQL alone decides whether a press is new. Redis only carries the job to
    the worker and counts rejected tokens, so a Redis outage cannot lose a press:
    the alarm and its outbox events are committed, and the worker publishes them.
    """

    # The phone does not repeat a press, so the attempts outlast a quick database restart.
    _STORE_RETRY_WAITS = (0.1, 0.4, 1.0, 2.0, 3.0)
    # No further attempt after this time; each one may itself wait for a connection.
    _STORE_DEADLINE_SECONDS = 15.0
    _PUBLISH_TIMEOUT_SECONDS = 3.0
    _PENDING_CHECKS = 5
    _PENDING_CHECK_SECONDS = 0.1
    _LIMIT_TIMEOUT_SECONDS = 1.0

    def __init__(
        self,
        session: AsyncSession,
        redis: ArqRedis,
        settings: Settings,
        rate_limit_bucket: int | None = None,
    ) -> None:
        """Initialize the trigger service.

        Args:
            session: Database session
            redis: Redis connection for the job queue and rejected-token counters
            settings: Application settings
            rate_limit_bucket: Current minute for the limits; None disables them
        """
        self._session = session
        self._redis = redis
        self._settings = settings
        self._rate_limit_bucket = rate_limit_bucket
        self._limited: dict[str, bool] = {}

    async def _lock_device(self, token: str) -> Device | None:
        """Load the active device for a token and serialize its presses until commit."""
        if "\x00" in token:
            return None
        device = await self._session.scalar(
            select(Device)
            .where(Device.device_token == token)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
        if device is not None and device.active is False:
            # Somebody pressed a real button. The caller gets the same answer as for an
            # unknown token, so the log is the only place that shows it.
            logger.warning("trigger_device_inactive", extra={"device_id": device.id})
            return None
        return device

    async def _recent_open_alarm(self, device: Device, now: datetime) -> Alarm | None:
        """Find the open alarm that this press repeats.

        A closed or deleted alarm never counts: a press after it asks for help again.
        The upper bound ignores alarms from the future after a clock correction.
        """
        alarm: Alarm | None = await self._session.scalar(
            select(Alarm)
            .where(
                Alarm.device_id == device.id,
                Alarm.status.in_([AlarmStatus.TRIGGERED, AlarmStatus.ACKNOWLEDGED]),
                Alarm.deleted_at.is_(None),
                Alarm.created_at >= now - DUPLICATE_WINDOW,
                Alarm.created_at <= now + DUPLICATE_WINDOW,
            )
            .order_by(Alarm.created_at.desc())
            .limit(1)
        )
        return alarm

    async def _alarm_context(self, device: Device) -> tuple[str | None, list[str]]:
        """Return the site, and what keeps this device from raising an alarm."""
        person = await self._session.get(Person, device.person_id) if device.person_id else None
        room = await self._session.get(Room, device.room_id) if device.room_id else None
        site = await self._session.get(Site, room.site_id) if room else None
        problems = [
            f"{name} {'missing' if record is None else 'inactive'}"
            for name, record in (("person", person), ("room", room), ("site", site))
            if record is None or record.active is False
        ]
        return room.site_id if room else None, problems

    async def _create_alarm(
        self,
        device: Device,
        *,
        site_id: str | None,
        now: datetime,
        client_ip: str,
        user_agent: str,
        event: str | None,
        request_id: str | None,
    ) -> Alarm:
        """Commit a new alarm with its lifecycle events."""
        device.last_seen_at = now
        alarm = Alarm(
            id=uuid.uuid4(),
            status=AlarmStatus.TRIGGERED,
            source="yealink",
            event=_storable(event or "", _MAX_EVENT_LENGTH) or "alarm.trigger",
            created_at=now,
            person_id=device.person_id,
            room_id=device.room_id,
            site_id=site_id,
            device_id=device.id,
            severity=DEFAULT_SEVERITY,
            silent=True,
            ack_token=secrets.token_urlsafe(32),
            meta={
                "received_at": now.isoformat(),
                "client_ip": client_ip,
                "user_agent": _storable(user_agent, _MAX_USER_AGENT_LENGTH),
                **({"request_id": request_id} if request_id else {}),
            },
        )
        self._session.add_all([alarm, *_initial_alarm_outbox_events(alarm)])
        await self._session.commit()
        logger.info(
            "alarm_triggered",
            extra={
                "alarm_id": str(alarm.id),
                "device_id": device.id,
                "person_id": device.person_id,
                "room_id": device.room_id,
            },
        )
        return alarm

    async def _store_press(
        self,
        token: str,
        *,
        client_ip: str,
        user_agent: str,
        event: str | None,
        request_id: str | None,
    ) -> _StoredAlarm | TriggerResult:
        """Return the alarm for this press, new or existing, or the refusal."""
        device = await self._lock_device(token)
        if device is None:
            await self._session.rollback()
            return await self._reject_token(token, client_ip)
        now = _now()
        existing = await self._recent_open_alarm(device, now)
        if existing is not None:
            await self._session.commit()
            logger.info(
                "trigger_idempotent",
                extra={"alarm_id": str(existing.id), "device_id": device.id},
            )
            return _StoredAlarm(existing.id, existing.status, is_duplicate=True)
        site_id, problems = await self._alarm_context(device)
        if problems:
            # Somebody pressed a real button. The phone gets the same answer as for an
            # unknown token, so the log is the only place that names the reason.
            logger.warning(
                "trigger_device_incomplete",
                extra={"device_id": device.id, "problems": ", ".join(problems)},
            )
            await self._session.rollback()
            return await self._reject_token(token, client_ip)
        if await self._over_limit(token):
            await self._session.rollback()
            logger.warning(
                "rate_limit_exceeded",
                extra={
                    "token_hash": _hash_token_for_logging(token),
                    "limit": self._settings.rate_limit_per_minute,
                },
            )
            return TriggerResult.error(429, "Rate limit exceeded")
        alarm = await self._create_alarm(
            device,
            site_id=site_id,
            now=now,
            client_ip=client_ip,
            user_agent=user_agent,
            event=event,
            request_id=request_id,
        )
        return _StoredAlarm(alarm.id, alarm.status, is_duplicate=False)

    async def _rollback(self) -> None:
        try:
            await self._session.rollback()
        except Exception:
            logger.exception("trigger_rollback_failed")

    async def _publish_alarm_events(self, alarm_id: uuid.UUID) -> bool:
        """Queue the alarm's events; False when they stay stored for the worker to publish."""
        try:
            async with asyncio.timeout(self._PUBLISH_TIMEOUT_SECONDS):
                await dispatch_pending_alarm_events(
                    self._session, self._redis, logger=logger, alarm_id=alarm_id
                )
                for check in range(self._PENDING_CHECKS):
                    if not await has_pending_alarm_events(self._session, alarm_id):
                        return True
                    # A second press at the same moment may be publishing the same rows.
                    await self._session.rollback()
                    if check < self._PENDING_CHECKS - 1:
                        await asyncio.sleep(self._PENDING_CHECK_SECONDS)
        except Exception:
            await self._rollback()
            logger.exception("alarm_event_delivery_failed", extra={"alarm_id": str(alarm_id)})
        return False

    async def _over_limit(self, subject: str) -> bool:
        """Count this press once, however often the write is tried.

        Without Redis nothing is limited, because the press comes first.
        """
        if self._rate_limit_bucket is None:
            return False
        if subject in self._limited:
            return self._limited[subject]
        try:
            async with asyncio.timeout(self._LIMIT_TIMEOUT_SECONDS):
                count = await increment_with_expiry(
                    self._redis, rate_limit_key(subject, self._rate_limit_bucket), 70
                )
        except Exception as exc:
            logger.warning("trigger_limit_unavailable", extra={"error": type(exc).__name__})
            return False
        self._limited[subject] = count > self._settings.rate_limit_per_minute
        return self._limited[subject]

    async def _reject_token(self, token: str, client_ip: str) -> TriggerResult:
        """Answer unknown and inactive tokens alike and slow down guessing by address."""
        logger.info(
            "trigger_device_rejected",
            extra={"client_ip": client_ip, "token_hash": _hash_token_for_logging(token)},
        )
        if await self._over_limit(f"trigger-rejected:{client_ip}"):
            return TriggerResult.error(429, "Rate limit exceeded")
        return TriggerResult.error(404, "Unknown or inactive device")

    async def process_trigger(
        self,
        token: str,
        client_ip: str,
        user_agent: str,
        event: str | None = None,
        request_id: str | None = None,
    ) -> TriggerResult:
        """Store the alarm for one press, then hand it to the worker.

        The write is tried again after any failure, because the phone does not retry.
        If a lost connection hid a successful commit, the next attempt finds that alarm
        as the existing one instead of creating a second.
        """
        if not token.strip():
            return TriggerResult.error(400, "Token is required")

        started = time.monotonic()
        for attempt, wait in enumerate((*self._STORE_RETRY_WAITS, None), start=1):
            try:
                stored = await self._store_press(
                    token,
                    client_ip=client_ip,
                    user_agent=user_agent,
                    event=event,
                    request_id=request_id,
                )
                break
            except Exception:
                await self._rollback()
                logger.exception(
                    "alarm_create_failed",
                    extra={"token_hash": _hash_token_for_logging(token), "attempt": attempt},
                )
                late = time.monotonic() - started > self._STORE_DEADLINE_SECONDS
                if wait is None or late:
                    return TriggerResult.error(500, "Alarm creation failed")
                await asyncio.sleep(wait)

        if isinstance(stored, TriggerResult):
            return stored

        if not await self._publish_alarm_events(stored.alarm_id):
            logger.warning(
                "alarm_event_enqueue_incomplete", extra={"alarm_id": str(stored.alarm_id)}
            )
            return TriggerResult.error(
                503,
                "Alarm already exists, but downstream processing still needs a retry request."
                if stored.is_duplicate
                else "Alarm was created, but downstream processing still needs a retry request.",
            )
        return TriggerResult.ok(stored.alarm_id, stored.status, stored.is_duplicate)
