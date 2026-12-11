"""Return and cancel rules as pure functions over plain data (no I/O)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from storeops.errors import PolicyViolation
from storeops.models import Category, OrderStatus, ReturnReason

# Reasons where the item is resellable; damaged or misdescribed goods are not.
_RESTOCK_REASONS = frozenset({ReturnReason.CHANGED_MIND, ReturnReason.WRONG_ITEM})


@dataclass(frozen=True)
class OrderLine:
    order_item_id: int
    sku: str
    name: str
    category: Category
    quantity: int
    returned_qty: int
    unit_price_cents: int


@dataclass(frozen=True)
class OrderFacts:
    number: str
    status: OrderStatus
    delivered_at: datetime | None
    total_cents: int
    lines: tuple[OrderLine, ...]


@dataclass(frozen=True)
class RequestedLine:
    sku: str
    quantity: int


@dataclass(frozen=True)
class LineReturnStatus:
    returnable_qty: int
    blocked_reason: str | None
    changed_mind_allowed: bool


@dataclass(frozen=True)
class ReturnDecision:
    refund_cents: int
    restock: bool
    lines: tuple[tuple[OrderLine, int], ...]


@dataclass(frozen=True)
class CancelDecision:
    refund_cents: int
    lines: tuple[tuple[OrderLine, int], ...]


def restocks(reason: ReturnReason) -> bool:
    return reason in _RESTOCK_REASONS


def _order_block(order: OrderFacts, now: datetime, window_days: int) -> str | None:
    """Why the whole order cannot be returned, or None when it can."""
    if order.status is not OrderStatus.DELIVERED:
        return (
            f"Order {order.number} is {order.status.value}; only delivered orders can be returned."
        )
    if order.delivered_at is None:
        return f"Order {order.number} has no delivery date, so the return window cannot be checked."
    if now - order.delivered_at > timedelta(days=window_days):
        return (
            f"Order {order.number} was delivered more than {window_days} days ago; "
            "the return window has closed."
        )
    return None


def line_return_status(
    order: OrderFacts, line: OrderLine, now: datetime, window_days: int
) -> LineReturnStatus:
    changed_mind_allowed = line.category is not Category.CUTLERY
    block = _order_block(order, now, window_days)
    if block is not None:
        return LineReturnStatus(0, block, changed_mind_allowed)
    remaining = line.quantity - line.returned_qty
    if remaining == 0:
        reason = f"All units of SKU {line.sku} have already been returned."
        return LineReturnStatus(0, reason, changed_mind_allowed)
    return LineReturnStatus(remaining, None, changed_mind_allowed)


def evaluate_return(
    order: OrderFacts,
    requested: Sequence[RequestedLine],
    reason: ReturnReason,
    now: datetime,
    window_days: int,
) -> ReturnDecision:
    """Validate a return and compute the refund; raises PolicyViolation on the first problem."""
    block = _order_block(order, now, window_days)
    if block is not None:
        raise PolicyViolation(block)
    if not requested:
        raise PolicyViolation("A return needs at least one line.")

    by_sku = {line.sku: line for line in order.lines}
    seen: set[str] = set()
    accepted: list[tuple[OrderLine, int]] = []
    for req in requested:
        if req.sku in seen:
            raise PolicyViolation(
                f"SKU {req.sku} appears more than once; combine it into one line."
            )
        seen.add(req.sku)
        line = by_sku.get(req.sku)
        if line is None:
            raise PolicyViolation(f"SKU {req.sku} is not on order {order.number}.")
        if req.quantity < 1:
            raise PolicyViolation(f"Quantity for SKU {req.sku} must be at least 1.")
        remaining = line.quantity - line.returned_qty
        if req.quantity > remaining:
            raise PolicyViolation(
                f"Cannot return {req.quantity} of SKU {req.sku}; "
                f"only {remaining} remaining on order {order.number}."
            )
        if line.category is Category.CUTLERY and reason is ReturnReason.CHANGED_MIND:
            raise PolicyViolation(
                f"SKU {req.sku} is cutlery and cannot be returned for change of mind."
            )
        accepted.append((line, req.quantity))

    refund = sum(line.unit_price_cents * qty for line, qty in accepted)
    return ReturnDecision(refund, restocks(reason), tuple(accepted))


def evaluate_cancel(order: OrderFacts) -> CancelDecision:
    """Only orders still in `placed` can be cancelled; everything is refunded and restocked."""
    if order.status is not OrderStatus.PLACED:
        raise PolicyViolation(
            f"Order {order.number} is {order.status.value}; only placed orders can be cancelled."
        )
    return CancelDecision(order.total_cents, tuple((line, line.quantity) for line in order.lines))
