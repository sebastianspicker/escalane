"""Parse and apply operator-provided seed payloads."""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
from collections.abc import Callable
from functools import partial
from typing import Any

import yaml
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from escalane.config.errors import ConflictError, EscalaneError, ValidationError
from escalane.config.settings import Settings
from escalane.configuration.audit import add_admin_audit_event
from escalane.configuration.seed import SeedSummary, apply_seed

logger = logging.getLogger("escalane")
_IMPORT_ATTEMPTS = 3
# PostgreSQL: deadlock_detected and lock_not_available.
_LOCK_CONFLICTS = frozenset({"40P01", "55P03"})
_YAML_TYPES = {
    "application/x-yaml",
    "application/yaml",
    "application/yml",
    "text/yaml",
    "text/x-yaml",
}


MAX_SEED_BYTES = 1_048_576  # 1 MB
_MAX_SEED_DEPTH = 64
_MAX_SEED_NODES = 10_000


def _yaml_children(node: yaml.Node, depth: int) -> list[tuple[yaml.Node, int]]:
    """Return the next traversal entries for one composed YAML node."""
    next_depth = depth + 1
    if isinstance(node, yaml.SequenceNode):
        return [(child, next_depth) for child in node.value]
    if isinstance(node, yaml.MappingNode):
        return [(child, next_depth) for key_value in node.value for child in key_value]
    return []


def _reject_repeated_keys(node: yaml.MappingNode) -> None:
    """YAML parsers keep the last of two equal keys, which would drop a whole section."""
    seen: set[str] = set()
    for key, _value in node.value:
        if isinstance(key, yaml.ScalarNode):
            if key.value in seen:
                raise ValidationError(
                    f"Seed repeats the key {key.value[:100]!r} in line {key.start_mark.line + 1}"
                )
            seen.add(key.value)


def _validate_yaml_nodes(node: yaml.Node | None) -> None:
    """Reject aliases and bound the composed graph before safe construction."""
    if node is None:
        return
    seen: set[int] = set()
    stack: list[tuple[yaml.Node, int]] = [(node, 1)]
    while stack:
        current, depth = stack.pop()
        node_id = id(current)
        if node_id in seen:
            raise ValidationError("YAML aliases are not allowed in seed payloads")
        seen.add(node_id)
        if len(seen) > _MAX_SEED_NODES or depth > _MAX_SEED_DEPTH:
            raise ValidationError("Seed payload exceeds structural complexity limits")
        if isinstance(current, yaml.MappingNode):
            _reject_repeated_keys(current)
        stack.extend(_yaml_children(current, depth))


def _validate_payload_complexity(data: Any) -> None:
    """Bound parsed JSON/YAML values even when the parser accepts them."""
    nodes = 0
    stack: list[tuple[Any, int]] = [(data, 1)]
    while stack:
        current, depth = stack.pop()
        nodes += 1
        if nodes > _MAX_SEED_NODES or depth > _MAX_SEED_DEPTH:
            raise ValidationError("Seed payload exceeds structural complexity limits")
        if isinstance(current, dict):
            for key, value in current.items():
                stack.append((key, depth + 1))
                stack.append((value, depth + 1))
        elif isinstance(current, list):
            stack.extend((value, depth + 1) for value in current)


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValidationError("Seed repeats a key")
    return result


def parse_seed_payload(content_type: str, raw: bytes) -> dict[str, Any]:
    """Parse a JSON or YAML seed payload after enforcing the size limit."""
    if len(raw) > MAX_SEED_BYTES:
        raise ValidationError(
            f"Seed payload too large ({len(raw)} bytes). Maximum allowed: {MAX_SEED_BYTES} bytes"
        )
    if content_type in _YAML_TYPES:
        try:
            _validate_yaml_nodes(yaml.compose(raw, Loader=yaml.SafeLoader))
            data = yaml.safe_load(raw) or {}
        except (RecursionError, yaml.YAMLError) as exc:
            raise ValidationError("Invalid YAML seed payload") from exc
    else:
        try:
            data = json.loads(raw or b"{}", object_pairs_hook=_unique_keys)
        except (json.JSONDecodeError, RecursionError, UnicodeDecodeError) as exc:
            raise ValidationError("Invalid JSON seed payload") from exc

    _validate_payload_complexity(data)

    if not isinstance(data, dict):
        raise ValidationError("Seed payload must be a JSON/YAML object")

    return data


def seed_digest(raw: bytes) -> str:
    """Return the content hash that ties an import preview to its apply request."""
    return hashlib.sha256(raw).hexdigest()


def seed_sections(data: dict[str, Any]) -> list[str]:
    """Return the sorted top-level sections present in parsed seed data."""
    return sorted(str(key) for key in data)


def seed_digest_matches(content_hash: str | None, digest: str) -> bool:
    """Compare a previewed content hash with the current digest in constant time."""
    return content_hash is not None and secrets.compare_digest(
        content_hash.encode(), digest.encode()
    )


async def apply_seed_payload(
    session: AsyncSession,
    *,
    data: dict[str, Any],
    settings: Settings,
    commit: bool = True,
    before_each_attempt: Callable[[], object] = lambda: None,
) -> SeedSummary:
    """Apply parsed seed data, or only try it; nothing is stored unless all of it is valid.

    An import and a button press lock the same rows in a different order. If PostgreSQL
    ends the import to let the press through, the import starts again from the top.
    """
    for attempt in range(1, _IMPORT_ATTEMPTS + 1):
        try:
            before_each_attempt()
            return await apply_seed(session, data, settings, commit=commit)
        except IntegrityError as exc:
            await session.rollback()
            raise ConflictError(
                "Seed data conflicts with a concurrent or referenced resource"
            ) from exc
        except DBAPIError as exc:
            await session.rollback()
            if getattr(exc.orig, "sqlstate", None) not in _LOCK_CONFLICTS:
                raise
            logger.warning("seed_import_lock_conflict", extra={"attempt": attempt})
        except EscalaneError:
            await session.rollback()
            raise
    raise ConflictError("Seed data was in use by other work. Import it again.")


async def apply_seed_import(
    session: AsyncSession,
    *,
    data: dict[str, Any],
    digest: str,
    settings: Settings,
    operator_name: str,
    request_id: str | None,
) -> SeedSummary:
    """Audit and apply a seed import in one transaction."""
    record_import = partial(
        add_admin_audit_event,
        session,
        operator_name=operator_name,
        action="import",
        resource_type="configuration",
        resource_id=digest,
        changed_fields={"content_hash": digest, "sections": seed_sections(data)},
        request_id=request_id,
    )
    # A rolled back attempt loses its audit record too, so each attempt writes its own.
    return await apply_seed_payload(
        session, data=data, settings=settings, before_each_attempt=record_import
    )
