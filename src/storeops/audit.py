"""Append-only audit log. Personal data is masked before it is written."""

import re
from collections.abc import Mapping
from datetime import datetime

from sqlalchemy import insert
from sqlalchemy.orm import Session

from storeops.auth import Principal
from storeops.db import AuditLog
from storeops.models import AuditOutcome

PHONE_PATTERN = re.compile(r"^\+?[\d\s().-]{7,}$")
MIN_PHONE_DIGITS = 7
MAX_DETAIL_CHARS = 500


def mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}"


def mask_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    return f"***-{digits[-4:]}"


def _looks_like_email(value: str) -> bool:
    _, at, domain = value.partition("@")
    return bool(at) and "." in domain


def _looks_like_phone(value: str) -> bool:
    return bool(PHONE_PATTERN.match(value)) and sum(c.isdigit() for c in value) >= MIN_PHONE_DIGITS


def _mask_value(value: object) -> object:
    if isinstance(value, str):
        if _looks_like_email(value):
            return mask_email(value)
        if _looks_like_phone(value):
            return mask_phone(value)
        return value
    if isinstance(value, Mapping):
        return mask_args(value)
    if isinstance(value, list | tuple):
        return [_mask_value(item) for item in value]
    return value


def mask_args(args: Mapping[str, object]) -> dict[str, object]:
    return {key: _mask_value(value) for key, value in args.items()}


def record(
    session: Session,
    *,
    request_id: str,
    principal: Principal,
    tool: str,
    args: Mapping[str, object],
    outcome: AuditOutcome,
    detail: str | None,
    now: datetime,
) -> None:
    # inline() skips RETURNING id (it would need SELECT on audit_log, and the app roles
    # are deliberately insert-only).
    session.execute(
        insert(AuditLog)
        .inline()
        .values(
            at=now,
            request_id=request_id,
            actor=principal.actor,
            transport=principal.transport,
            tool=tool,
            args=mask_args(args),
            outcome=outcome,
            detail=detail[:MAX_DETAIL_CHARS] if detail is not None else None,
        )
    )
