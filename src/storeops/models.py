"""Shared enums. Tool input/output schemas are added alongside the features that use them."""

from enum import StrEnum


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
