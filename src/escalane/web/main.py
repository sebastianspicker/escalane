"""Construct the FastAPI application and enforce its cross-cutting HTTP contracts."""

from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from arq.connections import ArqRedis
from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from escalane import __version__
from escalane.config.settings import Settings, get_settings
from escalane.operations.redis_connection import REDIS_ANSWER_TIMEOUT_SECONDS
from escalane.persistence.engine import create_async_engine_from_settings
from escalane.persistence.session import create_sessionmaker
from escalane.telemetry.logging import configure_logging
from escalane.telemetry.metrics import record_http_request
from escalane.web.deps import is_secure_request
from escalane.web.errors import install_exception_handlers, server_error_response
from escalane.web.routes import ALL_ROUTERS

logger = logging.getLogger("escalane")


def _build_engine(
    resolved_settings: Settings,
    injected_engine: AsyncEngine | None,
) -> AsyncEngine:
    """Use an injected test engine or create the production engine from validated settings."""
    if injected_engine is not None:
        return injected_engine
    return create_async_engine_from_settings(resolved_settings)


def _build_redis(resolved_settings: Settings, injected_redis: Any | None) -> Any:
    """Use an injected test pool or create the Redis pool used by API and worker handoff."""
    if injected_redis is not None:
        return injected_redis
    # No ping here, unlike ARQ's create_pool: intake has to start while Redis is down.
    return ArqRedis.from_url(
        str(resolved_settings.redis_url),
        socket_connect_timeout=1,
        socket_timeout=REDIS_ANSWER_TIMEOUT_SECONDS,
    )


async def _close_lifespan_resources(
    *,
    engine: AsyncEngine | None,
    redis: Any | None,
    injected_engine: AsyncEngine | None,
    injected_redis: Any | None,
) -> None:
    """Close only resources owned by this lifespan, preserving injected test fixtures."""
    if injected_redis is None and redis is not None:
        try:
            await redis.aclose()
        except Exception:
            logger.exception("api_redis_close_failed")
    if injected_engine is None and engine is not None:
        try:
            await engine.dispose()
        except Exception:
            logger.exception("api_engine_dispose_failed")


