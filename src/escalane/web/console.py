"""Shared utilities for the session-authenticated operator console."""

from __future__ import annotations

from typing import Annotated, Any
from urllib.parse import urlparse

from fastapi import Cookie, Depends, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from escalane.config.settings import Settings
from escalane.web.admin_session import (
    SESSION_COOKIE,
    SESSION_TTL_SECONDS,
    AdminSession,
    require_admin_session,
    validate_admin_csrf,
)
from escalane.web.deps import get_app_settings, get_redis, is_secure_request
from escalane.web.i18n import (
    SUPPORTED_LOCALES,
    canonical_locale,
    normalise_locale,
    translation_context,
)
from escalane.web.templating import render_template

UiLanguage = Annotated[str | None, Query()]
UiSessionCookie = Annotated[str | None, Cookie()]


def requested_locale(request: Request, explicit: str | None) -> str:
    if explicit in SUPPORTED_LOCALES:
        return canonical_locale(explicit)
    persisted = request.cookies.get("ui_locale")
    if persisted in SUPPORTED_LOCALES:
        return canonical_locale(persisted)
    return canonical_locale(normalise_locale(request.headers.get("accept-language")))


def local_redirect(target: str, *, fallback: str = "/admin") -> RedirectResponse:
    """Redirect with 303 only to a same-site absolute path, otherwise to the fallback path."""
    candidate = target.replace("\\", "")
    parsed = urlparse(candidate)
    if (
        parsed.scheme == ""
        and parsed.netloc == ""
        and candidate.startswith("/")
        and not candidate.startswith("//")
    ):
        return RedirectResponse(candidate, status_code=303)
    return RedirectResponse(fallback, status_code=303)


def base_context(request: Request, locale: str, **values: Any) -> dict[str, Any]:
    settings = getattr(request.app.state, "settings", None)
    return {
        **translation_context(locale),
        "current_path": request.url.path,
        "current_query": kept_query(request),
        "worklist_url": f"/admin?lang={locale}",
        "asset_url": "/admin/assets/ui.css",
        "script_url": "/admin/assets/ui.js",
        "simulation_enabled": bool(settings and settings.simulation_enabled),
        **values,
    }


def is_background_request(request: Request) -> bool:
    """Return whether ui.js asks on its own, and not somebody who opens a page."""
    return request.headers.get("x-requested-with") == "EscalaneUI"


def persist_requested_locale(request: Request, response: Response) -> None:
    """Remember a language that the person has just chosen."""
    if is_background_request(request):
        return
    chosen = request.query_params.get("lang")
    if chosen in SUPPORTED_LOCALES:
        response.set_cookie(
            "ui_locale", canonical_locale(chosen), max_age=31_536_000, samesite="lax"
        )


def kept_query(request: Request) -> list[tuple[str, str]]:
    """Return the query parameters that a language change must not lose."""
    return [(key, value) for key, value in request.query_params.multi_items() if key != "lang"]


def render_page(
    request: Request,
    template: str,
    locale: str,
    *,
    status_code: int = 200,
    **context: Any,
) -> HTMLResponse:
    response = HTMLResponse(
        render_template(template, **base_context(request, locale, **context)),
        status_code=status_code,
    )
    persist_requested_locale(request, response)
    refreshed = getattr(request.state, "refreshed_admin_session", None)
    if refreshed is not None:
        # Slide the cookie with the Redis TTL so active operators are not cut off
        # 60 minutes after login; idle sessions still expire after one TTL.
        token, settings = refreshed
        response.set_cookie(
            SESSION_COOKIE,
            token,
            httponly=True,
            secure=is_secure_request(request, settings),
            samesite="strict",
            max_age=SESSION_TTL_SECONDS,
        )
    return response


async def session_from_request(
    request: Request,
    settings: Settings,
    token: str | None,
    *,
    extend: bool,
) -> AdminSession:
    browser_session = await require_admin_session(
        get_redis(request), settings, token, extend=extend
    )
    if extend:
        request.state.refreshed_admin_session = (browser_session.token, settings)
    return browser_session


async def action_session(
    request: Request,
    settings: Settings,
    token: str | None,
    csrf_token: str | None,
) -> AdminSession:
    browser_session = await session_from_request(request, settings, token, extend=True)
    validate_admin_csrf(browser_session, csrf_token)
    return browser_session


async def page_session(
    request: Request,
    lang: UiLanguage = None,
    admin_session: UiSessionCookie = None,
    settings: Settings = Depends(get_app_settings),
) -> tuple[str, AdminSession]:
    """Resolve page locale and the extended operator session together."""
    locale = requested_locale(request, lang)
    return locale, await session_from_request(request, settings, admin_session, extend=True)


UiPageContext = Annotated[tuple[str, AdminSession], Depends(page_session)]
