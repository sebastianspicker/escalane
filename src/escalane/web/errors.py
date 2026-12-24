"""Map domain and HTTP errors to stable JSON or localized HTML responses."""

from __future__ import annotations

import logging
from typing import cast

from fastapi import FastAPI, Request, status
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ExceptionHandler

from escalane.config.errors import (
    ConfigurationError,
    ConflictError,
    EscalaneError,
    NotFoundError,
    ValidationError,
)
from escalane.web.i18n import (
    SUPPORTED_LOCALES,
    normalise_locale,
    translate,
    translation_context,
)
from escalane.web.problem_texts import problem_text
from escalane.web.templating import render_template

logger = logging.getLogger("escalane")


# Every key that a browser route raises. Anything else is shown as the general message
# for its status, never as a raw key.
_BROWSER_MESSAGES = {
    "csrf_invalid": {
        "en": "Security validation failed. Reload the page and try again.",
        "de": "Die Sicherheitsprüfung ist fehlgeschlagen. Laden Sie die Seite neu.",
    },
    "session_expired": {
        "en": "Your session has expired. New alarms are not shown here until you sign in again.",
        "de": "Ihre Sitzung ist abgelaufen. Neue Alarme erscheinen hier erst, wenn Sie sich "
        "wieder anmelden.",
    },
    "session_invalid": {
        "en": "The admin key was changed. Sign in with the new key.",
        "de": "Der Admin-Schlüssel wurde geändert. Melden Sie sich mit dem neuen Schlüssel an.",
    },
    "login_required": {
        "en": "You are signed out. New alarms are not shown here until you sign in.",
        "de": "Sie sind abgemeldet. Neue Alarme erscheinen hier erst, wenn Sie sich anmelden.",
    },
    "admin_key_missing": {
        "en": "Sign-in is not set up on this server. ADMIN_API_KEY is missing.",
        "de": "Die Anmeldung ist auf diesem Server nicht eingerichtet. ADMIN_API_KEY fehlt.",
    },
    "not_found": {
        "en": "This record does not exist or has been removed.",
        "de": "Dieser Eintrag existiert nicht oder wurde entfernt.",
    },
    "conflict": {
        "en": "This record has changed or no longer allows this action. "
        "Reload the page to see its current state.",
        "de": "Dieser Eintrag wurde geändert oder lässt diese Aktion nicht mehr zu. "
        "Laden Sie die Seite neu, um den aktuellen Stand zu sehen.",
    },
    "invalid_request": {
        "en": "The submitted data is not valid. Check your entries and try again.",
        "de": "Die übermittelten Daten sind ungültig. Prüfen Sie die Eingaben und "
        "versuchen Sie es erneut.",
    },
    "server_error": {
        "en": "The server could not complete this request. Try again. If it keeps "
        "happening, give your administrator the reference below.",
        "de": "Der Server konnte die Anfrage nicht ausführen. Versuchen Sie es erneut. Wenn "
        "der Fehler bleibt, nennen Sie Ihrer Administration die Referenz unten.",
    },
    "payload_too_large": {
        "en": "The submitted text is too large.",
        "de": "Der übermittelte Text ist zu groß.",
    },
    "method_not_allowed": {
        "en": "This address belongs to a button and cannot be opened directly.",
        "de": "Diese Adresse gehört zu einer Schaltfläche und lässt sich nicht direkt öffnen.",
    },
    "ack_link_unknown": {
        "en": "This link does not belong to an alarm. Check that you opened the whole link "
        "from the message.",
        "de": "Dieser Link gehört zu keinem Alarm. Prüfen Sie, ob Sie den vollständigen Link "
        "aus der Nachricht geöffnet haben.",
    },
    "ack_rate_limited": {
        "en": "Too many requests from your network. Wait one minute, then reload this page.",
        "de": "Zu viele Anfragen aus Ihrem Netz. Warten Sie eine Minute und laden Sie die "
        "Seite dann neu.",
    },
    "reason_required": {
        "en": "Enter a reason. Nothing was changed.",
        "de": "Geben Sie einen Grund an. Es wurde nichts geändert.",
    },
    "note_required": {
        "en": "The note is empty. Nothing was saved.",
        "de": "Die Notiz ist leer. Es wurde nichts gespeichert.",
    },
    "selection_required": {
        "en": "No alarm was selected. Nothing was changed.",
        "de": "Es war kein Alarm ausgewählt. Es wurde nichts geändert.",
    },
    "invalid_history_cursor": {
        "en": "This link to older activity is not valid. Open the alarm again.",
        "de": "Dieser Link zu älteren Einträgen ist ungültig. Öffnen Sie den Alarm erneut.",
    },
    "simulation_disabled": {
        "en": "This page exists only in simulation mode.",
        "de": "Diese Seite gibt es nur im Simulationsmodus.",
    },
    "configuration_page_not_found": {
        "en": "This configuration page does not exist.",
        "de": "Diese Konfigurationsseite existiert nicht.",
    },
    "resource_not_found": {
        "en": "This record does not exist or has been removed.",
        "de": "Dieser Eintrag existiert nicht oder wurde entfernt.",
    },
    "deactivate_before_delete": {
        "en": "Deactivate this record before you delete it.",
        "de": "Deaktivieren Sie den Eintrag, bevor Sie ihn löschen.",
    },
    "resource_is_referenced_deactivate_instead": {
        "en": "Other records or past alarms refer to this record, so it cannot be deleted. "
        "Deactivate it instead.",
        "de": "Andere Einträge oder frühere Alarme verweisen auf diesen Eintrag, daher lässt er "
        "sich nicht löschen. Deaktivieren Sie ihn stattdessen.",
    },
    "value_in_use_or_missing_reference": {
        "en": "Another record already uses one of these values, or a record you refer to does "
        "not exist. Nothing was changed.",
        "de": "Ein anderer Eintrag verwendet einen dieser Werte bereits, oder ein angegebener "
        "Eintrag existiert nicht. Es wurde nichts geändert.",
    },
    "active_dependencies": {
        "en": "{count} active records still use this one. Move or deactivate them first.",
        "de": "{count} aktive Einträge verwenden diesen noch. Ordnen Sie diese zuerst neu zu "
        "oder deaktivieren Sie sie.",
    },
    "field_required": {
        "en": "Fill in the field “{field}”. Nothing was changed.",
        "de": "Füllen Sie das Feld „{field}“ aus. Es wurde nichts geändert.",
    },
    "import_preview_is_stale": {
        "en": "The text differs from the one you previewed. Preview it again, then import it.",
        "de": "Der Text weicht von der Vorschau ab. Erstellen Sie die Vorschau erneut und "
        "importieren Sie dann.",
    },
    "invalid_policy": {
        "en": "The policy is not valid. Check the JSON and that every step has a number, a "
        "delay and at least one target.",
        "de": "Die Regel ist ungültig. Prüfen Sie das JSON und ob jede Stufe eine Nummer, eine "
        "Verzögerung und mindestens ein Ziel hat.",
    },
    "only_default_policy_is_editable": {
        "en": "Only the policy with the ID “default” is used and can be edited.",
        "de": "Nur die Regel mit der ID „default“ wird verwendet und lässt sich bearbeiten.",
    },
    "new_target_address_required": {
        "en": "A new target needs an address.",
        "de": "Ein neues Ziel braucht eine Adresse.",
    },
}
_STATUS_MESSAGES = {
    400: "invalid_request",
    403: "csrf_invalid",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    422: "invalid_request",
}


