"""Shared enums. Tool input/output schemas are added alongside the features that use them."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel


class Scope(StrEnum):
    READ = "read"
    WRITE = "write"


class OrderStatus(StrEnum):
    PLACED = "placed"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


class Category(StrEnum):
    COOKWARE = "cookware"
    APPLIANCES = "appliances"
    CUTLERY = "cutlery"
    TABLEWARE = "tableware"
    STORAGE = "storage"
    TEXTILES = "textiles"


class ReturnReason(StrEnum):
    DAMAGED = "damaged"
    WRONG_ITEM = "wrong_item"
    NOT_AS_DESCRIBED = "not_as_described"
    CHANGED_MIND = "changed_mind"


class ActionKind(StrEnum):
    RETURN = "return"
    CANCEL = "cancel"


class AuditOutcome(StrEnum):
    OK = "ok"
    PREVIEW = "preview"
    DENIED = "denied"
    ERROR = "error"


class CustomerMatch(BaseModel):
    id: int
    full_name: str
    email_masked: str
    order_count: int


class CustomerSearchResult(BaseModel):
    items: list[CustomerMatch]
    next_offset: int | None


class OrderSummary(BaseModel):
    number: str
    placed_at: datetime
    status: OrderStatus
    total_cents: int


class CustomerDetail(BaseModel):
    id: int
    full_name: str
    email: str
    phone: str
    created_at: datetime
    recent_orders: list[OrderSummary]


class OrderLineOut(BaseModel):
    sku: str
    name: str
    quantity: int
    unit_price_cents: int
    returned_qty: int
    returnable_qty: int
    not_returnable_reason: str | None
    changed_mind_allowed: bool


class NoteOut(BaseModel):
    created_at: datetime
    actor: str
    body: str


class ReturnOut(BaseModel):
    id: int
    created_at: datetime
    reason: ReturnReason
    refund_cents: int


class OrderDetail(BaseModel):
    number: str
    customer_id: int
    status: OrderStatus
    placed_at: datetime
    shipped_at: datetime | None
    delivered_at: datetime | None
    carrier: str | None
    tracking_number: str | None
    total_cents: int
    lines: list[OrderLineOut]
    notes: list[NoteOut]
    returns: list[ReturnOut]


class StockItem(BaseModel):
    sku: str
    name: str
    category: Category
    price_cents: int
    stock_qty: int


class StockResult(BaseModel):
    items: list[StockItem]


class NoteResult(BaseModel):
    note_id: int
    created: bool
