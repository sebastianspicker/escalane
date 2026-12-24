"""Turn the escalation of an open alarm into the lane that the console draws."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any

from escalane.alarms.progress import PAGE_RECOVERY_MAX_AGE, PageProgress, StepProgress
from escalane.persistence.models import Alarm, AlarmStatus
from escalane.web.alarm_events import aware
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


def _outcome(page: PageProgress, locale: str, *, alone: bool, retried: bool) -> str:
    """Say what became of one contact, by name unless the step has no other."""
    result = "failed" if page.result in {"error", "pending"} and not retried else page.result
    key = f"result_{result}" if result else "lane_not_yet"
    word = translate(key, locale) if key in CATALOGUE["en"] else str(result)
    who = "" if alone else f"{page.label}, "
    return f"{who}{_channel(page, locale)}: {word}"


def _moment(at: datetime) -> dict[str, str]:
    at = at.astimezone(UTC)
    return {"iso": at.isoformat(), "text": f"{at:%H:%M} UTC"}


def _station(step: StepProgress, locale: str, now: datetime, active: bool) -> dict[str, Any]:
    """Describe one step: whom it pages and what is known about each of them.

    ``active`` says that somebody still pages for this alarm. That ends with an answer, and
    after a day.
    """
    pages = list(step.pages.values())
    sent = [page for page in pages if page.result == "ok"]
    failed = [page for page in pages if page.result and page.result != "ok"]
    untried = [page for page in pages if not page.result]
    outcome = partial(_outcome, locale=locale, alone=len(pages) == 1, retried=active)
    station: dict[str, Any] = {
        # A page that was sent must not be credited to somebody who did not get one.
        "label": _names(page.label for page in sent or pages) or translate("lane_nobody", locale),
        "problems": [outcome(page) for page in failed],
        "notes": [outcome(page) for page in untried] if (sent or failed) and active else [],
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
    elif not active:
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
    active = waiting and now - aware(alarm.created_at) < PAGE_RECOVERY_MAX_AGE
    reached = max((index for index, step in enumerate(steps) if step.tried), default=-1)
    size = _MAX_STATIONS if waiting else _MAX_STATIONS - 1
    first = max(0, min(reached - 1, len(steps) - size))
    shown = steps[first : first + size]
    stations = [_station(step, locale, now, active) for step in shown]
    for station, step, following in zip(stations, shown, shown[1:], strict=False):
        length = (following.due_at - step.due_at).total_seconds()
        if following.tried:
            station["fill"] = 100
        elif active and length > 0 and step.tried:
            elapsed = (now - step.due_at).total_seconds()
            station["fill"] = round(100 * min(1.0, max(0.0, elapsed / length)))
            station["from"], station["to"] = step.due_at.isoformat(), following.due_at.isoformat()
    if not waiting and alarm.acked_at:
        name = alarm.acked_by or translate("responder_without_name", locale)
        stop = {"state": "stop", "label": name, "problems": [], "notes": [], "fill": 0}
        stop |= {"text": translate("lane_stop", locale), "time": _moment(aware(alarm.acked_at))}
        position = max(0, reached - first + 1)
        if position:
            stations[position - 1]["fill"] = 100
        stations.insert(position, stop)
    if waiting and not active:
        for station in stations:
            if station["state"] == "spared":
                station |= {"state": "failed", "text": None}
                station["problems"] = [translate("lane_too_old", locale)]
    return {
        "stations": stations,
        "earlier": first,
        "later": len(steps) - first - len(shown),
        "stale_after": _stale_after(steps, now) if active else None,
    }


def _stale_after(steps: Sequence[StepProgress], now: datetime) -> datetime | None:
    """Return when this lane has news: after the next page, or soon if one is under way."""
    if any((step.tried or step.due_at <= now) and not step.settled for step in steps):
        return now + timedelta(seconds=_SETTLING_SECONDS)
    upcoming = [step.due_at for step in steps if step.due_at > now and not step.tried]
    return min(upcoming) + timedelta(seconds=_SETTLING_SECONDS) if upcoming else None
