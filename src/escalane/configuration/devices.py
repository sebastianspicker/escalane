"""Bootstrap device upsert by device token."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from escalane.config.errors import ConflictError
from escalane.configuration.audit import add_admin_audit_event
from escalane.configuration.master_data import lock_active_referenced_parents
from escalane.persistence.models import Device


class DeviceUpsertConflictError(ConflictError):
    """Raised when a concurrent or referential change blocks a device upsert."""


async def upsert_device(
    session: AsyncSession,
    *,
    device_token: str,
    values: Mapping[str, Any],
    new_id: str | None = None,
    request_id: str | None = None,
) -> str:
    """Change the named fields of the device with this token, or add the device.

    Fields that are not in ``values`` keep what is stored. Overwriting them would take
    the person and the room away from a device whose MAC address is corrected.
    """
    device: Device | None = await session.scalar(
        select(Device).where(Device.device_token == device_token).with_for_update(key_share=True)
    )
    parents = {
        field: values.get(field, getattr(device, field, None)) for field in ("person_id", "room_id")
    }
    active = device.active if device else True
    await lock_active_referenced_parents(
        session, resource_name="devices", values={**parents, "active": active}
    )
    action = "update" if device else "create"
    if device is None:
        device = Device(id=new_id or f"device:{uuid.uuid4()}", device_token=device_token)
        device.vendor, device.model_family = "yealink", "T5"
        session.add(device)
    else:
        device.version += 1
    for field, value in values.items():
        setattr(device, field, value)
    device_id = device.id
    add_admin_audit_event(
        session,
        operator_name="api",
        action=action,
        resource_type="devices",
        resource_id=device_id,
        changed_fields=values,
        request_id=request_id,
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise DeviceUpsertConflictError("Device upsert conflicts with existing data") from exc
    return device_id
