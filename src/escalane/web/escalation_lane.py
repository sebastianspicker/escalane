"""Turn the escalation of an open alarm into the lane that the console draws."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from escalane.alarms.progress import PageProgress, StepProgress
from escalane.persistence.models import Alarm, AlarmStatus
from escalane.web.i18n import CATALOGUE, translate

# More stations do not fit beside the room on a desk screen.
_MAX_STATIONS = 4
# A page is on its way: the worker needs a moment, and a failed one is tried again.
_SETTLING_SECONDS = 15


def _names(values: Iterable[str]) -> str:
    unique = list(dict.fromkeys(values))
    more = f" +{len(unique) - 2}" if len(unique) > 2 else ""
    return ", ".join(unique[:2]) + more


def _channel(page: PageProgress, locale: str) -> str:
    key = f"channel_{page.channel}"
    return translate(key, locale) if key in CATALOGUE["en"] else page.channel


def _result(page: PageProgress, locale: str) -> str:
    key = f"result_{page.result}"
    word = translate(key, locale) if key in CATALOGUE["en"] else str(page.result)
    return f"{_channel(page, locale)}: {word}"


def _moment(at: datetime) -> dict[str, str]:
    at = at.astimezone(UTC)
    return {"iso": at.isoformat(), "text": f"{at:%H:%M} UTC"}


def _station(step: StepProgress, locale: str, now: datetime, waiting: bool) -> dict[str, Any]:
    """Describe one step: whom it pages and what is known about it."""
    pages = list(step.pages.values())
    sent = [page for page in pages if page.result == "ok"]
    failed = [page for page in pages if page.result and page.result != "ok"]
    station: dict[str, Any] = {
        "label": _names(page.label for page in pages) or translate("lane_nobody", locale),
        "problems": [_result(page, locale) for page in failed],
        "text": None,
        "time": None,
        "fill": 0,
    }
    channels = _names(_channel(page, locale) for page in sent or pages)
    if sent:
        station["state"] = "sent"
        station["text"] = translate("lane_sent", locale, channel=channels)
        station["time"] = _moment(max(page.at for page in sent if page.at))
    elif failed:
        station["state"] = "failed"
    elif not waiting:
        station["state"] = "spared"
        station["text"] = translate("lane_spared", locale)
    elif step.due_at <= now:
        station["state"] = "due"
        station["text"] = translate("lane_due", locale)
    else:
        station["state"] = "next"
        station["text"] = translate("lane_next", locale, channel=channels)
        station["time"] = _moment(step.due_at)
    return station


def lane_view(
    alarm: Alarm, steps: Sequence[StepProgress], locale: str, *, now: datetime | None = None
) -> dict[str, Any]:
    """Return the stations around the current one, and when the lane gets out of date.

    An answer puts a stop into the lane, right after the last step that was carried out.
    """
    now = now or datetime.now(UTC)
    waiting = alarm.status == AlarmStatus.TRIGGERED
    reached = max((index for index, step in enumerate(steps) if step.tried), default=-1)
    size = _MAX_STATIONS if waiting else _MAX_STATIONS - 1
    first = max(0, min(reached - 1, len(steps) - size))
    shown = steps[first : first + size]
    stations = [_station(step, locale, now, waiting) for step in shown]
    for station, step, following in zip(stations, shown, shown[1:], strict=False):
        length = (following.due_at - step.due_at).total_seconds()
        if following.tried:
            station["fill"] = 100
        elif waiting and length > 0 and step.tried:
            elapsed = (now - step.due_at).total_seconds()
            station["fill"] = round(100 * min(1.0, max(0.0, elapsed / length)))
            station["from"], station["to"] = step.due_at.isoformat(), following.due_at.isoformat()
    if not waiting and alarm.acked_at:
        at = alarm.acked_at if alarm.acked_at.tzinfo else alarm.acked_at.replace(tzinfo=UTC)
        name = alarm.acked_by or translate("responder_without_name", locale)
        stop = {"state": "stop", "label": name, "problems": [], "fill": 0}
        stop |= {"text": translate("lane_stop", locale), "time": _moment(at)}
        position = max(0, reached - first + 1)
        if position:
            stations[position - 1]["fill"] = 100
        stations.insert(position, stop)
    return {
        "stations": stations,
        "earlier": first,
        "later": len(steps) - first - len(shown),
        "stale_after": _stale_after(steps, now) if waiting else None,
    }


def _stale_after(steps: Sequence[StepProgress], now: datetime) -> datetime | None:
    """Return when this lane has news: after the next page, or soon if one is under way."""
    settling = [
        step
        for step in steps
        if (step.due_at <= now and not step.tried)
        or any(page.result in {"error", "pending"} for page in step.pages.values())
    ]
    if settling:
        return now + timedelta(seconds=_SETTLING_SECONDS)
    upcoming = [step.due_at for step in steps if step.due_at > now and not step.tried]
    return min(upcoming) + timedelta(seconds=_SETTLING_SECONDS) if upcoming else None
