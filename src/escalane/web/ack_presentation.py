"""Jinja context construction for the responder acknowledgement page."""

from __future__ import annotations

from typing import Any

from escalane.alarms.enrichment import EnrichedAlarmContext
from escalane.persistence.models import Alarm, AlarmStatus
from escalane.web.i18n import translation_context
from escalane.web.templating import render_template


def _view(alarm: Alarm, just_acknowledged: bool | None) -> str:
    """Name the one thing the responder has to know."""
    if alarm.status == AlarmStatus.TRIGGERED:
        return "open"
    if alarm.status == AlarmStatus.ACKNOWLEDGED:
        return "yours" if just_acknowledged else "taken"
    return "closed"


def render_ack_page(
    alarm: Alarm,
    enriched: EnrichedAlarmContext,
    *,
    ack_action: str,
    page_url: str,
    locale: str,
    csrf_token: str = "",
    error: str | None = None,
    values: dict[str, str] | None = None,
    just_acknowledged: bool | None = None,
) -> str:
    """Render a capability-link ACK page without exposing hidden alarm fields to the browser.

    ``just_acknowledged`` is None for a page view, and otherwise says whether this request
    acknowledged the alarm. A closed alarm shows no person or place: links stay in message
    histories for years.
    """
    view = _view(alarm, just_acknowledged)
    details: dict[str, Any] = {"id": str(alarm.id), "status": alarm.status.value, "view": view}
    if view != "closed":
        details |= {
            "person": enriched.get("person_name") or alarm.person_id or "-",
            "room": enriched.get("room_label") or alarm.room_id or "-",
            "created_at": alarm.created_at.isoformat(timespec="minutes"),
            "created_at_iso": alarm.created_at.isoformat(),
            "acked_by": alarm.acked_by,
            "acked_at": alarm.acked_at.isoformat(timespec="minutes") if alarm.acked_at else None,
        }
    values = values or {}
    context: dict[str, Any] = {
        **translation_context(locale),
        "asset_url": "/admin/assets/ui.css",
        "script_url": "/admin/assets/ui.js",
        "current_path": page_url,
        # Responders have no console session, so the page offers no way to the sign-in.
        "worklist_url": None,
        "alarm": details,
        "ack_action": ack_action,
        "csrf_token": csrf_token,
        "error": error,
        "values": values,
        "note_lost": just_acknowledged is False and bool(values.get("note")),
    }
    return render_template("ack.html", **context)
