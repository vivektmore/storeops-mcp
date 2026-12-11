"""Deterministic synthetic data for Swanvik Home & Kitchen, a fictional store.

Everything is generated: Faker names, example.com emails, 555-01NN phone numbers.
"""

import random
import re
import string
from datetime import datetime, timedelta

from faker import Faker
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from storeops.db import Customer, Order, OrderItem, Product
from storeops.models import Category, OrderStatus

CUSTOMER_COUNT = 50
RANDOM_ORDER_COUNT = 200
FIRST_RANDOM_ORDER = 1100
CARRIERS = ("Parcel Express", "City Courier")

# (sku, name, category, price in cents)
PRODUCTS: tuple[tuple[str, str, Category, int], ...] = (
    ("CW-001", "Non-Stick Frying Pan 28cm", Category.COOKWARE, 3499),
    ("CW-002", "Cast Iron Skillet 26cm", Category.COOKWARE, 4299),
    ("CW-003", "Stainless Saucepan 2L", Category.COOKWARE, 3899),
    ("CW-004", "Enamel Dutch Oven 5L", Category.COOKWARE, 8999),
    ("CW-005", "Baking Tray Set of 3", Category.COOKWARE, 2499),
    ("AP-001", "Electric Kettle 1.7L", Category.APPLIANCES, 3999),
    ("AP-002", "4-Slice Toaster", Category.APPLIANCES, 4599),
    ("AP-003", "Hand Blender 600W", Category.APPLIANCES, 3499),
    ("AP-004", "Digital Air Fryer 4L", Category.APPLIANCES, 8999),
    ("AP-005", "Slow Cooker 6L", Category.APPLIANCES, 5499),
    ("KT-001", "Chef's Knife 20cm", Category.CUTLERY, 5999),
    ("KT-002", "Paring Knife 9cm", Category.CUTLERY, 1999),
    ("KT-003", "Bread Knife 23cm", Category.CUTLERY, 3499),
    ("KT-004", "Kitchen Shears", Category.CUTLERY, 1799),
    ("KT-005", "Steak Knife Set of 6", Category.CUTLERY, 4999),
    ("TW-001", "Stoneware Dinner Plates Set of 4", Category.TABLEWARE, 3999),
    ("TW-002", "Ceramic Mugs Set of 4", Category.TABLEWARE, 2499),
    ("TW-003", "Glass Tumblers Set of 6", Category.TABLEWARE, 2199),
    ("TW-004", "Pasta Bowls Set of 4", Category.TABLEWARE, 3199),
    ("TW-005", "Serving Platter Oval", Category.TABLEWARE, 2899),
    ("ST-001", "Glass Food Containers Set of 5", Category.STORAGE, 2999),
    ("ST-002", "Airtight Pantry Jars Set of 3", Category.STORAGE, 2499),
    ("ST-003", "Bamboo Bread Bin", Category.STORAGE, 3799),
    ("ST-004", "Stackable Spice Rack", Category.STORAGE, 1999),
    ("ST-005", "Under-Sink Organiser", Category.STORAGE, 2299),
    ("TX-001", "Cotton Tea Towels Set of 3", Category.TEXTILES, 1499),
    ("TX-002", "Linen Apron", Category.TEXTILES, 2299),
    ("TX-003", "Quilted Oven Mitts Pair", Category.TEXTILES, 1299),
    ("TX-004", "Cotton Table Runner", Category.TEXTILES, 1899),
    ("TX-005", "Woven Placemats Set of 4", Category.TEXTILES, 2099),
)

_ORDER_STATUS_WEIGHTS = {
    OrderStatus.PLACED: 15,
    OrderStatus.SHIPPED: 15,
    OrderStatus.DELIVERED: 60,
    OrderStatus.CANCELLED: 10,
}


def is_seeded(session: Session) -> bool:
    """True once any customer exists, so bootstrap never seeds twice."""
    return session.scalar(select(func.count()).select_from(Customer)) not in (0, None)


def _ascii_name(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.lower())


