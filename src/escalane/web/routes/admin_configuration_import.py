"""Seed import preview and apply routes for the administrative configuration console."""

from __future__ import annotations

from fastapi import APIRouter, Cookie, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from escalane.config.errors import ConflictError, ValidationError
from escalane.config.settings import Settings
from escalane.configuration.importer import (
    apply_seed_import,
    apply_seed_payload,
    parse_seed_payload,
    seed_digest,
    seed_digest_matches,
)
from escalane.web.admin_session import pop_flash, set_flash
from escalane.web.console import (
    action_session,
    local_redirect,
    render_page,
    requested_locale,
    session_from_request,
)
from escalane.web.deps import get_app_settings, get_redis, get_session
from escalane.web.problem_texts import problem_text

router = APIRouter()


@router.get("/admin/configuration/import", response_class=HTMLResponse)
async def admin_import_page(
    request: Request,
    lang: str | None = Query(default=None),
    admin_session: str | None = Cookie(default=None),
    settings: Settings = Depends(get_app_settings),
) -> HTMLResponse:
    locale = requested_locale(request, lang)
    browser_session = await session_from_request(request, settings, admin_session, extend=True)
    return render_page(
        request,
        "admin_import.html",
        locale,
        csrf_token=browser_session.csrf_token,
        operator_name=browser_session.operator_name,
        logout_action="/admin/logout",
        preview=None,
        error=None,
        seed_text="",
        flash=await pop_flash(get_redis(request), browser_session),
    )


@router.post("/admin/configuration/import", response_class=HTMLResponse)
async def admin_import_submit(
    request: Request,
    seed_text: str = Form(..., max_length=1_048_576),
    action: str = Form(..., pattern="^(preview|apply)$"),
    content_hash: str | None = Form(default=None),
    csrf_token: str | None = Form(default=None),
    admin_session: str | None = Cookie(default=None),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    locale = requested_locale(request, request.query_params.get("lang"))
    browser_session = await action_session(request, settings, admin_session, csrf_token)
    raw = seed_text.encode()
    digest = seed_digest(raw)

    def editor(
        status_code: int = 200, *, preview: object = None, error: str | None = None
    ) -> HTMLResponse:
        """Show the editor again with the submitted text, so that nothing typed is lost."""
        return render_page(
            request,
            "admin_import.html",
            locale,
            status_code=status_code,
            csrf_token=browser_session.csrf_token,
            operator_name=browser_session.operator_name,
            logout_action="/admin/logout",
            seed_text=seed_text,
            preview=preview,
            error=error,
        )

    if action == "apply" and not seed_digest_matches(content_hash, digest):
        raise HTTPException(status_code=409, detail="import_preview_is_stale")
    try:
        data = parse_seed_payload("application/x-yaml", raw)
        if action == "preview":
            summary = await apply_seed_payload(session, data=data, settings=settings, commit=False)
            return editor(preview={"hash": digest, "summary": summary})
        await apply_seed_import(
            session,
            data=data,
            digest=digest,
            settings=settings,
            operator_name=browser_session.operator_name,
            request_id=getattr(request.state, "request_id", None),
        )
    except ValidationError as exc:
        return editor(400, error=problem_text(exc.message, locale))
    except ConflictError as exc:
        return editor(409, error=problem_text(exc.message, locale))
    await set_flash(get_redis(request), browser_session, "success", "import_applied")
    return local_redirect(f"/admin/configuration/import?lang={locale}")
