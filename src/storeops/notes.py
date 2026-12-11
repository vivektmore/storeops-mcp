"""Order notes: an idempotent write, safe for agents to retry."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from storeops.db import Order, OrderNote
from storeops.errors import ConflictError, NotFound
from storeops.models import NoteResult


def add_order_note(
    session: Session,
    order_number: str,
    body: str,
    idempotency_key: str,
    actor: str,
    now: datetime,
) -> NoteResult:
    """Add a note once per (actor, key); a retry returns the original note."""
    order = session.scalars(select(Order).where(Order.number == order_number)).one_or_none()
    if order is None:
        raise NotFound(f"Order {order_number} not found.")
    inserted = session.scalar(
        insert(OrderNote)
        .values(
            order_id=order.id,
            body=body,
            actor=actor,
            idempotency_key=idempotency_key,
            created_at=now,
        )
        .on_conflict_do_nothing(index_elements=["actor", "idempotency_key"])
        .returning(OrderNote.id)
    )
    if inserted is not None:
        return NoteResult(note_id=inserted, created=True)
    existing = session.scalars(
        select(OrderNote).where(
            OrderNote.actor == actor, OrderNote.idempotency_key == idempotency_key
        )
    ).one()
    # Same key must mean the same request, otherwise a retry could hide a different note.
    if existing.order_id != order.id or existing.body != body:
        raise ConflictError("This idempotency key was already used for a different note.")
    return NoteResult(note_id=existing.id, created=False)
