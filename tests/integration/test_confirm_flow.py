import threading
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from storeops.auth import Principal
from storeops.config import Settings
from storeops.confirm import confirm_action, stage_cancel, stage_return
from storeops.db import (
    Cancellation,
    Engines,
    Order,
    OrderItem,
    PendingAction,
    Product,
    Return,
)
from storeops.errors import ConfirmationInvalid, PolicyViolation
from storeops.models import (
    ActionKind,
    ActionResult,
    CancelRequest,
    OrderStatus,
    ReturnItemIn,
    ReturnReason,
    ReturnRequest,
    Scope,
)
from tests.factories import make_customer, make_order, make_product

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
AGENT = Principal("agent-1", frozenset({Scope.READ, Scope.WRITE}), "http")
OTHER = Principal("agent-2", frozenset({Scope.READ, Scope.WRITE}), "http")


def _delivered(admin_engine: Engine, qty: int = 2, stock: int = 10) -> tuple[str, str]:
    with Session(admin_engine) as s, s.begin():
        product = make_product(s, stock_qty=stock)
        order = make_order(s, make_customer(s), [(product, qty)], delivered_days_ago=3, now=NOW)
        return order.number, product.sku


def _return_req(number: str, sku: str, qty: int, reason: ReturnReason) -> ReturnRequest:
    return ReturnRequest(
        order_number=number, items=[ReturnItemIn(sku=sku, quantity=qty)], reason=reason
    )


def _stage(engines: Engines, settings: Settings, req: ReturnRequest, p: Principal = AGENT) -> str:
    with Session(engines.write) as s, s.begin():
        return stage_return(s, req, p, NOW, settings).confirmation_token


def _confirm(
    engines: Engines, settings: Settings, token: str, p: Principal = AGENT, now: datetime = NOW
) -> ActionResult:
    with Session(engines.write) as s, s.begin():
        return confirm_action(s, token, p, now, settings)


def _stock(admin_engine: Engine, sku: str) -> int:
    with Session(admin_engine) as s:
        return s.scalars(select(Product.stock_qty).where(Product.sku == sku)).one()


def _returned_qty(admin_engine: Engine, number: str) -> int:
    with Session(admin_engine) as s:
        return s.scalars(
            select(OrderItem.returned_qty).join(Order).where(Order.number == number)
        ).one()


def _return_count(admin_engine: Engine) -> int:
    with Session(admin_engine) as s:
        return s.scalar(select(func.count()).select_from(Return)) or 0


@pytest.mark.usefixtures("clean_db")
def test_return_preview_changes_nothing(
    admin_engine: Engine, engines: Engines, settings: Settings
) -> None:
    number, sku = _delivered(admin_engine)
    req = _return_req(number, sku, 1, ReturnReason.CHANGED_MIND)
    with Session(engines.write) as s, s.begin():
        preview = stage_return(s, req, AGENT, NOW, settings)
    assert preview.action is ActionKind.RETURN
    assert preview.refund_cents == 2500
    assert preview.restock is True
    assert preview.expires_at == NOW + timedelta(seconds=300)
    assert preview.confirmation_token
    assert preview.items[0].sku == sku
    assert _stock(admin_engine, sku) == 10
    assert _returned_qty(admin_engine, number) == 0
    assert _return_count(admin_engine) == 0


@pytest.mark.usefixtures("clean_db")
def test_confirm_executes_return_and_restocks_for_changed_mind(
    admin_engine: Engine, engines: Engines, settings: Settings
) -> None:
    number, sku = _delivered(admin_engine)
    token = _stage(engines, settings, _return_req(number, sku, 1, ReturnReason.CHANGED_MIND))
    result = _confirm(engines, settings, token)
    assert (result.refund_cents, result.restocked, result.replayed) == (2500, True, False)
    assert _stock(admin_engine, sku) == 11
    assert _returned_qty(admin_engine, number) == 1
    assert _return_count(admin_engine) == 1


@pytest.mark.usefixtures("clean_db")
def test_damaged_return_is_not_restocked(
    admin_engine: Engine, engines: Engines, settings: Settings
) -> None:
    number, sku = _delivered(admin_engine)
    token = _stage(engines, settings, _return_req(number, sku, 1, ReturnReason.DAMAGED))
    result = _confirm(engines, settings, token)
    assert result.restocked is False
    assert _stock(admin_engine, sku) == 10
    assert _returned_qty(admin_engine, number) == 1


@pytest.mark.usefixtures("clean_db")
def test_confirm_twice_replays_same_result(
    admin_engine: Engine, engines: Engines, settings: Settings
) -> None:
    number, sku = _delivered(admin_engine)
    token = _stage(engines, settings, _return_req(number, sku, 1, ReturnReason.DAMAGED))
    first = _confirm(engines, settings, token)
    second = _confirm(engines, settings, token, now=NOW + timedelta(seconds=1000))
    assert second.replayed is True
    assert second.model_copy(update={"replayed": False}) == first
    assert _return_count(admin_engine) == 1


@pytest.mark.usefixtures("clean_db")
def test_confirm_by_other_actor_rejected(
    admin_engine: Engine, engines: Engines, settings: Settings
) -> None:
    number, sku = _delivered(admin_engine)
    token = _stage(engines, settings, _return_req(number, sku, 1, ReturnReason.DAMAGED))
    with pytest.raises(ConfirmationInvalid, match="unknown confirmation token"):
        _confirm(engines, settings, token, OTHER)
    assert _return_count(admin_engine) == 0


