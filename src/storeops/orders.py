"""Order and stock lookups (read side)."""

from datetime import datetime

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from storeops.db import (
    Cancellation,
    Order,
    OrderItem,
    OrderNote,
    Product,
    Return,
    escape_like,
)
from storeops.errors import NotFound, PolicyViolation
from storeops.models import (
    ActionKind,
    ActionResult,
    CancelRequest,
    NoteOut,
    OrderDetail,
    OrderLineOut,
    OrderStatus,
    ReturnOut,
    StockItem,
    StockResult,
)
from storeops.policy import (
    CancelDecision,
    OrderFacts,
    OrderLine,
    evaluate_cancel,
    line_return_status,
)


def load_order_facts(
    session: Session, order_number: str, *, lock: bool = False
) -> tuple[Order, OrderFacts]:
    """Load an order and its lines; `lock=True` row-locks them for a write in this transaction."""
    order_stmt = select(Order).where(Order.number == order_number)
    items_stmt = (
        select(OrderItem, Product)
        .join(Product, Product.id == OrderItem.product_id)
        .order_by(OrderItem.id)
    )
    if lock:
        order_stmt = order_stmt.with_for_update()
        items_stmt = items_stmt.with_for_update(of=OrderItem)
    order = session.scalars(order_stmt).one_or_none()
    if order is None:
        raise NotFound(f"Order {order_number} not found.")
    rows = session.execute(items_stmt.where(OrderItem.order_id == order.id)).all()
    lines = tuple(
        OrderLine(
            order_item_id=item.id,
            sku=product.sku,
            name=product.name,
            category=product.category,
            quantity=item.quantity,
            returned_qty=item.returned_qty,
            unit_price_cents=item.unit_price_cents,
        )
        for item, product in rows
    )
    facts = OrderFacts(
        number=order.number,
        status=order.status,
        delivered_at=order.delivered_at,
        total_cents=order.total_cents,
        lines=lines,
    )
    return order, facts


def get_order(session: Session, order_number: str, now: datetime, window_days: int) -> OrderDetail:
    order, facts = load_order_facts(session, order_number)
    lines = []
    for line in facts.lines:
        status = line_return_status(facts, line, now, window_days)
        lines.append(
            OrderLineOut(
                sku=line.sku,
                name=line.name,
                quantity=line.quantity,
                unit_price_cents=line.unit_price_cents,
                returned_qty=line.returned_qty,
                returnable_qty=status.returnable_qty,
                not_returnable_reason=status.blocked_reason,
                changed_mind_allowed=status.changed_mind_allowed,
            )
        )
    notes = session.scalars(
        select(OrderNote)
        .where(OrderNote.order_id == order.id)
        .order_by(OrderNote.created_at.desc(), OrderNote.id.desc())
    ).all()
    returns = session.scalars(
        select(Return).where(Return.order_id == order.id).order_by(Return.created_at, Return.id)
    ).all()
    return OrderDetail(
        number=order.number,
        customer_id=order.customer_id,
        status=order.status,
        placed_at=order.placed_at,
        shipped_at=order.shipped_at,
        delivered_at=order.delivered_at,
        carrier=order.carrier,
        tracking_number=order.tracking_number,
        total_cents=order.total_cents,
        lines=lines,
        # Note bodies are free text written by staff or agents; they are returned as data only.
        notes=[NoteOut(created_at=n.created_at, actor=n.actor, body=n.body) for n in notes],
        returns=[
            ReturnOut(
                id=r.id, created_at=r.created_at, reason=r.reason, refund_cents=r.refund_cents
            )
            for r in returns
        ],
    )


def check_stock(session: Session, sku: str | None, query: str | None, limit: int) -> StockResult:
    """Look up stock by exact SKU or by a name/SKU fragment; exactly one filter is required."""
    if (sku is None) == (query is None):
        raise PolicyViolation("Provide exactly one of sku or query.")
    stmt = select(Product).order_by(Product.sku).limit(limit)
    if sku is not None:
        stmt = stmt.where(Product.sku == sku)
    elif query is not None:
        pattern = f"%{escape_like(query.strip())}%"
        stmt = stmt.where(
            or_(Product.name.ilike(pattern, escape="\\"), Product.sku.ilike(pattern, escape="\\"))
        )
    return StockResult(
        items=[
            StockItem(
                sku=p.sku,
                name=p.name,
                category=p.category,
                price_cents=p.price_cents,
                stock_qty=p.stock_qty,
            )
            for p in session.scalars(stmt)
        ]
    )


def preview_cancel(session: Session, req: CancelRequest) -> CancelDecision:
    _, facts = load_order_facts(session, req.order_number)
    return evaluate_cancel(facts)


def execute_cancel(session: Session, req: CancelRequest, actor: str, now: datetime) -> ActionResult:
    """Lock the order, re-check it is still `placed`, cancel it and put every unit back in stock."""
    order, facts = load_order_facts(session, req.order_number, lock=True)
    decision = evaluate_cancel(facts)
    order.status = OrderStatus.CANCELLED
    # Sorted SKU order gives concurrent transactions one lock order, avoiding deadlocks.
    for line, qty in sorted(decision.lines, key=lambda lq: lq[0].sku):
        # Atomic increment so concurrent restocks of the same product cannot lose updates.
        session.execute(
            update(Product).where(Product.sku == line.sku).values(stock_qty=Product.stock_qty + qty)
        )
    row = Cancellation(
        order_id=order.id,
        reason=req.reason,
        refund_cents=decision.refund_cents,
        actor=actor,
        created_at=now,
    )
    session.add(row)
    session.flush()
    return ActionResult(
        action=ActionKind.CANCEL,
        record_id=row.id,
        order_number=order.number,
        refund_cents=decision.refund_cents,
        restocked=True,
        replayed=False,
    )
