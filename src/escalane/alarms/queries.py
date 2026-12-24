"""Read-only alarm queries: filtered keyset pages, exports, statistics, and display labels."""

from __future__ import annotations

import base64
import uuid
from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import Select, String, and_, case, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from escalane.alarms.severity import (
    PRIORITY_ALL,
    PRIORITY_CRITICAL,
    PRIORITY_HIGH,
    PRIORITY_MEDIUM,
)
from escalane.persistence.models import Alarm, AlarmStatus, Person, Room, Site

# Severities the operator console offers as worklist and export filters.
CONSOLE_SEVERITY_FILTERS = (PRIORITY_CRITICAL, PRIORITY_HIGH, PRIORITY_MEDIUM)


class SortOrder(StrEnum):
    """Sort order for alarm listing."""

    DESC = "desc"
    ASC = "asc"


class SortField(StrEnum):
    """Fields available for sorting alarms."""

    CREATED_AT = "created_at"
    STATUS = "status"
    SEVERITY = "severity"


# Descending order puts the most urgent first, like the newest for the creation time.
_STATUS_URGENCY = {
    AlarmStatus.TRIGGERED: 3,
    AlarmStatus.ACKNOWLEDGED: 2,
    AlarmStatus.RESOLVED: 1,
    AlarmStatus.CANCELLED: 0,
}
_SEVERITY_URGENCY = {severity: -rank for rank, severity in enumerate(PRIORITY_ALL)}
_UNKNOWN_SEVERITY = -len(PRIORITY_ALL)


class InvalidAlarmCursor(ValueError):
    """Raised for a cursor that this query did not issue."""


@dataclass(frozen=True, slots=True)
class _PageBoundary:
    """Where a page ended: every value its order depends on, not only the alarm's ID.

    The boundary stays put when the alarm changes, is closed or is deleted before the
    next page is requested. Pages would otherwise repeat or skip alarms.
    """

    sort_by: SortField
    rank: int
    created_at: datetime
    alarm_id: uuid.UUID

    @classmethod
    def after(cls, alarm: Alarm, sort_by: SortField) -> _PageBoundary:
        rank = 0
        if sort_by == SortField.STATUS:
            rank = _STATUS_URGENCY[alarm.status]
        elif sort_by == SortField.SEVERITY:
            rank = _SEVERITY_URGENCY.get(alarm.severity, _UNKNOWN_SEVERITY)
        return cls(sort_by, rank, _as_utc(alarm.created_at), alarm.id)

    def encode(self) -> str:
        raw = f"{self.sort_by.value}|{self.rank}|{self.created_at.isoformat()}|{self.alarm_id}"
        return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")

    @classmethod
    def decode(cls, cursor: str, sort_by: SortField) -> _PageBoundary:
        try:
            raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
            field, rank, created_at, alarm_id = raw.split("|")
            boundary = cls(
                SortField(field),
                int(rank),
                _as_utc(datetime.fromisoformat(created_at)),
                uuid.UUID(alarm_id),
            )
        except ValueError as exc:
            raise InvalidAlarmCursor("Malformed cursor") from exc
        if abs(boundary.rank) > max(len(_STATUS_URGENCY), len(PRIORITY_ALL)):
            raise InvalidAlarmCursor("Malformed cursor")
        if boundary.sort_by != sort_by:
            raise InvalidAlarmCursor("Cursor belongs to another sort order")
        return boundary


def _as_utc(value: datetime) -> datetime:
    """SQLite returns naive UTC timestamps; PostgreSQL returns aware ones."""
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _sort_columns(sort_by: SortField) -> list[Any]:
    """Return the ordering columns, all sorted in the same direction."""
    if sort_by == SortField.STATUS:
        rank: list[Any] = [case(_STATUS_URGENCY, value=Alarm.status)]
    elif sort_by == SortField.SEVERITY:
        rank = [case(_SEVERITY_URGENCY, value=Alarm.severity, else_=_UNKNOWN_SEVERITY)]
    else:
        rank = []
    return [*rank, Alarm.created_at, Alarm.id]


@dataclass(frozen=True, slots=True)
class AlarmFilters:
    """Optional exact-match and creation-window filters shared by list and export reads."""

    status: AlarmStatus | None = None
    severity: str | None = None
    person_id: str | None = None
    room_id: str | None = None
    site_id: str | None = None
    device_id: str | None = None
    source: str | None = None
    created_after: datetime | None = None
    created_before: datetime | None = None


