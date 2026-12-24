"""Turn alarm facts into words in the console language."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from escalane.web.i18n import CATALOGUE, translate

_ACTIONS = {"ack", "resolve", "cancel", "delete"}


def _known(key: str, fallback: str, locale: str) -> str:
    return translate(key, locale) if key in CATALOGUE["en"] else fallback


def describe_event(event: Mapping[str, Any], locale: str) -> str:
    """Return one timeline entry, such as ``Step 1, SMS to Night desk: sent``."""
    if event["kind"] == "note":
        return _describe_note(event, locale)
    channel = _known(f"channel_{event['channel']}", event["channel"], locale)
    target = event["target"]
    recipient = translate("event_recipient", locale, channel=channel, target=target)
    parts = [
        translate("event_step", locale, step=event["step"]) if event["step"] is not None else None,
        recipient if target else channel,
    ]
    result = _known(f"result_{event['result']}", event["result"], locale)
    return f"{', '.join(part for part in parts if part)}: {result}"


def duration_text(start: datetime, end: datetime) -> str:
    """Return a duration the way ui.js keeps counting it, such as ``4 min`` or ``1 h 5 min``."""
    minutes = max(0, int((aware(end) - aware(start)).total_seconds() // 60))
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h {minutes % 60} min"


def aware(value: datetime) -> datetime:
    """SQLite returns naive UTC timestamps; PostgreSQL returns aware ones."""
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def place_text(floor: str | None, site: str | None, locale: str) -> str:
    """Say where a room is, as far as the records know."""
    parts = (translate("floor_label", locale, floor=floor) if floor else None, site)
    return ", ".join(part for part in parts if part)


def _describe_note(event: Mapping[str, Any], locale: str) -> str:
    actor, action, text = event["actor"], event["action"], event["text"]
    if action not in _ACTIONS:
        return f"{actor or translate('event_unknown_actor', locale)}: {text}"
    unnamed = "event_unnamed_responder" if action == "ack" else "event_unknown_actor"
    line = translate(f"event_{action}", locale, actor=actor or translate(unnamed, locale))
    return f"{line}: {text}" if text else line
