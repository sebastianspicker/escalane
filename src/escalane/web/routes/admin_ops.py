"""Activity, system status, and simulation console pages."""

from __future__ import annotations

from arq.connections import ArqRedis
from fastapi import APIRouter, Cookie, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from escalane import __version__
from escalane.config.settings import Settings
from escalane.configuration.audit import list_recent_admin_events
from escalane.operations.readiness import probe_database
from escalane.operations.worker_snapshot import read_worker_status
from escalane.providers.mock import get_mock_store
from escalane.web.console import (
    UiPageContext,
    action_session,
    render_page,
    requested_locale,
    session_from_request,
)
from escalane.web.deps import get_app_settings, get_redis, get_session, get_sessionmaker

router = APIRouter()


@router.get("/admin/activity", response_class=HTMLResponse)
async def admin_activity(
    request: Request,
    page: UiPageContext,
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    locale, browser_session = page
    events = await list_recent_admin_events(session, limit=100)
    return render_page(
        request,
        "admin_activity.html",
        locale,
        events=events,
        operator_name=browser_session.operator_name,
        logout_action="/admin/logout",
        csrf_token=browser_session.csrf_token,
    )


@router.get("/admin/system", response_class=HTMLResponse)
async def admin_system(
    request: Request,
    *,
    page: UiPageContext,
    sessionmaker: async_sessionmaker[AsyncSession] = Depends(get_sessionmaker),
    settings: Settings = Depends(get_app_settings),
    redis: ArqRedis = Depends(get_redis),
) -> HTMLResponse:
    locale, browser_session = page
    database = await probe_database(sessionmaker)
    schema_status = database.schema["status"] if database.schema else "unreachable"
    worker = await read_worker_status(redis)
    states = [
        {"name": "Application", "status": "ok", "detail": __version__},
        {
            "name": "Database",
            "status": "ok" if database.healthy else "error",
            "detail": f"schema {schema_status}",
        },
        # This page needs a session from Redis, so reaching it proves that Redis answers.
        {"name": "Redis", "status": "ok", "detail": "operator session"},
        {
            "name": "Worker",
            "status": "ok" if worker.up else "missing",
            "detail": (
                f"heartbeat {worker.heartbeat_age_seconds:.0f} s"
                if worker.heartbeat_age_seconds is not None
                else "no heartbeat"
            )
            + (
                f", queue overdue {worker.queue_overdue_seconds:.0f} s"
                if worker.queue_overdue_seconds
                else ""
            ),
        },
        {
            "name": "Simulation",
            "status": "enabled" if settings.simulation_enabled else "disabled",
            "detail": "SIMULATION_ENABLED",
        },
    ]
    return render_page(
        request,
        "admin_system.html",
        locale,
        states=states,
        operator_name=browser_session.operator_name,
        logout_action="/admin/logout",
        csrf_token=browser_session.csrf_token,
    )


@router.get("/admin/simulation", response_class=HTMLResponse)
async def admin_simulation(
    request: Request,
    lang: str | None = Query(default=None),
    admin_session: str | None = Cookie(default=None),
    settings: Settings = Depends(get_app_settings),
    redis: ArqRedis = Depends(get_redis),
) -> HTMLResponse:
    if not settings.simulation_enabled:
        raise HTTPException(status_code=404, detail="simulation_disabled")
    locale = requested_locale(request, lang)
    browser_session = await session_from_request(request, settings, admin_session, extend=True)
    notifications = await get_mock_store(redis).get_all()
    return render_page(
        request,
        "admin_simulation.html",
        locale,
        notifications=notifications,
        clear_action="/admin/simulation/clear",
        operator_name=browser_session.operator_name,
        logout_action="/admin/logout",
        csrf_token=browser_session.csrf_token,
    )


@router.post("/admin/simulation/clear")
async def admin_simulation_clear(
    request: Request,
    csrf_token: str | None = Form(default=None),
    admin_session: str | None = Cookie(default=None),
    settings: Settings = Depends(get_app_settings),
    redis: ArqRedis = Depends(get_redis),
) -> RedirectResponse:
    if not settings.simulation_enabled:
        raise HTTPException(status_code=404, detail="simulation_disabled")
    await action_session(request, settings, admin_session, csrf_token)
    await get_mock_store(redis).clear()
    return RedirectResponse("/admin/simulation", status_code=303)
