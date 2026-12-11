from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from storeops.audit import record
from storeops.auth import create_api_key, hash_key, verify_api_key
from storeops.db import ApiKey, AuditLog, Engines
from storeops.errors import ConflictError
from storeops.models import AuditOutcome, Scope

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
BOTH = frozenset({Scope.READ, Scope.WRITE})


@pytest.mark.usefixtures("clean_db")
def test_created_key_verifies_with_its_scopes(admin_engine: Engine, engines: Engines) -> None:
    with Session(admin_engine) as s, s.begin():
        key = create_api_key(s, "support-agent", BOTH, NOW)
    with Session(engines.read) as s:
        principal = verify_api_key(s, key)
        assert verify_api_key(s, "sok_wrong") is None
    assert principal is not None
    assert principal.actor == "support-agent"
    assert principal.scopes == frozenset({Scope.READ, Scope.WRITE})
    assert principal.transport == "http"


@pytest.mark.usefixtures("clean_db")
def test_revoked_key_does_not_verify(admin_engine: Engine, engines: Engines) -> None:
    with Session(admin_engine) as s, s.begin():
        key = create_api_key(s, "old-agent", BOTH, NOW)
    with admin_engine.begin() as conn:
        conn.execute(text("UPDATE api_keys SET revoked_at = now()"))
    with Session(engines.read) as s:
        assert verify_api_key(s, key) is None


@pytest.mark.usefixtures("clean_db")
def test_only_hash_is_stored(admin_engine: Engine) -> None:
    with Session(admin_engine) as s, s.begin():
        key = create_api_key(s, "support-agent", BOTH, NOW)
    with admin_engine.connect() as conn:
        row = conn.execute(text("SELECT to_jsonb(api_keys)::text FROM api_keys")).scalar_one()
    assert key not in row
    assert hash_key(key) in row


@pytest.mark.usefixtures("clean_db")
def test_bootstrap_key_is_reused_and_name_clash_rejected(admin_engine: Engine) -> None:
    with Session(admin_engine) as s, s.begin():
        first = create_api_key(s, "support-agent", BOTH, NOW, key="sok_fixed")
        again = create_api_key(s, "support-agent", BOTH, NOW, key="sok_fixed")
        assert first == again == "sok_fixed"
    with Session(admin_engine) as s, s.begin(), pytest.raises(ConflictError):
        create_api_key(s, "other-name", BOTH, NOW, key="sok_fixed")
    with Session(admin_engine) as s:
        assert len(s.scalars(select(ApiKey)).all()) == 1


@pytest.mark.usefixtures("clean_db")
def test_audit_record_stores_masked_args(admin_engine: Engine, engines: Engines) -> None:
    with Session(admin_engine) as s, s.begin():
        key = create_api_key(s, "support-agent", BOTH, NOW)
    with Session(engines.read) as s:
        principal = verify_api_key(s, key)
    assert principal is not None
    with Session(engines.write) as s, s.begin():
        record(
            s,
            request_id="req-1",
            principal=principal,
            tool="find_customer",
            args={"email": "jane.doe@example.com"},
            outcome=AuditOutcome.OK,
            detail="x" * 600,
            now=NOW,
        )
    with Session(admin_engine) as s:
        row = s.scalars(select(AuditLog)).one()
    assert row.args == {"email": "j***@example.com"}
    assert row.actor == "support-agent"
    assert row.transport == "http"
    assert row.outcome is AuditOutcome.OK
    assert row.detail is not None
    assert len(row.detail) == 500
