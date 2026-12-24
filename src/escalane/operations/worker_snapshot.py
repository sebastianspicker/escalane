"""Expiring, bounded observations from the most recently reporting worker."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, NamedTuple

from escalane.telemetry.metrics import BUCKETS, events_snapshot, latency_snapshot

logger = logging.getLogger("escalane")
WORKER_SNAPSHOT_KEY = "escalane:metrics:worker"
WORKER_SNAPSHOT_TTL = 45
# A Redis that hangs must not keep a metrics scrape or a health page waiting.
_READ_TIMEOUT_SECONDS = 2.0
_HEARTBEAT = "worker_heartbeat_timestamp_seconds"
_EVENT_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")


class WorkerSnapshot(NamedTuple):
    """What the worker last reported about itself; empty when it is not reporting."""

    gauges: dict[str, float]
    histograms: dict[str, Any]
    events: dict[str, int]


_NO_SNAPSHOT = WorkerSnapshot({}, {}, {})


@dataclass(frozen=True, slots=True)
class WorkerStatus:
    """The worker as seen from the API, which stays correct when the worker is gone."""

    up: bool
    heartbeat_age_seconds: float | None
    queue_overdue_seconds: float | None


def pool_gauges(engine: Any, prefix: str = "") -> dict[str, float]:
    pool = engine.pool
    if not all(callable(getattr(pool, name, None)) for name in ("size", "checkedout", "overflow")):
        return {}
    size = pool.size()
    checked_out = pool.checkedout()
    capacity = engine.sync_engine.get_execution_options().get("escalane_pool_capacity")
    gauges = {
        f"{prefix}db_pool_size": float(size),
        f"{prefix}db_pool_checked_out": float(checked_out),
    }
    if capacity:
        gauges[f"{prefix}db_pool_capacity"] = float(capacity)
        gauges[f"{prefix}db_pool_utilization"] = checked_out / capacity
    return gauges


async def _overdue_queue_age(redis: Any) -> float:
    """Return how long the oldest due job has been waiting.

    ARQ queue scores are enqueue/defer Unix milliseconds. Future scheduled
    escalations are deliberately excluded.
    """
    now = time.time()
    oldest = await redis.zrangebyscore(
        "arq:queue", "-inf", int(now * 1000), start=0, num=1, withscores=True
    )
    return max(0.0, now - oldest[0][1] / 1000) if oldest else 0.0


async def read_worker_status(redis: Any, snapshot: WorkerSnapshot | None = None) -> WorkerStatus:
    """Judge the worker without its help: is it reporting, and is due work waiting?"""
    if snapshot is None:
        snapshot = await read_worker_snapshot(redis)
    heartbeat = snapshot.gauges.get(_HEARTBEAT)
    try:
        async with asyncio.timeout(_READ_TIMEOUT_SECONDS):
            overdue = await _overdue_queue_age(redis)
    except Exception:
        overdue = None
    return WorkerStatus(
        up=heartbeat is not None,
        heartbeat_age_seconds=None if heartbeat is None else max(0.0, time.time() - heartbeat),
        queue_overdue_seconds=overdue,
    )


async def publish_worker_snapshot(redis: Any, engine: Any) -> None:
    """Diagnostics are best effort and never alter queue or transaction outcomes."""
    try:
        gauges = pool_gauges(engine, "worker_")
        gauges[_HEARTBEAT] = time.time()
        gauges["worker_overdue_queue_age_seconds"] = await _overdue_queue_age(redis)
        await redis.set(
            WORKER_SNAPSHOT_KEY,
            json.dumps(
                {
                    "gauges": gauges,
                    "histograms": latency_snapshot(),
                    "events": events_snapshot(),
                }
            ),
            ex=WORKER_SNAPSHOT_TTL,
        )
    except Exception:
        logger.debug("worker_snapshot_cache_unavailable")


def _valid_events(value: Any) -> dict[str, int]:
    """Keep well-formed counters; workers of older versions report none."""
    if not isinstance(value, dict):
        return {}
    return {
        name: count
        for name, count in list(value.items())[:100]
        if _EVENT_NAME.fullmatch(name) and type(count) is int and count >= 0
    }


async def read_worker_snapshot(redis: Any) -> WorkerSnapshot:
    try:
        async with asyncio.timeout(_READ_TIMEOUT_SECONDS):
            raw = await redis.get(WORKER_SNAPSHOT_KEY)
        if raw is None or len(raw) > 16384:
            return _NO_SNAPSHOT
        value = json.loads(raw)
        gauges = value["gauges"]
        heartbeat = gauges[_HEARTBEAT]
        if not 0 <= time.time() - heartbeat < WORKER_SNAPSHOT_TTL:
            return _NO_SNAPSHOT
        allowed = {
            "worker_db_pool_capacity",
            "worker_db_pool_size",
            "worker_db_pool_checked_out",
            "worker_db_pool_utilization",
            _HEARTBEAT,
            "worker_overdue_queue_age_seconds",
        }
        histograms = value["histograms"]
        if not isinstance(histograms, dict) or not all(
            isinstance(observation, list)
            and len(observation) == 3
            and isinstance(observation[0], list)
            and len(observation[0]) == len(BUCKETS)
            and all(type(count) is int and count >= 0 for count in observation[0])
            and type(observation[1]) is int
            and observation[1] >= 0
            and isinstance(observation[2], (int, float))
            and observation[2] >= 0
            for observation in histograms.values()
        ):
            return _NO_SNAPSHOT
        return WorkerSnapshot(
            {key: float(item) for key, item in gauges.items() if key in allowed},
            histograms,
            _valid_events(value.get("events")),
        )
    except Exception:
        return _NO_SNAPSHOT
