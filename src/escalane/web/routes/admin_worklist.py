"""Worklist dashboard and revision-polling routes with their URL and row-rendering helpers."""

from __future__ import annotations

from datetime import UTC, datetime
from functools import partial
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Cookie, Depends, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from escalane.alarms.dashboard import dashboard_counts, dashboard_revision, policy_version
from escalane.alarms.progress import escalation_progress
from escalane.alarms.queries import (
    CONSOLE_SEVERITY_FILTERS,
    InvalidAlarmCursor,
    SortField,
    SortOrder,
    WorklistPage,
    WorklistRow,
    list_worklist_page,
)
from escalane.config.settings import Settings
from escalane.operations.worker_snapshot import WorkerStatus, read_worker_status
from escalane.persistence.models import AlarmStatus
from escalane.web.admin_session import pop_flash
from escalane.web.alarm_events import aware, duration_text, place_text
from escalane.web.console import (
    is_background_request,
    local_redirect,
    render_page,
    requested_locale,
    session_from_request,
)
from escalane.web.deps import get_app_settings, get_redis, get_session
from escalane.web.escalation_lane import lane_view

router = APIRouter()
_OPEN = (AlarmStatus.TRIGGERED, AlarmStatus.ACKNOWLEDGED)
_CLOSED = (AlarmStatus.RESOLVED, AlarmStatus.CANCELLED)
# Open alarms are not split into pages, so that none is out of sight. Beyond this number
# the section links to the filtered view, which has pages.
_OPEN_LIMIT = 100
# The filter form sends an empty value for "all".
_CONSOLE_SEVERITY_PATTERN = f"^({'|'.join(CONSOLE_SEVERITY_FILTERS)})?$"


def _next_page_url(request: Request, cursor: str | None) -> str | None:
    if cursor is None:
        return None
    query = [(key, value) for key, value in request.query_params.multi_items() if key != "cursor"]
    query.append(("cursor", cursor))
    return f"{request.url.path}?{urlencode(query)}"


def _filter_url(request: Request, locale: str, **updates: str | None) -> str:
    """Build a fresh worklist URL without carrying a stale cursor into a new view."""
    query = [
        (key, value)
        for key, value in request.query_params.multi_items()
        if key not in {"cursor", *updates}
    ]
    for key, value in updates.items():
        if value:
            query.append((key, value))
    if not any(key == "lang" for key, _ in query):
        query.append(("lang", locale))
    return f"/admin?{urlencode(query)}"


def _export_url(
    status_filter: str | None, severity_filter: str | None, search: str | None, export_format: str
) -> str:
    query = [("format", export_format)]
    if status_filter:
        query.append(("status", status_filter))
    if severity_filter:
        query.append(("severity", severity_filter))
    if search:
        query.append(("search", search))
    return f"/admin/export?{urlencode(query)}"


def _worklist_row(row: WorklistRow, locale: str) -> dict[str, Any]:
    alarm = row.alarm
    closed_at = alarm.resolved_at or alarm.cancelled_at
    return {
        "id": str(alarm.id),
        "short_id": str(alarm.id)[:8],
        "status": alarm.status.value,
        "created_at": duration_text(alarm.created_at, datetime.now(UTC)),
        "created_at_iso": aware(alarm.created_at).isoformat(),
        "person": row.person or alarm.person_id or "-",
        "role": row.role,
        "room": row.room or alarm.room_id or "-",
        "place": place_text(row.floor, row.site, locale),
        "severity": alarm.severity,
        "closed_at": aware(closed_at).isoformat() if closed_at else None,
        "closed_by": alarm.resolved_by or alarm.cancelled_by,
        "answered_after": duration_text(alarm.created_at, alarm.acked_at)
        if alarm.acked_at
        else None,
        "detail_url": f"/admin/alarms/{alarm.id}?lang={locale}",
        "ack_url": f"/admin/alarms/{alarm.id}/ack?lang={locale}&view=list",
        "lane": None,
    }


def _section_count(request: Request, page: WorklistPage, total: int) -> str:
    """Return the number for a section heading. With filters, only the first page knows it."""
    if not (request.query_params.get("search") or request.query_params.get("severity")):
        return str(total)
    if request.query_params.get("cursor"):
        return ""
    return f"{len(page.rows)}{'+' if page.next_cursor else ''}"


async def _open_sections(
    session: AsyncSession,
    pages: dict[AlarmStatus, WorklistPage],
    counts: dict[str, int],
    request: Request,
    locale: str,
) -> tuple[list[dict[str, Any]], datetime | None]:
    """Build the sections of open alarms, and say when their lanes get out of date."""
    alarms = [row.alarm for page in pages.values() for row in page.rows]
    progress = await escalation_progress(session, alarms)
    sections, stale = [], []
    for status, page in pages.items():
        rows = []
        for row in page.rows:
            view = _worklist_row(row, locale)
            view["lane"] = lane_view(row.alarm, progress[row.alarm.id], locale)
            if view["lane"]["stale_after"]:
                stale.append(view["lane"]["stale_after"])
            rows.append(view)
        sections.append(
            {
                "status": status.value,
                "rows": rows,
                "count": _section_count(request, page, counts[status.value]),
                "all_url": _filter_url(request, locale, status=status.value)
                if page.next_cursor
                else None,
            }
        )
    return sections, min(stale, default=None)