def _browser_message(detail: object, status_code: int, locale: str) -> str:
    """Translate an error key; unknown details fall back to the message for the status."""
    key = str(detail)
    values: dict[str, object] = {}
    if isinstance(detail, dict) and "active_dependencies" in detail:
        key, values = "active_dependencies", {"count": detail["active_dependencies"]}
    elif key not in _BROWSER_MESSAGES and key.endswith("_required"):
        field = key.removesuffix("_required")
        key, values = "field_required", {"field": translate(field, locale)}
    if key not in _BROWSER_MESSAGES:
        key = _STATUS_MESSAGES.get(status_code, "server_error")
    return _BROWSER_MESSAGES[key][locale].format(**values)


def _is_browser_path(path: str) -> bool:
    return path.startswith("/admin") or path.startswith("/a/")


def _return_url(path: str, status_code: int, method: str = "GET") -> str | None:
    """Offer a way out that leads somewhere that exists for this audience."""
    if status_code == status.HTTP_401_UNAUTHORIZED:
        return "/admin/login"
    if status_code == status.HTTP_404_NOT_FOUND:
        # Responders have no console session; a link back would be a dead end.
        return None if path.startswith("/a/") else "/admin"
    if method != "GET" and path.startswith("/admin"):
        # Console actions are POST-only; linking back to them would answer 405.
        return "/admin"
    return path


def _error_locale(request: Request) -> str:
    chosen = request.query_params.get("lang")
    if chosen not in SUPPORTED_LOCALES:
        chosen = request.cookies.get("ui_locale")
    if chosen not in SUPPORTED_LOCALES:
        chosen = request.headers.get("accept-language")
    return normalise_locale(chosen)


