"""Pure payload builders used by the notification service facade."""

from __future__ import annotations

from typing import Any, TypedDict

from escalane.alarms.enrichment import EnrichedAlarmContext
from escalane.alarms.severity import PRIORITY_CRITICAL, PRIORITY_HIGH, PRIORITY_LOW, PRIORITY_MEDIUM
from escalane.providers.base import ZammadTicketConfig

TAG_EMERGENCY = "notfall"
TAG_SILENT = "silent"
UNKNOWN_CONTEXT = "unbekannt"
_CRITICAL_PRIORITY = 3


class NotificationPayload(TypedDict):
    """Payload built by NotificationService._build_notification_payload()."""

    title: str
    body: str
    tags: list[str]
    priority: int
    step_no: int
    alarm_id: str


def priority_for_severity(severity: str) -> int:
    """Map an alarm severity to an external-system priority ID."""
    priority_map = {
        PRIORITY_CRITICAL: _CRITICAL_PRIORITY,
        PRIORITY_HIGH: 2,
        PRIORITY_MEDIUM: 2,
        PRIORITY_LOW: 1,
    }
    return priority_map.get(severity, _CRITICAL_PRIORITY)


def build_title(enriched: EnrichedAlarmContext, step_no: int) -> str:
    """Build the notification title for an escalation step."""
    person = enriched.get("person_name") or UNKNOWN_CONTEXT
    room = enriched.get("room_label") or UNKNOWN_CONTEXT

    if step_no == 0:
        return f"NOTFALLALARM - {person} - {room}"
    return f"ESKALATION Stufe {step_no} - {person} - {room}"


def build_tags(step_no: int, severity: str) -> list[str]:
    """Build notification tags from the escalation step and severity."""
    tags = []
    if step_no == 0:
        tags.append(TAG_EMERGENCY)
    if severity == PRIORITY_CRITICAL:
        tags.append(TAG_SILENT)
    return tags


def build_zammad_ticket_payload(
    payload: NotificationPayload, zammad_config: ZammadTicketConfig
) -> dict[str, Any]:
    """Build the Zammad ticket request from a notification payload.

    Zammad reads ``tags`` as one comma-separated string and rejects a list.
    """
    priority_id = payload["priority"]
    if priority_id == _CRITICAL_PRIORITY:
        priority_id = zammad_config.priority_id_p0
    return {
        "title": payload["title"],
        "group": zammad_config.group,
        "priority_id": priority_id,
        "state_id": zammad_config.state_id_new,
        "customer_id": zammad_config.customer,
        "tags": ",".join(payload["tags"]),
        "article": {
            "subject": "Alarm ausgelöst (silent)",
            "body": payload["body"],
            "type": "note",
            "internal": True,
        },
    }
