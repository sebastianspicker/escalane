"""Connection limits for the Redis pools that ARQ creates."""

from __future__ import annotations

from typing import Any

# ARQ limits only the connect. Without a read limit, a Redis that accepts connections
# but stops answering would block every request and the worker without end.
REDIS_ANSWER_TIMEOUT_SECONDS = 10.0


async def limit_redis_waits(redis: Any) -> None:
    """Give a fresh ARQ pool a read timeout; test doubles without a pool are left alone."""
    pool = getattr(redis, "connection_pool", None)
    if pool is None:
        return
    await pool.disconnect()
    pool.connection_kwargs["socket_timeout"] = REDIS_ANSWER_TIMEOUT_SECONDS
    pool.reset()
