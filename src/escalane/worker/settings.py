"""Configure ARQ worker resources, task registration, and recovery scheduling."""

from __future__ import annotations

import logging
from typing import Any, cast

import httpx
from arq.connections import RedisSettings
from arq.cron import cron

from escalane.config.settings import get_settings
from escalane.operations.redis_connection import limit_redis_waits
from escalane.persistence.engine import create_async_engine_from_settings
from escalane.persistence.session import create_sessionmaker
from escalane.providers.base import PROVIDER_CALL_TIMEOUT_SECONDS
from escalane.providers.mock import (
    MockNotificationStore,
    MockSendXmsClient,
    MockSignalClient,
    MockZammadClient,
)
from escalane.providers.sendxms import SendXmsClient, SendXmsConfig
from escalane.providers.signal import SignalClient, SignalConfig
from escalane.providers.webhook import WebhookClientPool
from escalane.providers.zammad import ZammadClient, ZammadConfig
from escalane.telemetry.logging import configure_logging
from escalane.worker.tasks import (
    JOB_TIMEOUT_SECONDS,
    MAX_DELIVERY_ATTEMPTS,
    WorkerContext,
    alarm_acked,
    alarm_created,
    alarm_state_changed,
    escalate,
    process_alarm_event,
    publish_worker_heartbeat,
    recover_incomplete_alarm_events,
)

logger = logging.getLogger("escalane")


async def startup(ctx: WorkerContext) -> None:
    """Validate configuration and create worker-owned database/HTTP/connectors."""
    settings = get_settings()
    settings.validate_runtime_configuration()
    configure_logging(settings.log_level)
    ctx["settings"] = settings
    channels = settings.notification_channels()
    if channels or settings.simulation_enabled:
        logger.info("notification_channels", extra={"channels": channels})
    else:
        logger.warning("no_notification_channel_configured")

    try:
        await limit_redis_waits(ctx.get("redis"))
        engine = create_async_engine_from_settings(settings)
        ctx["engine"] = engine
        ctx["sessionmaker"] = create_sessionmaker(engine)
        ctx["webhook_pool"] = WebhookClientPool()

        http = httpx.AsyncClient(
            timeout=httpx.Timeout(PROVIDER_CALL_TIMEOUT_SECONDS, connect=5.0), trust_env=False
        )
        ctx["http"] = http

        if settings.simulation_enabled:
            store = MockNotificationStore(ctx["redis"])
            ctx["zammad"] = MockZammadClient(store=store)
            ctx["sendxms"] = MockSendXmsClient(store=store)
            ctx["signal"] = MockSignalClient(store=store)
        else:
            ctx["zammad"] = ZammadClient(
                http=http,
                config=ZammadConfig(
                    base_url=str(settings.zammad_base_url),
                    api_token=settings.zammad_api_token,
                    group=settings.zammad_group,
                    priority_id_p0=settings.zammad_priority_id_p0,
                    state_id_new=settings.zammad_state_id_new,
                    customer=settings.zammad_customer,
                ),
            )
            ctx["sendxms"] = SendXmsClient(
                http=http,
                config=SendXmsConfig(
                    enabled=settings.sendxms_enabled,
                    base_url=str(settings.sendxms_base_url),
                    api_key=settings.sendxms_api_key,
                    from_name=settings.sendxms_from,
                    send_path=settings.sendxms_send_path,
                ),
            )
            ctx["signal"] = SignalClient(
                http=http,
                config=SignalConfig(
                    enabled=settings.signal_enabled,
                    base_url=str(settings.signal_cli_endpoint),
                    target_group_id=settings.signal_target_group_id,
                    sender_number=settings.signal_sender_number,
                    send_path=settings.signal_send_path,
                ),
            )
        await publish_worker_heartbeat(ctx)
    except Exception:
        await _close_worker_resources(ctx)
        raise


async def shutdown(ctx: WorkerContext) -> None:
    """Close worker-owned resources independently during graceful shutdown."""
    await _close_worker_resources(ctx)


async def _close_worker_resources(ctx: WorkerContext) -> None:
    """Close independently so one cleanup failure cannot leak the other resource."""
    webhook_pool = ctx.get("webhook_pool")
    if isinstance(webhook_pool, WebhookClientPool):
        try:
            await webhook_pool.aclose()
        except Exception:
            logger.exception("worker_webhook_pool_close_failed")
    http = ctx.get("http")
    if isinstance(http, httpx.AsyncClient):
        try:
            await http.aclose()
        except Exception:
            logger.exception("worker_http_close_failed")
    engine = ctx.get("engine")
    if engine:
        try:
            await engine.dispose()
        except Exception:
            logger.exception("worker_engine_dispose_failed")


class _LazyRedisSettings:
    """Descriptor that defers RedisSettings creation until first access."""

    def __set_name__(self, owner: type, name: str) -> None:
        self._attr = f"_lazy_{name}"
        self._owner = owner

    def __get__(self, obj: object, objtype: type | None = None) -> RedisSettings:
        owner = objtype or type(obj)
        cached = getattr(owner, self._attr, None)
        if cached is None:
            cached = RedisSettings.from_dsn(str(get_settings().redis_url))
            setattr(owner, self._attr, cached)
        return cached

    def __getattr__(self, name: str) -> Any:
        # ARQ reads the class dictionary directly, bypassing __get__.
        return getattr(self.__get__(None, self._owner), name)


class WorkerSettings:
    """Declare ARQ lifecycle hooks, retry policy, tasks, and recovery cron job."""

    redis_settings = _LazyRedisSettings()
    on_startup = startup
    on_shutdown = shutdown
    max_tries = MAX_DELIVERY_ATTEMPTS
    # After a hard stop, ARQ waits this long before it hands out an interrupted job.
    job_timeout = JOB_TIMEOUT_SECONDS
    # The container health check (arq --check) reads the record written at this interval.
    health_check_interval = 30
    # ARQ refuses a job ID while a result with that ID exists, which would block a lost
    # page for an hour. This has to be the worker's own value: ARQ ignores the value of
    # a single function when a job expires or runs out of tries.
    keep_result = 0
    functions = [
        alarm_created,
        escalate,
        alarm_acked,
        alarm_state_changed,
        process_alarm_event,
        recover_incomplete_alarm_events,
    ]
    # No fixed job IDs. With one, ARQ blocks the next runs for a minute after each run,
    # and for an hour after an interrupted one. By default each run has its own ID.
    cron_jobs = [
        cron(
            cast(Any, recover_incomplete_alarm_events),
            minute=set(range(60)),
            second=0,
            run_at_startup=True,
        ),
        cron(
            cast(Any, publish_worker_heartbeat),
            second={0, 15, 30, 45},
            run_at_startup=False,
        ),
    ]