async def _revision(session: AsyncSession, worker: WorkerStatus) -> str:
    """Name the state that the page shows: the alarms, the policy, and whether paging runs."""
    alarms = await dashboard_revision(session)
    return f"{alarms}:{await policy_version(session)}:{'up' if worker.up else 'down'}"


@router.get("/admin", response_class=HTMLResponse)
async def admin_dashboard(
    request: Request,
    status_filter: str | None = Query(default=None, alias="status"),
    severity_filter: str | None = Query(
        default=None, alias="severity", pattern=_CONSOLE_SEVERITY_PATTERN
    ),
    search: str | None = Query(default=None, max_length=120),
    sort_by: str = Query(default="created_at", pattern="^(created_at|status|severity)$"),
    order: str = Query(default="desc", pattern="^(asc|desc)$"),
    cursor: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=100),
    lang: str | None = Query(default=None),
    admin_session: str | None = Cookie(default=None),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    locale = requested_locale(request, lang)
    # The page renews itself. That must neither keep an idle session alive nor use up a
    # message that belongs to the next page somebody opens.
    background = is_background_request(request)
    browser_session = await session_from_request(
        request, settings, admin_session, extend=not background
    )
    worker = await read_worker_status(get_redis(request))
    page_revision = await _revision(session, worker)
    selected = next((item for item in AlarmStatus if item == status_filter), None)
    load = partial(
        list_worklist_page,
        session,
        severity_filter=severity_filter,
        search=search,
        sort_by=SortField(sort_by),
        sort_order=SortOrder(order),
    )
    open_pages: dict[AlarmStatus, WorklistPage] = {}
    closed: WorklistPage | None = None
    try:
        if selected in _OPEN:
            open_pages[selected] = await load(statuses=(selected,), cursor=cursor, limit=limit)
        else:
            closed_statuses = (selected,) if selected else _CLOSED
            closed = await load(statuses=closed_statuses, cursor=cursor, limit=limit)
    except InvalidAlarmCursor:
        return local_redirect(_filter_url(request, locale))
    if selected is None:
        for status in _OPEN:
            open_pages[status] = await load(statuses=(status,), cursor=None, limit=_OPEN_LIMIT)
    counts = await dashboard_counts(session, get_redis(request))
    longest = await list_worklist_page(
        session,
        statuses=(AlarmStatus.TRIGGERED,),
        severity_filter=None,
        search=None,
        sort_by=SortField.CREATED_AT,
        sort_order=SortOrder.ASC,
        cursor=None,
        limit=1,
    )
    sections, stale_after = await _open_sections(session, open_pages, counts, request, locale)
    paged = closed or (open_pages[selected] if selected else None)
    flash = None if background else await pop_flash(get_redis(request), browser_session)
    return render_page(
        request,
        "admin_worklist.html",
        locale,
        sections=sections,
        closed=None if closed is None else [_worklist_row(row, locale) for row in closed.rows],
        longest=next((_worklist_row(row, locale) for row in longest.rows), None),
        counts=counts,
        worker_missing=not worker.up,
        stale_in=max(0, round((stale_after - datetime.now(UTC)).total_seconds()))
        if stale_after
        else "",
        filters={
            "status": status_filter or "",
            "severity": severity_filter or "",
            "search": search or "",
            "sort_by": sort_by,
            "order": order,
        },
        severities=CONSOLE_SEVERITY_FILTERS,
        statuses=[status.value for status in AlarmStatus],
        reset_url=f"/admin?lang={locale}",
        export_csv_url=_export_url(status_filter, severity_filter, search, "csv"),
        export_json_url=_export_url(status_filter, severity_filter, search, "json"),
        poll_url=f"/admin/revision?lang={locale}",
        poll_interval=15,
        revision=page_revision,
        next_page_url=_next_page_url(request, paged.next_cursor if paged else None),
        operator_name=browser_session.operator_name,
        logout_action="/admin/logout",
        csrf_token=browser_session.csrf_token,
        flash=flash,
        simulation_enabled=settings.simulation_enabled,
    )


@router.get("/admin/revision")
async def admin_revision(
    request: Request,
    admin_session: str | None = Cookie(default=None),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> JSONResponse:
    await session_from_request(request, settings, admin_session, extend=False)
    worker = await read_worker_status(get_redis(request))
    return JSONResponse({"revision": await _revision(session, worker)})