def _lifespan(
    *,
    settings: Settings | None = None,
    injected_engine: AsyncEngine | None = None,
    injected_redis: Any | None = None,
):
    """Initialize shared infrastructure once and tear down partial startup safely."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        """Attach validated settings, database, and Redis resources to application state."""
        resolved_settings = settings or get_settings()
        resolved_settings.validate_runtime_configuration()
        configure_logging(resolved_settings.log_level)
        app.state.settings = resolved_settings
        channels = resolved_settings.notification_channels()
        if channels or resolved_settings.simulation_enabled:
            logger.info("notification_channels", extra={"channels": channels})
        else:
            logger.warning("no_notification_channel_configured")
        if resolved_settings.base_url.startswith("https://") and not (
            resolved_settings.trusted_proxy_cidrs.strip()
        ):
            # Escalane itself speaks HTTP, so an HTTPS address means a proxy in front of it.
            logger.warning("https_base_url_without_trusted_proxy")

        engine: AsyncEngine | None = None
        redis: Any | None = None

        try:
            engine = _build_engine(resolved_settings, injected_engine)
            app.state.engine = engine
            app.state.sessionmaker = create_sessionmaker(engine)
            redis = _build_redis(resolved_settings, injected_redis)
            app.state.redis = redis
            yield
        finally:
            await _close_lifespan_resources(
                engine=engine,
                redis=redis,
                injected_engine=injected_engine,
                injected_redis=injected_redis,
            )

    return lifespan


def _safe_log_path(path: str) -> str:
    """Return a log-safe route path with sensitive path segments masked."""
    if path.startswith("/a/"):
        return "/a/{ack_token}"
    return path


def _metric_route(request: Request) -> str:
    """Read the matched template only after routing; bound assets and misses."""
    route = request.scope.get("route")
    if request.scope.get("endpoint") is not None and request.url.path.startswith("/admin/assets/"):
        return "/admin/assets/{path}"
    return getattr(route, "path", None) or "unmatched"


def _install_observability_middleware(app: FastAPI) -> None:
    """Install request correlation, structured logging, and latency metrics for every route."""

    @app.middleware("http")
    async def request_middleware(request: Request, call_next):
        """Log and measure completed or failed requests without leaking ACK capabilities."""
        start = time.perf_counter()
        raw_id = request.headers.get("x-request-id", "")
        # Sanitize: accept only the first 128 printable ASCII chars; generate if empty/invalid.
        request_id = raw_id[:128] if raw_id and raw_id.isprintable() else str(uuid.uuid4())
        request.state.request_id = request_id
        log_route = _safe_log_path(request.url.path)

        try:
            response = await call_next(request)
        except Exception:
            duration_ms = int((time.perf_counter() - start) * 1000)
            logger.exception(
                "request_failed",
                extra={
                    "request_id": request_id,
                    "route": log_route,
                    "status_code": 500,
                    "latency_ms": duration_ms,
                    "alarm_id": getattr(request.state, "alarm_id", None),
                },
            )
            record_http_request(
                method=request.method,
                route=_metric_route(request),
                status_code=500,
                duration_ms=duration_ms,
            )
            response = server_error_response(request)
            response.headers["X-Request-ID"] = request_id
            return response

        duration_ms = int((time.perf_counter() - start) * 1000)
        response.headers["X-Request-ID"] = request_id

        logger.info(
            "request_completed",
            extra={
                "request_id": request_id,
                "route": log_route,
                "status_code": response.status_code,
                "latency_ms": duration_ms,
                "alarm_id": getattr(request.state, "alarm_id", None),
            },
        )
        record_http_request(
            method=request.method,
            route=_metric_route(request),
            status_code=response.status_code,
            duration_ms=duration_ms,
        )

        return response


def _install_security_headers_middleware(app: FastAPI) -> None:
    """Install response headers that constrain browser execution and caching."""

    @app.middleware("http")
    async def security_headers_middleware(request: Request, call_next):
        """Apply browser hardening after routes produce their response."""
        response = await call_next(request)

        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), geolocation=(), microphone=()",
        )

        # HSTS header on direct HTTPS or trusted TLS-terminating proxy requests.
        if is_secure_request(request, request.app.state.settings):
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )

        csp_policy = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self'; "
            "connect-src 'self'; "
            "object-src 'none'; "
            "base-uri 'self'; "
            "form-action 'self'; "
            "frame-ancestors 'none'"
        )
        response.headers.setdefault("Content-Security-Policy", csp_policy)

        # Pages, exports and API answers carry names, rooms and tokens. Only the static
        # assets may stay in a cache.
        if not request.url.path.startswith("/admin/assets/"):
            response.headers["Cache-Control"] = "no-store"

        return response


class _BodyLimitMiddleware:
    """Stop reading a request body at a fixed size, before any route checks a key.

    The largest valid body is a 1 MiB seed in a form, which URL encoding can triple.
    """

    def __init__(self, app: ASGIApp, *, max_bytes: int = 4 * 1024 * 1024) -> None:
        self._app = app
        self._max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        declared = Headers(scope=scope).get("content-length", "")
        too_large = declared.isascii() and declared.isdigit() and int(declared) > self._max_bytes
        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            if too_large:
                raise HTTPException(status_code=413, detail="payload_too_large")
            message = await receive()
            received += len(message.get("body", b""))
            if received > self._max_bytes:
                raise HTTPException(status_code=413, detail="payload_too_large")
            return message

        await self._app(scope, limited_receive, send)


class _TrailingSlashMiddleware:
    """Serve ``/path/`` as ``/path``.

    Starlette would redirect instead, and behind a TLS proxy it redirects to ``http://``,
    which sends acknowledgement links and device tokens in clear text.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] == "http" and len(path) > 1 and path.endswith("/"):
            scope = {**scope, "path": path[:-1], "raw_path": path[:-1].encode()}
        await self._app(scope, receive, send)


def create_app(
    *,
    settings: Settings | None = None,
    injected_engine: AsyncEngine | None = None,
    injected_redis: Any | None = None,
) -> FastAPI:
    """Build a configurable application instance for production and isolated integration tests."""
    resolved_settings = settings or get_settings()

    app = FastAPI(
        title="Escalane",
        version=__version__,
        # The interactive pages load scripts from another host, which the CSP blocks.
        docs_url=None,
        redoc_url=None,
        redirect_slashes=False,
        openapi_url="/openapi.json" if resolved_settings.enable_api_docs else None,
        lifespan=_lifespan(
            settings=resolved_settings,
            injected_engine=injected_engine,
            injected_redis=injected_redis,
        ),
    )

    # The middleware added last runs first. The headers must also cover error answers.
    app.add_middleware(_BodyLimitMiddleware)
    _install_observability_middleware(app)
    _install_security_headers_middleware(app)
    app.add_middleware(_TrailingSlashMiddleware)
    install_exception_handlers(app)

    assets_dir = Path(__file__).with_name("assets")
    app.mount(
        "/admin/assets",
        StaticFiles(directory=assets_dir, check_dir=False),
        name="admin-assets",
    )

    for router in ALL_ROUTERS:
        app.include_router(router)

    return app


app = create_app()
