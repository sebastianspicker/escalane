"""Capability-link ACK page.

The `ack_token` in the URL is the responder's authority to acknowledge the
alarm. The browser form still gets CSRF protection, so that a page from another origin
cannot submit it blindly.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import secrets
from functools import partial

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import FormData

from escalane.alarms.enrichment import enrich_alarm_context
from escalane.alarms.lifecycle import apply_alarm_state_change, get_alarm_by_ack_token
from escalane.config.errors import ConflictError, NotFoundError
from escalane.config.settings import Settings
from escalane.persistence.models import Alarm, AlarmStatus
from escalane.runtime.rate_limit import minute_bucket, rate_limit_key
from escalane.runtime.redis_atomic import increment_with_expiry
from escalane.web.ack_presentation import render_ack_page
from escalane.web.console import persist_requested_locale, requested_locale
from escalane.web.deps import (
    get_app_settings,
    get_client_ip,
    get_redis,
    get_session,
    is_secure_request,
)
from escalane.web.i18n import translate
from escalane.web.schemas import AckIn

router = APIRouter()
logger = logging.getLogger("escalane")

# Renamed from "csrf_token": an old Path=/ cookie of that name would be sent last
# and shadow the per-link cookie when the server parses the Cookie header.
_CSRF_COOKIE_NAME = "ack_csrf"

# Everybody who was paged gets the same link, and people on one network share an address.
# So a valid link is limited only by the ceiling per address.
_ADDRESS_RATE_MAX = 120
_UNKNOWN_LINK_RATE_MAX = 10
_RATE_WINDOW_SECONDS = 60
_LIMIT_TIMEOUT_SECONDS = 1.0
_CSRF_TOKEN = re.compile(r"[0-9a-f]{64}")


async def _count_request(request: Request, settings: Settings, limit: int, bucket: str) -> None:
    """Count one request per address and minute. Redis trouble never blocks a responder."""
    client_ip = get_client_ip(request, settings) or "unknown"
    try:
        async with asyncio.timeout(_LIMIT_TIMEOUT_SECONDS):
            count = await increment_with_expiry(
                get_redis(request),
                rate_limit_key(f"ack:{client_ip}{bucket}", minute_bucket()),
                _RATE_WINDOW_SECONDS + 10,
            )
    except Exception as exc:
        logger.warning("ack_rate_limit_unavailable", extra={"error": type(exc).__name__})
        return
    if count > limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="ack_rate_limited"
        )


async def _alarm_for_link(
    request: Request, session: AsyncSession, settings: Settings, ack_token: str
) -> Alarm:
    """Resolve a link; only guesses at links count against the small limit."""
    await _count_request(request, settings, _ADDRESS_RATE_MAX, "")
    try:
        alarm = await get_alarm_by_ack_token(session, ack_token)
    except NotFoundError:
        alarm = None
    if alarm is None:
        await _count_request(request, settings, _UNKNOWN_LINK_RATE_MAX, ":unknown")
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="ack_link_unknown")
    request.state.alarm_id = str(alarm.id)
    return alarm


def _csrf_matches(cookie: str | None, submitted: str) -> bool:
    return bool(
        cookie and submitted and secrets.compare_digest(cookie.encode(), submitted.encode())
    )


def _typed(form: FormData, field: str, limit: int) -> str:
    """Return what somebody typed, in a form that can be stored and shown again."""
    return str(form.get(field) or "").replace("\x00", "").strip()[:limit]


async def _ack_response(
    request: Request,
    session: AsyncSession,
    alarm: Alarm,
    ack_token: str,
    *,
    lang: str | None,
    csrf_token: str,
    status_code: int = 200,
    error: str | None = None,
    values: dict[str, str] | None = None,
) -> HTMLResponse:
    """Render the page for this link and keep its CSRF cookie usable for an hour.

    The browser that acknowledged is remembered for a day, so that whoever has the alarm
    is told so again after a reload.
    """
    locale = requested_locale(request, lang)
    yours = _csrf_matches(alarm.meta.get("ack_browser"), _fingerprint(csrf_token))
    response = HTMLResponse(
        render_ack_page(
            alarm,
            await enrich_alarm_context(session, alarm),
            ack_action=f"/a/{ack_token}?lang={locale}",
            page_url=f"/a/{ack_token}",
            locale=locale,
            csrf_token=csrf_token,
            error=translate(error, locale) if error else None,
            values=values,
            yours=yours,
        ),
        status_code=status_code,
    )
    if alarm.status != AlarmStatus.TRIGGERED and _CSRF_COOKIE_NAME not in request.cookies:
        # Nothing to press, so no token is needed. A link opened from webmail arrives
        # without the cookie, and a new one would replace the one that says "yours".
        persist_requested_locale(request, response)
        return response
    response.set_cookie(
        key=_CSRF_COOKIE_NAME,
        value=csrf_token,
        # One cookie per link, so opening a second alarm link keeps the first usable.
        path=f"/a/{ack_token}",
        httponly=True,
        secure=is_secure_request(request, get_app_settings(request)),
        samesite="strict",
        max_age=86400 if yours else 3600,
    )
    persist_requested_locale(request, response)
    return response


def _fingerprint(csrf_token: str) -> str:
    """Identify the browser without storing a value that could be sent back to us."""
    return hashlib.sha256(csrf_token.encode()).hexdigest()


def _page_token(cookie: str | None) -> str:
    """Keep the token of a page that is already open, so opening the link twice is fine."""
    return cookie if cookie and _CSRF_TOKEN.fullmatch(cookie) else secrets.token_hex(32)


@router.get("/a/{ack_token}", response_class=HTMLResponse)
async def ack_page(
    request: Request,
    ack_token: str,
    lang: str | None = Query(default=None),
    csrf_cookie: str | None = Cookie(default=None, alias=_CSRF_COOKIE_NAME),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """Render the acknowledgement page and issue a one-hour CSRF cookie."""
    alarm = await _alarm_for_link(request, session, get_app_settings(request), ack_token)
    return await _ack_response(
        request, session, alarm, ack_token, lang=lang, csrf_token=_page_token(csrf_cookie)
    )


@router.post("/a/{ack_token}", response_class=HTMLResponse)
async def ack_submit(
    request: Request,
    ack_token: str,
    lang: str | None = Query(default=None),
    csrf_cookie: str | None = Cookie(default=None, alias=_CSRF_COOKIE_NAME),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """Validate the ACK form, transition the alarm, and enqueue follow-up events."""
    alarm = await _alarm_for_link(request, session, get_app_settings(request), ack_token)
    form = await request.form()
    submitted_token = str(form.get("csrf_token") or "")
    page = partial(
        _ack_response,
        request,
        session,
        alarm,
        ack_token,
        lang=lang,
        csrf_token=_page_token(csrf_cookie),
    )
    # Longer than allowed by a little, so that the schema can still tell and say so.
    values = {"acked_by": _typed(form, "acked_by", 200), "note": _typed(form, "note", 3000)}
    if alarm.status != AlarmStatus.TRIGGERED:
        # Nothing to press any more. The page says who has the alarm or that it is closed.
        return await page(values=values)
    if not _csrf_matches(csrf_cookie, submitted_token):
        # The page was open for too long. A second press works, with everything kept.
        return await page(
            status_code=status.HTTP_403_FORBIDDEN, error="ack_press_again", values=values
        )
    try:
        payload = AckIn(acked_by=values["acked_by"] or None, note=values["note"] or None)
    except ValidationError:
        return await page(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, error="ack_too_long", values=values
        )

    try:
        outcome = await apply_alarm_state_change(
            session,
            get_redis(request),
            alarm,
            target_status=AlarmStatus.ACKNOWLEDGED,
            actor=payload.acked_by,
            note=payload.note,
            browser=_fingerprint(submitted_token),
            logger=logger,
        )
        if outcome.pending:
            logger.warning(
                "ack_event_delivery_pending",
                extra={"alarm_id": str(alarm.id), "published": outcome.published},
            )
    except ConflictError:
        logger.info("ack_after_close", extra={"alarm_id": str(alarm.id)})
    return await page(values=values)
