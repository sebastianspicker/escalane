"""Render alarm exports as downloadable JSON or formula-safe CSV responses."""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from fastapi.responses import StreamingResponse

from escalane.alarms.queries import AlarmExport
from escalane.persistence.models import Alarm
from escalane.web.schemas import AlarmOut, ExportFormat

# A spreadsheet may split at semicolons, tabs or line breaks as well as at commas, so a
# formula can start after any of them. The byte order mark makes Excel read UTF-8.
_CSV_FORMULA_START = re.compile(r"(^|[;\t\r\n])(?=[\"\s]*[=+\-@\t\r])")
_BYTE_ORDER_MARK = "\ufeff"
_EXPORT_TIMESTAMP_FORMAT = "%Y%m%d_%H%M%S"
_CSV_FIELD_NAMES = [
    "id",
    "status",
    "source",
    "event",
    "created_at",
    "person_id",
    "room_id",
    "site_id",
    "device_id",
    "severity",
    "silent",
    "zammad_ticket_id",
    "acked_at",
    "acked_by",
    "resolved_at",
    "resolved_by",
    "cancelled_at",
    "cancelled_by",
]


def _sanitize_csv_value(value: Any) -> Any:
    """Prevent CSV formula injection by marking every possible cell start as text."""
    return _CSV_FORMULA_START.sub(r"\1'", value) if isinstance(value, str) else value


def _export_filename(extension: str, *, truncated: bool) -> str:
    timestamp = datetime.now(UTC).strftime(_EXPORT_TIMESTAMP_FORMAT)
    return f"alarms_export_{timestamp}{'_partial' if truncated else ''}.{extension}"


def _json_export_content(alarms: Sequence[Alarm]) -> str:
    data = [
        AlarmOut.model_validate(alarm, from_attributes=True).model_dump(mode="json")
        for alarm in alarms
    ]
    return json.dumps(data, indent=2, default=str)


def _csv_export_content(alarms: Sequence[Alarm]) -> str:
    output = io.StringIO()
    output.write(_BYTE_ORDER_MARK)
    writer = csv.DictWriter(output, fieldnames=_CSV_FIELD_NAMES, extrasaction="ignore")
    writer.writeheader()
    for alarm in alarms:
        writer.writerow(_csv_export_row(alarm))
    return output.getvalue()


def _csv_export_row(alarm: Alarm) -> dict[str, Any]:
    row = {name: getattr(alarm, name, None) for name in _CSV_FIELD_NAMES}
    for dt_field in ["created_at", "acked_at", "resolved_at", "cancelled_at"]:
        dt_val = row[dt_field]
        if dt_val is not None and hasattr(dt_val, "isoformat"):
            row[dt_field] = dt_val.isoformat()
    return {key: _sanitize_csv_value(value) for key, value in row.items()}


def alarm_export_response(export: AlarmExport, export_format: ExportFormat) -> StreamingResponse:
    """Send alarms as a JSON or CSV attachment that says when it is not complete."""
    alarms = export.alarms
    if export_format == ExportFormat.JSON:
        content = _json_export_content(alarms)
        media_type = "application/json"
        filename = _export_filename("json", truncated=export.truncated)
    else:
        content = _csv_export_content(alarms)
        media_type = "text/csv"
        filename = _export_filename("csv", truncated=export.truncated)

    return StreamingResponse(
        iter([content]),
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Export-Truncated": str(export.truncated).lower(),
        },
    )
