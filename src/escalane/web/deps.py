"""Shared FastAPI dependencies with fail-closed proxy and resource handling."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import secrets
from collections.abc import AsyncIterator
from functools import lru_cache

from arq.connections import ArqRedis
from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from escalane.config.settings import Settings, get_settings
from escalane.runtime.rate_limit import rate_limit_key
from escalane.runtime.redis_atomic import increment_with_expiry, redis_text
from escalane.security.ip_allowlist import parse_ip

logger = logging.getLogger("escalane")
_ADMIN_KEY_FAILURE_LIMIT = 5
_ADMIN_KEY_FAILURE_WINDOW_SECONDS = 60
_THROTTLE_TIMEOUT_SECONDS = 2.0


def get_app_settings(request: Request) -> Settings:
    """Return lifespan settings so request handling shares one validated configuration."""
    settings = getattr(request.app.state, "settings", None)
    if settings is None:
        settings = get_settings()
    return settings


async def _admin_key_failures(redis, failure_key: str) -> int:
    count = redis_text(await redis.get(failure_key))
    try:
        return int(count) if count is not None else 0
    except ValueError:
        return _ADMIN_KEY_FAILURE_LIMIT


async def _throttle_admin_key(request: Request, settings: Settings, *, failed: bool) -> None:
    """Count failed admin keys per address; Redis outages skip throttling, never auth.

    Admin health endpoints must still answer while Redis is down, so a Redis
    error is logged and the key comparison alone decides.
    """
    failure_key = rate_limit_key(f"admin-api:{get_client_ip(request, settings) or 'unknown'}", 0)
    try:
        redis = get_redis(request)
        async with asyncio.timeout(_THROTTLE_TIMEOUT_SECONDS):
            if failed:
                await increment_with_expiry(redis, failure_key, _ADMIN_KEY_FAILURE_WINDOW_SECONDS)
                return
            limited = await _admin_key_failures(redis, failure_key) >= _ADMIN_KEY_FAILURE_LIMIT
    except Exception as exc:
        logger.warning("admin_key_throttle_unavailable", extra={"error": type(exc).__name__})
        return
    if limited:
        logger.warning("admin_key_throttled", extra={"client_ip": get_client_ip(request, settings)})
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed admin key attempts. Wait one minute and try again.",
        )


async def require_admin(
    request: Request,
    x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
    settings: Settings = Depends(get_app_settings),
) -> None:
    """Require the static admin API key for privileged API endpoints.

    Missing server-side configuration fails closed with 403. A bad client key is
    401 so operators can distinguish "server not configured" from "wrong key".
    Like browser sign-in, five failures per client address within a minute
    answer 429 until the window passes.
    """
    if not settings.admin_api_key:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin key not configured on server",
        )
    await _throttle_admin_key(request, settings, failed=False)
    if x_admin_key is None:
        # A probe without a key is a mistake, not a guess. Counting it would lock out
        # every correct caller behind the same address.
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid admin key")
    if not secrets.compare_digest(x_admin_key.encode(), settings.admin_api_key.encode()):
        await _throttle_admin_key(request, settings, failed=True)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid admin key")


def get_sessionmaker(request: Request) -> async_sessionmaker[AsyncSession]:
    """Require the lifespan-created session factory instead of creating per-request engines."""
    sessionmaker: async_sessionmaker[AsyncSession] | None = getattr(
        request.app.state, "sessionmaker", None
    )
    if sessionmaker is None:
        raise RuntimeError("DB not initialized")
    return sessionmaker


async def get_session(
    sessionmaker: async_sessionmaker[AsyncSession] = Depends(get_sessionmaker),
) -> AsyncIterator[AsyncSession]:
    """Yield a scoped async database session and always close it after the response."""
    async with sessionmaker() as session:
        yield session


def get_redis(request: Request) -> ArqRedis:
    """Require the lifespan-created Redis pool for request and queue coordination."""
    redis: ArqRedis | None = getattr(request.app.state, "redis", None)
    if redis is None:
        raise RuntimeError("Redis not initialized")
    return redis


@lru_cache(maxsize=16)
def _parse_trusted_proxy_cidrs(
    raw: str,
) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    """Parse configured proxy networks once, silently ignoring malformed optional entries."""
    cidrs = [item.strip() for item in raw.split(",") if item.strip()]
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for cidr in cidrs:
        try:
            networks.append(ipaddress.ip_network(cidr, strict=False))
        except ValueError:
            continue
    return tuple(networks)


def _is_trusted_proxy(peer_ip: str, trusted_proxy_cidrs: str) -> bool:
    """Allow forwarding headers only when the immediate peer is explicitly trusted."""
    peer = parse_ip(peer_ip)
    if peer is None or not trusted_proxy_cidrs.strip():
        return False
    return any(peer in net for net in _parse_trusted_proxy_cidrs(trusted_proxy_cidrs))


def _header_values(request: Request, name: str) -> list[str]:
    """Return every value of a list header in order.

    Some proxies add a second header line behind the one the client sent. Reading only
    the first line would let the client choose the value.
    """
    return [value.strip() for line in request.headers.getlist(name) for value in line.split(",")]


def _forwarded_client_ip(forwarded: list[str], trusted_proxy_cidrs: str, peer_ip: str) -> str:
    """Walk a proxy chain from the trusted peer toward the first untrusted client."""
    for candidate in reversed(forwarded):
        address = parse_ip(candidate)
        if address is None:
            return peer_ip
        if not _is_trusted_proxy(candidate, trusted_proxy_cidrs):
            return str(address)
    return peer_ip


def get_client_ip(request: Request, settings: Settings | None = None) -> str | None:
    """Return the caller IP, honoring X-Forwarded-For only from trusted proxies.

    ``None`` means the ASGI server did not provide a syntactically valid peer
    address. Callers must choose a fail-closed or shared-bucket policy rather
    than treating that request as loopback traffic.
    """
    peer = parse_ip(request.client.host if request.client else "")
    if peer is None:
        return None
    peer_ip = str(peer)
    trusted_proxy_cidrs = settings.trusted_proxy_cidrs if settings else ""
    forwarded = _header_values(request, "x-forwarded-for")
    if not forwarded:
        return peer_ip
    if _is_trusted_proxy(peer_ip, trusted_proxy_cidrs):
        return _forwarded_client_ip(forwarded, trusted_proxy_cidrs, peer_ip)
    _warn_untrusted_proxy(peer_ip)
    return peer_ip


@lru_cache(maxsize=16)
def _warn_untrusted_proxy(peer_ip: str) -> None:
    """Report each such peer once: usually TRUSTED_PROXY_CIDRS does not name the proxy.

    Every device behind that proxy would otherwise be refused without a visible reason.
    """
    logger.warning("forwarded_header_from_untrusted_peer", extra={"peer_ip": peer_ip})


def is_secure_request(request: Request, settings: Settings | None = None) -> bool:
    """Return whether the original client request was HTTPS.

    `X-Forwarded-Proto` is intentionally ignored unless the immediate peer is
    in `TRUSTED_PROXY_CIDRS`; otherwise any client could force Secure-cookie
    behavior over plain HTTP.
    """
    if request.url.scheme == "https":
        return True

    peer_ip = request.client.host if request.client else ""
    trusted_proxy_cidrs = settings.trusted_proxy_cidrs if settings else ""
    forwarded_proto = _header_values(request, "x-forwarded-proto")
    # The last value comes from the trusted peer; earlier ones may be the client's own.
    return bool(
        forwarded_proto
        and _is_trusted_proxy(peer_ip, trusted_proxy_cidrs)
        and forwarded_proto[-1].lower() == "https"
    )
