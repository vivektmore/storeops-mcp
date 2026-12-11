import re
from datetime import UTC, datetime

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session

from storeops.auth import verify_api_key
from storeops.bootstrap import run_bootstrap, wait_for_db
from storeops.config import Settings
from storeops.db import ApiKey, Customer, Order, Product, make_admin_engine
from storeops.models import Category, OrderStatus
from storeops.orders import get_order
from storeops.seed import is_seeded, seed

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _seed_fresh(admin_engine: Engine) -> list[str]:
    with Session(admin_engine) as s, s.begin():
        seed(s, NOW)
    with Session(admin_engine) as s:
        return list(s.scalars(select(Customer.email).order_by(Customer.id)))


@pytest.mark.usefixtures("clean_db")
def test_seed_is_deterministic(admin_engine: Engine) -> None:
    first = _seed_fresh(admin_engine)
    with admin_engine.begin() as conn:
        conn.execute(
            text("TRUNCATE customers, products, orders, order_items RESTART IDENTITY CASCADE")
        )
    second = _seed_fresh(admin_engine)
    assert first == second
    assert len(first) == 50


@pytest.mark.usefixtures("clean_db")
def test_seed_data_is_fictional(admin_engine: Engine) -> None:
    _seed_fresh(admin_engine)
    with Session(admin_engine) as s:
        rows = s.execute(select(Customer.email, Customer.phone)).all()
        categories = set(s.scalars(select(Product.category)))
        statuses = set(s.scalars(select(Order.status)))
        order_count = s.scalar(select(func.count()).select_from(Order))
    assert all(email.endswith("@example.com") for email, _ in rows)
    assert all(re.fullmatch(r"555-01\d\d", phone) for _, phone in rows)
    assert categories == set(Category)
    assert statuses == set(OrderStatus)
    assert order_count is not None
    assert order_count >= 200


@pytest.mark.usefixtures("clean_db")
def test_reference_orders_exist_with_expected_state(admin_engine: Engine) -> None:
    _seed_fresh(admin_engine)
    with Session(admin_engine) as s:
        kettle = get_order(s, "SHK-1042", NOW, 30)
        old = get_order(s, "SHK-1043", NOW, 30)
        placed = get_order(s, "SHK-1044", NOW, 30)
        knife = get_order(s, "SHK-1045", NOW, 30)
    assert kettle.status is OrderStatus.DELIVERED
    assert [(line.name, line.quantity) for line in kettle.lines] == [("Electric Kettle 1.7L", 1)]
    assert kettle.lines[0].returnable_qty == 1
    assert old.lines[0].returnable_qty == 0
    assert placed.status is OrderStatus.PLACED
    assert [line.name for line in knife.lines] == ["Chef's Knife 20cm"]
    assert knife.lines[0].returnable_qty == 1


@pytest.mark.usefixtures("clean_db")
def test_bootstrap_is_idempotent(settings: Settings) -> None:
    configured = settings.model_copy(
        update={"bootstrap_api_key": SecretStr("sok_bootstrap-test-key")}
    )
    engine = make_admin_engine(configured)

    def counts() -> tuple[int, int, int]:
        with Session(engine) as s:
            return (
                s.scalar(select(func.count()).select_from(Customer)) or 0,
                s.scalar(select(func.count()).select_from(Order)) or 0,
                s.scalar(select(func.count()).select_from(ApiKey)) or 0,
            )

    run_bootstrap(configured, NOW)
    first = counts()
    run_bootstrap(configured, NOW)
    assert counts() == first
    assert first[2] == 1
    with Session(engine) as s:
        assert is_seeded(s)
        principal = verify_api_key(s, "sok_bootstrap-test-key")
    assert principal is not None
    assert principal.actor == "support-agent"
    engine.dispose()


def test_wait_for_db_times_out_with_clear_message() -> None:
    url = "postgresql+psycopg://u:secret-pw@127.0.0.1:1/db"
    with pytest.raises(SystemExit) as exc:
        wait_for_db(url, timeout_s=2)
    assert "not reachable" in str(exc.value)
    assert "secret-pw" not in str(exc.value)