@dataclass(frozen=True, slots=True)
class AlarmPage:
    """One keyset page of alarms and the cursor for the next page, if any."""

    alarms: list[Alarm]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class WorklistRow:
    """One console worklist alarm with what is known about its person and place."""

    alarm: Alarm
    person: str | None
    room: str | None
    role: str | None = None
    floor: str | None = None
    site: str | None = None


@dataclass(frozen=True, slots=True)
class WorklistPage:
    """One keyset page of worklist rows and the cursor for the next page, if any."""

    rows: list[WorklistRow]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class AlarmStatistics:
    """Counts of active alarms in total, by present status, and by severity."""

    total: int
    by_status: dict[str, int]
    by_severity: dict[str, int]


def _active_alarms() -> Select[Any]:
    return select(Alarm).where(Alarm.deleted_at.is_(None))


def _apply_alarm_filters(stmt: Select[Any], filters: AlarmFilters) -> Select[Any]:
    """Apply common filter parameters to an alarm query."""
    equality_filters = [
        (Alarm.status, filters.status),
        (Alarm.severity, filters.severity),
        (Alarm.person_id, filters.person_id),
        (Alarm.room_id, filters.room_id),
        (Alarm.site_id, filters.site_id),
        (Alarm.device_id, filters.device_id),
        (Alarm.source, filters.source),
    ]
    for column, value in equality_filters:
        if value is not None:
            stmt = stmt.where(column == value)

    if filters.created_after is not None:
        stmt = stmt.where(Alarm.created_at >= filters.created_after)

    if filters.created_before is not None:
        stmt = stmt.where(Alarm.created_at <= filters.created_before)

    return stmt


async def _page_boundary(session: AsyncSession, cursor: str, sort_by: SortField) -> _PageBoundary:
    """Read a cursor, including the bare alarm IDs that earlier versions issued."""
    try:
        alarm = await session.get(Alarm, uuid.UUID(cursor))
    except ValueError:
        return _PageBoundary.decode(cursor, sort_by)
    if alarm is None:
        raise InvalidAlarmCursor("Unknown cursor")
    return _PageBoundary.after(alarm, sort_by)


def _beyond(boundary: _PageBoundary, sort_order: SortOrder) -> ColumnElement[bool]:
    """Match rows after the boundary: the first column that differs decides."""
    columns = _sort_columns(boundary.sort_by)
    values = [boundary.rank, boundary.created_at, boundary.alarm_id][-len(columns) :]
    alternatives: list[ColumnElement[bool]] = []
    for index, (column, value) in enumerate(zip(columns, values, strict=True)):
        equal = [col == val for col, val in zip(columns[:index], values[:index], strict=True)]
        further = column < value if sort_order == SortOrder.DESC else column > value
        alternatives.append(and_(*equal, further))
    return or_(*alternatives)


async def _keyset_rows(
    session: AsyncSession,
    stmt: Select[Any],
    *,
    cursor: str | None,
    sort_by: SortField,
    sort_order: SortOrder,
    limit: int,
) -> tuple[list[Any], str | None]:
    """Read ``limit`` rows after the cursor and the next cursor when more rows exist.

    ``stmt`` must select ``Alarm`` as its first column.
    """
    if cursor is not None:
        stmt = stmt.where(_beyond(await _page_boundary(session, cursor, sort_by), sort_order))
    columns = _sort_columns(sort_by)
    stmt = stmt.order_by(
        *(column.desc() if sort_order == SortOrder.DESC else column.asc() for column in columns)
    )
    rows = list((await session.execute(stmt.limit(limit + 1))).all())
    page = rows[:limit]
    more = len(rows) > limit and bool(page)
    return page, _PageBoundary.after(page[-1][0], sort_by).encode() if more else None


async def list_alarm_page(
    session: AsyncSession,
    filters: AlarmFilters,
    *,
    cursor: str | None,
    sort_by: SortField,
    sort_order: SortOrder,
    limit: int,
) -> AlarmPage:
    """Return one filtered, sorted keyset page of active alarms."""
    stmt = _apply_alarm_filters(_active_alarms(), filters)
    rows, next_cursor = await _keyset_rows(
        session, stmt, cursor=cursor, sort_by=sort_by, sort_order=sort_order, limit=limit
    )
    return AlarmPage(alarms=[row[0] for row in rows], next_cursor=next_cursor)


