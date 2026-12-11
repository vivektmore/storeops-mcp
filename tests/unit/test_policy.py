from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from storeops.errors import PolicyViolation
from storeops.models import Category, OrderStatus, ReturnReason
from storeops.policy import (
    OrderFacts,
    OrderLine,
    RequestedLine,
    evaluate_cancel,
    evaluate_return,
    line_return_status,
    restocks,
)

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
WINDOW = 30


def make_line(
    sku: str = "KT-001",
    category: Category = Category.COOKWARE,
    quantity: int = 3,
    returned_qty: int = 0,
    unit_price_cents: int = 2499,
    item_id: int = 1,
) -> OrderLine:
    return OrderLine(
        item_id, sku, f"Item {sku}", category, quantity, returned_qty, unit_price_cents
    )


def make_order(
    lines: tuple[OrderLine, ...] | None = None,
    status: OrderStatus = OrderStatus.DELIVERED,
    delivered_days_ago: int | None = 5,
) -> OrderFacts:
    lines = lines if lines is not None else (make_line(),)
    delivered_at = None if delivered_days_ago is None else NOW - timedelta(days=delivered_days_ago)
    total = sum(line.quantity * line.unit_price_cents for line in lines)
    return OrderFacts("SHK-1042", status, delivered_at, total, lines)


def ret(order: OrderFacts, lines: list[RequestedLine], reason: ReturnReason = ReturnReason.DAMAGED):
    return evaluate_return(order, lines, reason, NOW, WINDOW)


def test_return_allowed_on_day_30() -> None:
    decision = ret(make_order(delivered_days_ago=30), [RequestedLine("KT-001", 1)])
    assert decision.refund_cents == 2499


def test_return_rejected_on_day_31() -> None:
    with pytest.raises(PolicyViolation, match="30 days"):
        ret(make_order(delivered_days_ago=31), [RequestedLine("KT-001", 1)])


def test_return_rejected_when_not_delivered() -> None:
    order = make_order(status=OrderStatus.SHIPPED, delivered_days_ago=None)
    with pytest.raises(PolicyViolation, match="delivered"):
        ret(order, [RequestedLine("KT-001", 1)])


def test_return_rejected_when_delivered_at_missing() -> None:
    order = make_order(delivered_days_ago=None)
    with pytest.raises(PolicyViolation, match="delivery date"):
        ret(order, [RequestedLine("KT-001", 1)])


def test_cutlery_rejected_for_changed_mind() -> None:
    order = make_order((make_line("CU-001", Category.CUTLERY),))
    with pytest.raises(PolicyViolation, match="CU-001"):
        ret(order, [RequestedLine("CU-001", 1)], ReturnReason.CHANGED_MIND)


def test_cutlery_accepted_when_damaged() -> None:
    order = make_order((make_line("CU-001", Category.CUTLERY),))
    assert ret(order, [RequestedLine("CU-001", 1)], ReturnReason.DAMAGED).refund_cents == 2499


def test_partial_return_respects_already_returned_qty() -> None:
    order = make_order((make_line(quantity=3, returned_qty=2),))
    assert ret(order, [RequestedLine("KT-001", 1)]).refund_cents == 2499
    with pytest.raises(PolicyViolation, match="1 remaining"):
        ret(order, [RequestedLine("KT-001", 2)])


def test_refund_is_unit_price_times_quantity() -> None:
    decision = ret(make_order(), [RequestedLine("KT-001", 2)])
    assert decision.refund_cents == 4998
    assert decision.lines[0][1] == 2


@pytest.mark.parametrize(
    ("reason", "expected"),
    [
        (ReturnReason.CHANGED_MIND, True),
        (ReturnReason.WRONG_ITEM, True),
        (ReturnReason.DAMAGED, False),
        (ReturnReason.NOT_AS_DESCRIBED, False),
    ],
)
def test_restock_by_reason(reason: ReturnReason, expected: bool) -> None:
    assert restocks(reason) is expected
    assert ret(make_order(), [RequestedLine("KT-001", 1)], reason).restock is expected


def test_duplicate_sku_lines_rejected() -> None:
    with pytest.raises(PolicyViolation, match="KT-001"):
        ret(make_order(), [RequestedLine("KT-001", 1), RequestedLine("KT-001", 1)])


def test_sku_not_on_order_rejected() -> None:
    with pytest.raises(PolicyViolation, match="SKU ZZ-999 is not on order SHK-1042"):
        ret(make_order(), [RequestedLine("ZZ-999", 1)])


def test_quantity_above_remaining_rejected() -> None:
    with pytest.raises(PolicyViolation, match="3 remaining"):
        ret(make_order(), [RequestedLine("KT-001", 4)])


def test_quantity_below_one_rejected() -> None:
    with pytest.raises(PolicyViolation, match="at least 1"):
        ret(make_order(), [RequestedLine("KT-001", 0)])


def test_empty_request_rejected() -> None:
    with pytest.raises(PolicyViolation, match="at least one"):
        ret(make_order(), [])


def test_cancel_only_when_placed() -> None:
    with pytest.raises(PolicyViolation, match="placed"):
        evaluate_cancel(make_order(status=OrderStatus.SHIPPED, delivered_days_ago=None))
    order = make_order(
        (make_line(quantity=2), make_line("PL-002", quantity=1, unit_price_cents=500, item_id=2)),
        status=OrderStatus.PLACED,
        delivered_days_ago=None,
    )
    decision = evaluate_cancel(order)
    assert decision.refund_cents == order.total_cents
    assert [(line.sku, qty) for line, qty in decision.lines] == [("KT-001", 2), ("PL-002", 1)]


def test_line_return_status_reports_reason() -> None:
    cutlery = make_line("CU-001", Category.CUTLERY)
    order = make_order((cutlery,), delivered_days_ago=31)
    status = line_return_status(order, cutlery, NOW, WINDOW)
    assert status.returnable_qty == 0
    assert status.blocked_reason is not None
    assert "30 days" in status.blocked_reason
    assert status.changed_mind_allowed is False


def test_line_return_status_for_undelivered_order() -> None:
    line = make_line()
    order = make_order((line,), status=OrderStatus.SHIPPED, delivered_days_ago=None)
    status = line_return_status(order, line, NOW, WINDOW)
    assert status.returnable_qty == 0
    assert status.blocked_reason is not None
    assert "delivered" in status.blocked_reason


def test_line_return_status_open_and_fully_returned() -> None:
    line = make_line(quantity=3, returned_qty=1)
    open_status = line_return_status(make_order((line,)), line, NOW, WINDOW)
    assert (open_status.returnable_qty, open_status.blocked_reason) == (2, None)
    assert open_status.changed_mind_allowed is True

    done = replace(line, returned_qty=3)
    done_status = line_return_status(make_order((done,)), done, NOW, WINDOW)
    assert done_status.returnable_qty == 0
    assert done_status.blocked_reason is not None
