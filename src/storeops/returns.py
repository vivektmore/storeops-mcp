"""Return preview and execution. Tokens are created only in confirm.py."""

from datetime import datetime

from sqlalchemy import update
from sqlalchemy.orm import Session

from storeops.db import OrderItem, Product, Return, ReturnItem
from storeops.models import ActionKind, ActionResult, ReturnRequest
from storeops.orders import load_order_facts
from storeops.policy import RequestedLine, ReturnDecision, evaluate_return


def _requested(req: ReturnRequest) -> list[RequestedLine]:
    return [RequestedLine(sku=i.sku, quantity=i.quantity) for i in req.items]


def preview_return(
    session: Session, req: ReturnRequest, now: datetime, window_days: int
) -> ReturnDecision:
    _, facts = load_order_facts(session, req.order_number)
    return evaluate_return(facts, _requested(req), req.reason, now, window_days)


def execute_return(
    session: Session, req: ReturnRequest, actor: str, now: datetime, window_days: int
) -> ActionResult:
    """Lock the order, re-check the policy against current state, then write the return."""
    order, facts = load_order_facts(session, req.order_number, lock=True)
    decision = evaluate_return(facts, _requested(req), req.reason, now, window_days)
    row = Return(
        order_id=order.id,
        reason=req.reason,
        refund_cents=decision.refund_cents,
        restocked=decision.restock,
        actor=actor,
        created_at=now,
    )
    session.add(row)
    session.flush()
    for line, qty in decision.lines:
        session.add(ReturnItem(return_id=row.id, order_item_id=line.order_item_id, quantity=qty))
        session.execute(
            update(OrderItem)
            .where(OrderItem.id == line.order_item_id)
            .values(returned_qty=OrderItem.returned_qty + qty)
        )
    if decision.restock:
        # Sorted SKU order gives concurrent transactions one lock order, avoiding deadlocks.
        # Atomic increment so concurrent restocks of the same product cannot lose updates.
        for line, qty in sorted(decision.lines, key=lambda lq: lq[0].sku):
            session.execute(
                update(Product)
                .where(Product.sku == line.sku)
                .values(stock_qty=Product.stock_qty + qty)
            )
    return ActionResult(
        action=ActionKind.RETURN,
        record_id=row.id,
        order_number=order.number,
        refund_cents=decision.refund_cents,
        restocked=decision.restock,
        replayed=False,
    )
