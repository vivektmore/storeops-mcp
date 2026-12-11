"""API keys and the caller identity (principal) that tools check scopes against."""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from storeops.config import Settings
from storeops.db import ApiKey
from storeops.errors import ConflictError, PermissionDenied
from storeops.models import Scope

KEY_PREFIX = "sok_"


@dataclass(frozen=True)
class Principal:
    actor: str
    scopes: frozenset[Scope]
    transport: Literal["stdio", "http"]


def generate_key() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(32)


def hash_key(key: str) -> str:
    # Keys are high-entropy random tokens, so a fast hash is enough (no salt or stretching needed).
    return hashlib.sha256(key.encode()).hexdigest()


def create_api_key(
    session: Session,
    name: str,
    scopes: frozenset[Scope],
    now: datetime,
    key: str | None = None,
) -> str:
    """Store the hash of a new key and return the plain key; shown once, never stored."""
    plain = key if key is not None else generate_key()
    existing = session.scalars(select(ApiKey).where(ApiKey.key_hash == hash_key(plain))).first()
    if existing is not None:
        if existing.name != name:
            raise ConflictError("this API key is already registered under a different name")
        return plain
    session.add(
        ApiKey(
            name=name,
            key_hash=hash_key(plain),
            scopes=sorted(scopes),
            created_at=now,
        )
    )
    session.flush()
    return plain


def verify_api_key(session: Session, presented: str) -> Principal | None:
    """Return the key's principal, or None when the key is unknown or revoked."""
    row = session.scalars(
        select(ApiKey).where(ApiKey.key_hash == hash_key(presented), ApiKey.revoked_at.is_(None))
    ).first()
    if row is None:
        return None
    return Principal(actor=row.name, scopes=frozenset(row.scopes), transport="http")


def parse_bearer(header: str | None) -> str | None:
    """Extract the token from `Authorization: Bearer <token>`, or None if malformed."""
    if not header:
        return None
    parts = header.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return parts[1]


def require_scope(principal: Principal, scope: Scope) -> None:
    if scope not in principal.scopes:
        raise PermissionDenied(f"this API key does not have the '{scope.value}' scope")


def stdio_principal(settings: Settings) -> Principal:
    return Principal(actor=settings.stdio_actor, scopes=settings.stdio_scopes, transport="stdio")