def _browser_error_page(
    request: Request, status_code: int, detail: object, reason: str | None = None
) -> HTMLResponse:
    locale = _error_locale(request)
    message = _browser_message(detail, status_code, locale)
    if reason:
        message = f"{message} ({problem_text(reason, locale)})"
    path = request.url.path
    responder = path.startswith("/a/")
    context = {
        **translation_context(locale),
        "asset_url": "/admin/assets/ui.css",
        "script_url": "/admin/assets/ui.js",
        # Responders have no console session, so nothing here may lead to the sign-in.
        "worklist_url": None if responder else "/admin",
        # Only a page that a browser can load again offers the language form.
        "current_path": path if request.method == "GET" else None,
        "error": {
            "message": message,
            "reference": getattr(request.state, "request_id", None),
            "return_url": _return_url(path, status_code, request.method),
        },
    }
    return HTMLResponse(render_template("error.html", **context), status_code=status_code)


def server_error_response(request: Request) -> Response:
    """Answer an unexpected failure in the form the caller understands."""
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    if _is_browser_path(request.url.path):
        return _browser_error_page(request, status_code, "server_error")
    return JSONResponse(status_code=status_code, content={"detail": "Internal server error"})


async def browser_http_error_handler(request: Request, exc: StarletteHTTPException):
    """Render localized HTML failures for browser routes while keeping API errors JSON."""
    if not _is_browser_path(request.url.path):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    return _browser_error_page(request, exc.status_code, exc.detail)


async def validation_error_handler(request: Request, exc: ValidationError):
    """Expose domain validation failures as structured 400 responses with diagnostic logs."""
    logger.warning(
        "validation_error",
        extra={"error": exc.message, "field": exc.field, "details": exc.details},
    )
    if _is_browser_path(request.url.path):
        return _browser_error_page(
            request, status.HTTP_400_BAD_REQUEST, "invalid_request", reason=exc.message
        )
    return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=exc.to_dict())


async def request_validation_error_handler(request: Request, exc: RequestValidationError):
    """Render malformed browser form/query input as a page; APIs keep FastAPI's 422 JSON."""
    if _is_browser_path(request.url.path):
        return _browser_error_page(
            request, status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_request"
        )
    return await request_validation_exception_handler(request, exc)


async def not_found_error_handler(request: Request, exc: NotFoundError):
    """Convert missing domain resources to an auditable 404 response."""
    logger.info(
        "resource_not_found",
        extra={"resource_type": exc.resource_type, "resource_id": exc.resource_id},
    )
    if _is_browser_path(request.url.path):
        return _browser_error_page(request, status.HTTP_404_NOT_FOUND, "not_found")
    return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=exc.to_dict())


async def conflict_error_handler(request: Request, exc: ConflictError):
    """Convert optimistic-concurrency or state conflicts to an explicit 409 response."""
    logger.warning("conflict_error", extra={"error": exc.message, "details": exc.details})
    if _is_browser_path(request.url.path):
        return _browser_error_page(request, status.HTTP_409_CONFLICT, "conflict")
    return JSONResponse(status_code=status.HTTP_409_CONFLICT, content=exc.to_dict())


async def configuration_error_handler(request: Request, exc: ConfigurationError):
    """Log misconfiguration internally and avoid leaking deployment details to callers."""
    logger.error("configuration_error", extra={"error": exc.message, "details": exc.details})
    if _is_browser_path(request.url.path):
        return server_error_response(request)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"error": "Internal configuration error"},
    )


async def generic_error_handler(request: Request, exc: EscalaneError):
    """Provide a safe fallback for domain errors not covered by a specific handler."""
    logger.error(
        "unhandled_escalane_error",
        extra={"error": exc.message, "details": exc.details},
    )
    if _is_browser_path(request.url.path):
        return server_error_response(request)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"error": "Internal server error"},
    )


def install_exception_handlers(app: FastAPI) -> None:
    """Install standardized error handlers without nesting their implementations."""
    handlers = {
        StarletteHTTPException: browser_http_error_handler,
        RequestValidationError: request_validation_error_handler,
        ValidationError: validation_error_handler,
        NotFoundError: not_found_error_handler,
        ConflictError: conflict_error_handler,
        ConfigurationError: configuration_error_handler,
        EscalaneError: generic_error_handler,
    }
    for exception_type, handler in handlers.items():
        app.add_exception_handler(exception_type, cast(ExceptionHandler, handler))
