from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

from storeops.bootstrap import ensure_login_roles
from storeops.config import Settings
from storeops.db import Engines
from tests.factories import make_customer, make_order, make_product

NOW = datetime(2026, 12, 11, tzinfo=UTC)
TABLES = {
    "customers", "products", "orders", "order_items", "returns", "return_items",
    "cancellations", "order_notes", "pending_actions", "api_keys", "audit_log",
}  # fmt: skip

AUDIT_INSERT = (
    "INSERT INTO audit_log (at, request_id, actor, transport, tool, args, outcome) "
    "VALUES (now(), 'r1', 'tester', 'stdio', 'find_customer', '{}', 'ok')"
)


def test_migrations_apply_to_empty_database(engines: Engines, admin_engine: Engine) -> None:
    assert set(inspect(admin_engine).get_table_names()) >= TABLES


def _order_id(admin_engine: Engine) -> int:
    with Session(admin_engine) as s, s.begin():
        order = make_order(s, make_customer(s), [(make_product(s), 1)], now=NOW)
        return order.id


def test_read_role_cannot_write_business_tables(
    engines: Engines, admin_engine: Engine, clean_db: None
) -> None:
    order_id = _order_id(admin_engine)
    with pytest.raises(ProgrammingError, match="permission denied"), engines.read.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO order_notes (order_id, body, actor, idempotency_key, created_at) "
                "VALUES (:oid, 'x', 'a', 'k', now())"
            ),
            {"oid": order_id},
        )


@pytest.mark.parametrize("who", ["read", "write"])
def test_no_app_role_can_change_audit_log(engines: Engines, clean_db: None, who: str) -> None:
    engine = getattr(engines, who)
    with engine.begin() as conn:
        conn.execute(text(AUDIT_INSERT))
    for statement in ("UPDATE audit_log SET actor = 'x'", "DELETE FROM audit_log"):
        with pytest.raises(ProgrammingError, match="permission denied"), engine.begin() as conn:
            conn.execute(text(statement))


def test_write_role_cannot_change_product_price(
    engines: Engines, admin_engine: Engine, clean_db: None
) -> None:
    with Session(admin_engine) as s, s.begin():
        product_id = make_product(s).id
    with pytest.raises(ProgrammingError, match="permission denied"), engines.write.begin() as conn:
        conn.execute(
            text("UPDATE products SET price_cents = 1 WHERE id = :pid"), {"pid": product_id}
        )
    with engines.write.begin() as conn:
        conn.execute(text("UPDATE products SET stock_qty = 3 WHERE id = :pid"), {"pid": product_id})


def test_stock_cannot_go_negative(engines: Engines, admin_engine: Engine, clean_db: None) -> None:
    with Session(admin_engine) as s, s.begin():
        product_id = make_product(s).id
    with pytest.raises(IntegrityError), engines.write.begin() as conn:
        conn.execute(
            text("UPDATE products SET stock_qty = -1 WHERE id = :pid"), {"pid": product_id}
        )


def test_ensure_login_roles_is_idempotent(admin_engine: Engine, settings: Settings) -> None:
    ensure_login_roles(admin_engine, settings)
    ensure_login_roles(admin_engine, settings)


PENDING_INSERT = (
    "INSERT INTO pending_actions (token, action, args, actor, expires_at) "
    "VALUES ('t', 'cancel', '{}', 'a', now())"
)


def test_read_role_has_no_access_to_pending_actions(engines: Engines, clean_db: None) -> None:
    for statement in ("SELECT * FROM pending_actions", PENDING_INSERT):
        with (
            pytest.raises(ProgrammingError, match="permission denied"),
            engines.read.begin() as conn,
        ):
            conn.execute(text(statement))


def test_write_role_can_insert_where_granted(
    engines: Engines, admin_engine: Engine, clean_db: None
) -> None:
    order_id = _order_id(admin_engine)
    with engines.write.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO order_notes (order_id, body, actor, idempotency_key, created_at) "
                "VALUES (:oid, 'x', 'a', 'k', now())"
            ),
            {"oid": order_id},
        )
        conn.execute(
            text(
                "INSERT INTO cancellations (order_id, reason, refund_cents, actor, created_at) "
                "VALUES (:oid, 'r', 0, 'a', now())"
            ),
            {"oid": order_id},
        )
        conn.execute(text(PENDING_INSERT))
        assert conn.execute(text("SELECT count(*) FROM pending_actions")).scalar_one() == 1