@dataclass(frozen=True, slots=True)
class AlarmExport:
    """The newest matching alarms, and whether older ones were left out."""

    alarms: list[Alarm]
    truncated: bool


async def list_alarms_for_export(
    session: AsyncSession, filters: AlarmFilters, *, limit: int, search: str | None = None
) -> AlarmExport:
    """Return at most ``limit`` filtered active alarms, newest first."""
    stmt = _apply_alarm_filters(_active_alarms(), filters)
    if search and search.strip():
        stmt = (
            stmt.outerjoin(Person, Person.id == Alarm.person_id)
            .outerjoin(Room, Room.id == Alarm.room_id)
            .where(_matches_search(search))
        )
    stmt = stmt.order_by(Alarm.created_at.desc(), Alarm.id.desc()).limit(limit + 1)
    alarms = list((await session.scalars(stmt)).all())
    return AlarmExport(alarms[:limit], truncated=len(alarms) > limit)


def _matches_search(search: str) -> ColumnElement[bool]:
    """Match the text an operator sees; typed % and _ are literal, not wildcards."""
    literal = search.strip().replace("\x00", "")
    literal = literal.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return or_(
        *(
            column.ilike(f"%{literal}%", escape="\\")
            for column in (
                cast(Alarm.id, String),
                Alarm.source,
                Alarm.event,
                Person.display_name,
                Room.label,
            )
        )
    )


def _labelled_alarms() -> Select[Any]:
    """Select every visible alarm in the column order of ``WorklistRow``."""
    return (
        select(Alarm, Person.display_name, Room.label, Person.role, Room.floor, Site.name)
        .outerjoin(Person, Person.id == Alarm.person_id)
        .outerjoin(Room, Room.id == Alarm.room_id)
        .outerjoin(Site, Site.id == func.coalesce(Room.site_id, Alarm.site_id))
        .where(Alarm.deleted_at.is_(None))
    )


async def labelled_alarm(session: AsyncSession, alarm: Alarm) -> WorklistRow:
    """Return one alarm with what is currently known about its person and place."""
    row = (await session.execute(_labelled_alarms().where(Alarm.id == alarm.id))).one_or_none()
    return WorklistRow(*row) if row else WorklistRow(alarm, None, None)


def _worklist_statement(
    statuses: Collection[AlarmStatus], severity_filter: str | None, search: str | None
) -> Select[Any]:
    """Build the labelled worklist query; an unknown severity is ignored."""
    stmt = _labelled_alarms()
    if statuses:
        stmt = stmt.where(Alarm.status.in_(statuses))
    if severity_filter in CONSOLE_SEVERITY_FILTERS:
        stmt = stmt.where(Alarm.severity == severity_filter)
    if search and search.strip():
        stmt = stmt.where(_matches_search(search))
    return stmt


async def list_worklist_page(
    session: AsyncSession,
    *,
    statuses: Collection[AlarmStatus] = (),
    severity_filter: str | None,
    search: str | None,
    sort_by: SortField,
    sort_order: SortOrder,
    cursor: str | None,
    limit: int,
) -> WorklistPage:
    """Return one console worklist page; no statuses means alarms in any status."""
    stmt = _worklist_statement(statuses, severity_filter, search)
    rows, next_cursor = await _keyset_rows(
        session, stmt, cursor=cursor, sort_by=sort_by, sort_order=sort_order, limit=limit
    )
    return WorklistPage(
        rows=[WorklistRow(*row) for row in rows],
        next_cursor=next_cursor,
    )


async def alarm_statistics(session: AsyncSession) -> AlarmStatistics:
    """Count active alarms per status and severity in one statement, so all sums agree."""
    rows = (
        await session.execute(
            select(Alarm.status, Alarm.severity, func.count(Alarm.id))
            .where(Alarm.deleted_at.is_(None))
            .group_by(Alarm.status, Alarm.severity)
        )
    ).all()
    by_status: Counter[str] = Counter()
    by_severity: Counter[str] = Counter()
    for status, severity, count in rows:
        by_status[status.value] += count
        by_severity[severity] += count
    return AlarmStatistics(
        total=by_status.total(), by_status=dict(by_status), by_severity=dict(by_severity)
    )
