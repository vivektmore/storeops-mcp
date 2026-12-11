"""Row builders for tests. They flush but never commit; the caller owns the transaction."""

import itertools
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from storeops.db import Customer, Order, OrderItem, Product
from storeops.models import Category, OrderStatus

_seq = itertools.count(1)
_order_numbers = itertools.count(1001)


def make_customer(s: Session, **kw: Any) -> Customer:
    n = next(_seq)
    fields: dict[str, Any] = {
        "email": f"customer{n}@example.com",
        "full_name": f"Test Customer {n}",
        "phone": f"555-01{n % 100:02d}",
        "created_at": datetime(2026, 1, 1, tzinfo=UTC),
    }
    customer = Customer(**{**fields, **kw})
    s.add(customer)
    s.flush()
    return customer


def make_product(s: Session, **kw: Any) -> Product:
    n = next(_seq)
    fields: dict[str, Any] = {
        "sku": f"SKU-{n:05d}",
        "name": f"Test Product {n}",
        "category": Category.COOKWARE,
        "price_cents": 2500,
        "stock_qty": 10,
    }
    product = Product(**{**fields, **kw})
    s.add(product)
    s.flush()
    return product


def make_order(
    s: Session,
    customer: Customer,
    lines: list[tuple[Product, int]],
    status: OrderStatus = OrderStatus.DELIVERED,
    delivered_days_ago: int | None = None,
    *,
    now: datetime,
) -> Order:
    """Build an order; dates are relative to `now` so tests never go stale."""
    if status is OrderStatus.DELIVERED and delivered_days_ago is None:
        delivered_days_ago = 0
    delivered_at = (
        now - timedelta(days=delivered_days_ago) if delivered_days_ago is not None else None
    )
    shipped_at = delivered_at - timedelta(days=2) if delivered_at else None
    if status is OrderStatus.SHIPPED:
        shipped_at = now - timedelta(days=1)
    order = Order(
        number=f"SHK-{next(_order_numbers)}",
        customer_id=customer.id,
        status=status,
        placed_at=(shipped_at or now) - timedelta(days=1),
        shipped_at=shipped_at,
        delivered_at=delivered_at,
        carrier="Fictional Freight" if shipped_at else None,
        tracking_number=f"TRK{next(_seq):08d}" if shipped_at else None,
        total_cents=sum(p.price_cents * qty for p, qty in lines),
    )
    s.add(order)
    s.flush()
    for product, qty in lines:
        s.add(
            OrderItem(
                order_id=order.id,
                product_id=product.id,
                quantity=qty,
                unit_price_cents=product.price_cents,
            )
        )
    s.flush()
    return order
