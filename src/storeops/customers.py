"""Customer lookups."""

import re

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from storeops.audit import mask_email
from storeops.db import Customer, Order, escape_like
from storeops.errors import NotFound
from storeops.models import CustomerDetail, CustomerMatch, CustomerSearchResult, OrderSummary

ORDER_NUMBER = re.compile(r"^SHK-\d{4,}$")
RECENT_ORDERS = 5


def find_customers(session: Session, query: str, limit: int, offset: int) -> CustomerSearchResult:
    """Match an exact order number to its owner, otherwise search name and email."""
    query = query.strip()
    counts = (
        select(Order.customer_id, func.count().label("n")).group_by(Order.customer_id).subquery()
    )
    stmt = (
        select(Customer, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.customer_id == Customer.id)
        .order_by(Customer.id)
    )
    if ORDER_NUMBER.fullmatch(query):
        # An order-number-shaped query is never a name search; unknown numbers return nothing.
        owner = select(Order.customer_id).where(Order.number == query)
        stmt = stmt.where(Customer.id.in_(owner))
    else:
        pattern = f"%{escape_like(query)}%"
        stmt = stmt.where(
            or_(
                Customer.email.ilike(pattern, escape="\\"),
                Customer.full_name.ilike(pattern, escape="\\"),
            )
        )
    rows = session.execute(stmt.limit(limit + 1).offset(offset)).all()
    items = [
        CustomerMatch(
            id=c.id, full_name=c.full_name, email_masked=mask_email(c.email), order_count=n
        )
        for c, n in rows[:limit]
    ]
    return CustomerSearchResult(
        items=items, next_offset=offset + limit if len(rows) > limit else None
    )


def get_customer(session: Session, customer_id: int) -> CustomerDetail:
    customer = session.get(Customer, customer_id)
    if customer is None:
        raise NotFound(f"Customer {customer_id} not found.")
    recent = session.scalars(
        select(Order)
        .where(Order.customer_id == customer_id)
        .order_by(Order.placed_at.desc(), Order.id.desc())
        .limit(RECENT_ORDERS)
    ).all()
    return CustomerDetail(
        id=customer.id,
        full_name=customer.full_name,
        email=customer.email,
        phone=customer.phone or "",
        created_at=customer.created_at,
        recent_orders=[
            OrderSummary(
                number=o.number, placed_at=o.placed_at, status=o.status, total_cents=o.total_cents
            )
            for o in recent
        ],
    )
