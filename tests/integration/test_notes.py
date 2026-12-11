from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from storeops.db import Engines, OrderNote
from storeops.errors import ConflictError, NotFound
from storeops.models import OrderStatus
from storeops.notes import add_order_note
from tests.factories import make_customer, make_order, make_product

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _two_orders(admin_engine: Engine) -> tuple[str, str]:
    with Session(admin_engine) as s, s.begin():
        customer = make_customer(s)
        lines = [(make_product(s), 1)]
        first = make_order(s, customer, lines, OrderStatus.PLACED, now=NOW)
        second = make_order(s, customer, lines, OrderStatus.PLACED, now=NOW)
        return first.number, second.number


def _note_count(admin_engine: Engine) -> int:
    with Session(admin_engine) as s:
        return s.scalar(select(func.count()).select_from(OrderNote)) or 0


@pytest.mark.usefixtures("clean_db")
def test_note_added(admin_engine: Engine, engines: Engines) -> None:
    number, _ = _two_orders(admin_engine)
    with Session(engines.write) as s, s.begin():
        result = add_order_note(s, number, "Customer called about delivery.", "k1", "agent-1", NOW)
    assert result.created is True
    with Session(admin_engine) as s:
        note = s.get(OrderNote, result.note_id)
        assert note is not None
        assert (note.body, note.actor, note.idempotency_key, note.created_at) == (
            "Customer called about delivery.",
            "agent-1",
            "k1",
            NOW,
        )


@pytest.mark.usefixtures("clean_db")
def test_same_key_returns_same_note_without_duplicate(
    admin_engine: Engine, engines: Engines
) -> None:
    number, _ = _two_orders(admin_engine)
    with Session(engines.write) as s, s.begin():
        first = add_order_note(s, number, "Same body", "k1", "agent-1", NOW)
    with Session(engines.write) as s, s.begin():
        second = add_order_note(s, number, "Same body", "k1", "agent-1", NOW)
    assert second.created is False
    assert second.note_id == first.note_id
    assert _note_count(admin_engine) == 1


@pytest.mark.usefixtures("clean_db")
def test_same_key_different_body_conflicts(admin_engine: Engine, engines: Engines) -> None:
    number, other = _two_orders(admin_engine)
    with Session(engines.write) as s, s.begin():
        add_order_note(s, number, "Original", "k1", "agent-1", NOW)
    with pytest.raises(ConflictError), Session(engines.write) as s, s.begin():
        add_order_note(s, number, "Changed", "k1", "agent-1", NOW)
    with pytest.raises(ConflictError), Session(engines.write) as s, s.begin():
        add_order_note(s, other, "Original", "k1", "agent-1", NOW)
    assert _note_count(admin_engine) == 1


@pytest.mark.usefixtures("clean_db")
def test_same_key_from_another_actor_is_a_separate_note(
    admin_engine: Engine, engines: Engines
) -> None:
    number, _ = _two_orders(admin_engine)
    with Session(engines.write) as s, s.begin():
        a = add_order_note(s, number, "Hello", "k1", "agent-1", NOW)
        b = add_order_note(s, number, "Hello", "k1", "agent-2", NOW)
    assert a.note_id != b.note_id
    assert _note_count(admin_engine) == 2


@pytest.mark.usefixtures("clean_db")
def test_note_on_unknown_order_not_found(engines: Engines) -> None:
    with pytest.raises(NotFound, match="SHK-9999"), Session(engines.write) as s, s.begin():
        add_order_note(s, "SHK-9999", "Hi", "k1", "agent-1", NOW)
