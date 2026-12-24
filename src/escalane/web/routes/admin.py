"""Privileged JSON endpoints for bootstrap devices, policy, and seed data."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from escalane.config.settings import Settings
from escalane.configuration.devices import (
    DeviceUpsertConflictError,
    upsert_device,
)
from escalane.configuration.importer import (
    MAX_SEED_BYTES,
    apply_seed_import,
    parse_seed_payload,
    seed_digest,
)
from escalane.configuration.policy import apply_escalation_policy
from escalane.web.deps import get_app_settings, get_session, require_admin
from escalane.web.schemas import (
    DeviceUpsertIn,
    EscalationPolicyIn,
    to_escalation_policy_command,
)

router = APIRouter(prefix="/v1/admin", dependencies=[Depends(require_admin)])


def _declared_seed_content_length(content_length: str | None) -> int | None:
    """Reject oversized seed uploads before buffering their request body."""
    if content_length is None:
        return None
    if not content_length.isascii() or not content_length.isdigit():
        raise HTTPException(status_code=400, detail="Invalid Content-Length header")
    normalized_length = content_length.lstrip("0") or "0"
    if len(normalized_length) > len(str(MAX_SEED_BYTES)):
        declared_length = MAX_SEED_BYTES + 1
    else:
        declared_length = int(normalized_length)
    if declared_length > MAX_SEED_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=(
                f"Seed payload too large ({declared_length} bytes). Maximum: {MAX_SEED_BYTES} bytes"
            ),
        )
    return declared_length


@router.post("/devices", status_code=status.HTTP_201_CREATED)
async def admin_create_device(
    request: Request,
    body: DeviceUpsertIn,
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    """Create a device, or change the sent fields of the device with this token."""
    try:
        device_id = await upsert_device(
            session,
            device_token=body.device_token,
            values=body.model_dump(exclude_unset=True, exclude={"id", "device_token"}),
            new_id=body.id,
            request_id=getattr(request.state, "request_id", None),
        )
    except DeviceUpsertConflictError as exc:
        raise HTTPException(status_code=409, detail="device_upsert_conflict") from exc
    return {"ok": "true", "device_id": device_id}


@router.post("/escalation-policy", status_code=status.HTTP_201_CREATED)
async def admin_set_escalation_policy(
    request: Request,
    body: EscalationPolicyIn,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, str]:
    """Create or replace the escalation policy."""
    policy_id = await apply_escalation_policy(
        session,
        to_escalation_policy_command(body),
        settings=settings,
        request_id=getattr(request.state, "request_id", None),
    )
    return {"ok": "true", "policy_id": policy_id}


@router.post("/seed")
async def admin_seed(
    request: Request,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, str]:
    """Seed the database with devices, persons, rooms, and sites."""
    _declared_seed_content_length(request.headers.get("content-length"))
    raw = await request.body()
    if len(raw) > MAX_SEED_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Seed payload too large ({len(raw)} bytes). Maximum: {MAX_SEED_BYTES} bytes",
        )
    content_type = request.headers.get("content-type", "application/json").split(";")[0].strip()

    data = parse_seed_payload(content_type, raw)
    await apply_seed_import(
        session,
        data=data,
        digest=seed_digest(raw),
        settings=settings,
        operator_name="api",
        request_id=getattr(request.state, "request_id", None),
    )
    return {"ok": "true"}