def _make_customers(
    session: Session, fake: Faker, rng: random.Random, now: datetime
) -> list[Customer]:
    customers = []
    for n in range(1, CUSTOMER_COUNT + 1):
        first, last = fake.first_name(), fake.last_name()
        customers.append(
            Customer(
                email=f"{_ascii_name(first)}.{_ascii_name(last)}{n}@example.com",
                full_name=f"{first} {last}",
                phone=f"555-01{rng.randrange(100):02d}",
                created_at=now - timedelta(days=rng.randint(100, 700)),
            )
        )
    session.add_all(customers)
    session.flush()
    return customers


def _add_order(
    session: Session,
    rng: random.Random,
    *,
    number: str,
    customer: Customer,
    status: OrderStatus,
    now: datetime,
    lines: list[tuple[Product, int]],
    delivered_days_ago: int | None = None,
) -> None:
    delivered_at = shipped_at = None
    if status is OrderStatus.DELIVERED:
        assert delivered_days_ago is not None  # noqa: S101
        delivered_at = now - timedelta(days=delivered_days_ago)
        shipped_at = delivered_at - timedelta(days=2)
        placed_at = shipped_at - timedelta(days=1)
    elif status is OrderStatus.SHIPPED:
        shipped_at = now - timedelta(days=rng.randint(1, 4))
        placed_at = shipped_at - timedelta(days=1)
    elif status is OrderStatus.PLACED:
        placed_at = now - timedelta(hours=rng.randint(1, 72))
    else:
        placed_at = now - timedelta(days=rng.randint(1, 60))
    tracking = "".join(rng.choices(string.ascii_uppercase + string.digits, k=12))
    order = Order(
        number=number,
        customer_id=customer.id,
        status=status,
        placed_at=placed_at,
        shipped_at=shipped_at,
        delivered_at=delivered_at,
        carrier=rng.choice(CARRIERS) if shipped_at else None,
        tracking_number=tracking if shipped_at else None,
        total_cents=sum(p.price_cents * qty for p, qty in lines),
    )
    session.add(order)
    session.flush()
    session.add_all(
        OrderItem(order_id=order.id, product_id=p.id, quantity=qty, unit_price_cents=p.price_cents)
        for p, qty in lines
    )


def seed(session: Session, now: datetime, rng_seed: int = 42) -> None:
    """Insert customers, products and orders. Same seed gives the same data; never commits."""
    fake = Faker("en_US")
    fake.seed_instance(rng_seed)
    rng = random.Random(rng_seed)  # noqa: S311 - synthetic data, not security

    products = {
        sku: Product(
            sku=sku, name=name, category=cat, price_cents=price, stock_qty=rng.randint(0, 60)
        )
        for sku, name, cat, price in PRODUCTS
    }
    session.add_all(products.values())
    session.flush()
    customers = _make_customers(session, fake, rng, now)

    # Fixed orders that docs and demos refer to; they belong to the first four customers.
    kettle, knife = products["AP-001"], products["KT-001"]
    references = [
        ("SHK-1042", OrderStatus.DELIVERED, [(kettle, 1)], 5),
        ("SHK-1043", OrderStatus.DELIVERED, [(products["TW-002"], 2)], 45),
        ("SHK-1044", OrderStatus.PLACED, [(products["ST-001"], 1)], None),
        ("SHK-1045", OrderStatus.DELIVERED, [(knife, 1)], 3),
    ]
    for customer, (number, status, lines, days) in zip(
        customers[: len(references)], references, strict=True
    ):
        _add_order(
            session,
            rng,
            number=number,
            customer=customer,
            status=status,
            now=now,
            lines=lines,
            delivered_days_ago=days,
        )

    statuses = list(_ORDER_STATUS_WEIGHTS)
    weights = list(_ORDER_STATUS_WEIGHTS.values())
    catalogue = list(products.values())
    for i in range(RANDOM_ORDER_COUNT):
        lines = [
            (product, rng.randint(1, 3)) for product in rng.sample(catalogue, k=rng.randint(1, 4))
        ]
        _add_order(
            session,
            rng,
            number=f"SHK-{FIRST_RANDOM_ORDER + i}",
            customer=rng.choice(customers),
            status=rng.choices(statuses, weights)[0],
            now=now,
            lines=lines,
            delivered_days_ago=rng.randint(1, 90),
        )
    session.flush()