@pytest.mark.usefixtures("clean_db")
def test_expired_token_rejected(admin_engine: Engine, engines: Engines, settings: Settings) -> None:
    number, sku = _delivered(admin_engine)
    token = _stage(engines, settings, _return_req(number, sku, 1, ReturnReason.DAMAGED))
    with pytest.raises(ConfirmationInvalid, match="expired"):
        _confirm(engines, settings, token, now=NOW + timedelta(seconds=301))
    assert _return_count(admin_engine) == 0


@pytest.mark.usefixtures("clean_db")
def test_unknown_token_rejected(engines: Engines, settings: Settings) -> None:
    with pytest.raises(ConfirmationInvalid, match="unknown confirmation token"):
        _confirm(engines, settings, "nope")


@pytest.mark.usefixtures("clean_db")
def test_confirm_rechecks_policy_after_state_change(
    admin_engine: Engine, engines: Engines, settings: Settings
) -> None:
    number, sku = _delivered(admin_engine, qty=1)
    req = _return_req(number, sku, 1, ReturnReason.DAMAGED)
    first = _stage(engines, settings, req)
    second = _stage(engines, settings, req)
    _confirm(engines, settings, first)
    with pytest.raises(PolicyViolation):
        _confirm(engines, settings, second)
    with Session(admin_engine) as s:
        assert s.get(PendingAction, second).consumed_at is None  # type: ignore[union-attr]
    assert _return_count(admin_engine) == 1


@pytest.mark.usefixtures("clean_db")
def test_cancel_placed_order_restocks_all_items(
    admin_engine: Engine, engines: Engines, settings: Settings
) -> None:
    with Session(admin_engine) as s, s.begin():
        product = make_product(s, stock_qty=5)
        order = make_order(s, make_customer(s), [(product, 3)], OrderStatus.PLACED, now=NOW)
        number, sku = order.number, product.sku
    with Session(engines.write) as s, s.begin():
        preview = stage_cancel(
            s, CancelRequest(order_number=number, reason="Duplicate"), AGENT, NOW, settings
        )
    assert preview.restock is True
    assert preview.refund_cents == 7500
    result = _confirm(engines, settings, preview.confirmation_token)
    assert result.action is ActionKind.CANCEL
    assert result.restocked is True
    assert _stock(admin_engine, sku) == 8
    with Session(admin_engine) as s:
        assert s.scalars(select(Order.status).where(Order.number == number)).one() is (
            OrderStatus.CANCELLED
        )
        assert s.scalar(select(func.count()).select_from(Cancellation)) == 1


@pytest.mark.usefixtures("clean_db")
def test_cancel_shipped_order_rejected_at_preview(
    admin_engine: Engine, engines: Engines, settings: Settings
) -> None:
    with Session(admin_engine) as s, s.begin():
        order = make_order(
            s, make_customer(s), [(make_product(s), 1)], OrderStatus.SHIPPED, now=NOW
        )
        number = order.number
    with pytest.raises(PolicyViolation), Session(engines.write) as s, s.begin():
        stage_cancel(s, CancelRequest(order_number=number, reason="Late"), AGENT, NOW, settings)
    with Session(admin_engine) as s:
        assert s.scalar(select(func.count()).select_from(PendingAction)) == 0


@pytest.mark.usefixtures("clean_db")
def test_concurrent_confirm_executes_once(
    admin_engine: Engine, engines: Engines, settings: Settings
) -> None:
    number, sku = _delivered(admin_engine)
    token = _stage(engines, settings, _return_req(number, sku, 1, ReturnReason.DAMAGED))
    barrier = threading.Barrier(2)
    results: list[ActionResult] = []
    errors: list[BaseException] = []

    def worker() -> None:
        try:
            with Session(engines.write) as s, s.begin():
                barrier.wait(timeout=10)
                results.append(confirm_action(s, token, AGENT, NOW, settings))
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not errors
    assert sorted(r.replayed for r in results) == [False, True]
    assert _return_count(admin_engine) == 1
    assert _returned_qty(admin_engine, number) == 1


@pytest.mark.usefixtures("clean_db")
def test_consumed_token_without_result_is_never_executed(
    admin_engine: Engine, engines: Engines, settings: Settings
) -> None:
    number, sku = _delivered(admin_engine)
    token = _stage(engines, settings, _return_req(number, sku, 1, ReturnReason.DAMAGED))
    with Session(admin_engine) as s, s.begin():
        pending = s.get(PendingAction, token)
        assert pending is not None
        pending.consumed_at = NOW
    with pytest.raises(ConfirmationInvalid, match="already used"):
        _confirm(engines, settings, token)
    assert _return_count(admin_engine) == 0


@pytest.mark.usefixtures("clean_db")
def test_confirm_rejected_when_window_closes_after_preview(
    admin_engine: Engine, engines: Engines, settings: Settings
) -> None:
    with Session(admin_engine) as s, s.begin():
        product = make_product(s)
        order = make_order(s, make_customer(s), [(product, 1)], delivered_days_ago=29, now=NOW)
        number, sku = order.number, product.sku
    # A long token lifetime isolates the policy re-check from token expiry.
    long_lived = settings.model_copy(update={"confirm_token_ttl_seconds": 3 * 86400})
    token = _stage(engines, long_lived, _return_req(number, sku, 1, ReturnReason.DAMAGED))
    with pytest.raises(PolicyViolation, match="30 days"):
        _confirm(engines, long_lived, token, now=NOW + timedelta(days=2))
    with Session(admin_engine) as s:
        assert s.get(PendingAction, token).consumed_at is None  # type: ignore[union-attr]
    assert _return_count(admin_engine) == 0
