"""Shared enums. Tool input/output schemas are added alongside the features that use them."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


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


class ReturnItemIn(BaseModel):
    sku: str = Field(max_length=32)
    quantity: int = Field(ge=1, le=100)


class ReturnRequest(BaseModel):
    order_number: str
    items: list[ReturnItemIn] = Field(min_length=1, max_length=20)
    reason: ReturnReason


class CancelRequest(BaseModel):
    order_number: str
    reason: str = Field(min_length=1, max_length=500)


class PreviewLine(BaseModel):
    sku: str
    name: str
    quantity: int
    unit_price_cents: int


class ActionPreview(BaseModel):
    action: ActionKind
    order_number: str
    refund_cents: int
    items: list[PreviewLine]
    restock: bool
    confirmation_token: str
    expires_at: datetime
    message: str


class ActionResult(BaseModel):
    action: ActionKind
    record_id: int
    order_number: str
    refund_cents: int
    restocked: bool
    replayed: bool
