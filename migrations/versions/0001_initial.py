"""Initial schema and least-privilege group roles.

Revision ID: 0001
Revises:
Create Date: 2026-12-11
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

ORDER_STATUS = ("placed", "shipped", "delivered", "cancelled")
CATEGORY = ("cookware", "appliances", "cutlery", "tableware", "storage", "textiles")
RETURN_REASON = ("damaged", "wrong_item", "not_as_described", "changed_mind")
ACTION_KIND = ("return", "cancel")
AUDIT_OUTCOME = ("ok", "preview", "denied", "error")
SCOPE = ("read", "write")


def _enum(name: str, values: tuple[str, ...]) -> pg.ENUM:
    return pg.ENUM(*values, name=name, create_type=False)


def _id(big: bool = False) -> sa.Column:
    kind = sa.BigInteger() if big else sa.Integer()
    return sa.Column("id", kind, sa.Identity(), primary_key=True)


def _ts(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    for name, values in [
        ("order_status", ORDER_STATUS),
        ("category", CATEGORY),
        ("return_reason", RETURN_REASON),
        ("action_kind", ACTION_KIND),
        ("audit_outcome", AUDIT_OUTCOME),
        ("scope", SCOPE),
    ]:
        pg.ENUM(*values, name=name).create(op.get_bind())

    op.create_table(
        "customers",
        _id(),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("full_name", sa.String(255), nullable=False),
        sa.Column("phone", sa.String(32)),
        _ts("created_at"),
    )
    op.create_table(
        "products",
        _id(),
        sa.Column("sku", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("category", _enum("category", CATEGORY), nullable=False),
        sa.Column("price_cents", sa.Integer(), nullable=False),
        sa.Column("stock_qty", sa.Integer(), nullable=False),
        sa.CheckConstraint("stock_qty >= 0", name="ck_products_stock_qty_nonneg"),
    )
    op.create_table(
        "orders",
        _id(),
        sa.Column("number", sa.String(32), nullable=False, unique=True),
        sa.Column("customer_id", sa.Integer(), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("status", _enum("order_status", ORDER_STATUS), nullable=False),
        _ts("placed_at"),
        _ts("shipped_at", nullable=True),
        _ts("delivered_at", nullable=True),
        sa.Column("carrier", sa.String(64)),
        sa.Column("tracking_number", sa.String(64)),
        sa.Column("total_cents", sa.Integer(), nullable=False),
    )
    op.create_index("ix_orders_customer_id", "orders", ["customer_id"])
    op.create_table(
        "order_items",
        _id(),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id"), nullable=False),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id"), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price_cents", sa.Integer(), nullable=False),
        sa.Column("returned_qty", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint("returned_qty <= quantity", name="ck_order_items_returned_le_quantity"),
        sa.CheckConstraint("returned_qty >= 0", name="ck_order_items_returned_nonneg"),
    )
    op.create_index("ix_order_items_order_id", "order_items", ["order_id"])
    op.create_table(
        "returns",
        _id(),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id"), nullable=False),
        sa.Column("reason", _enum("return_reason", RETURN_REASON), nullable=False),
        sa.Column("refund_cents", sa.Integer(), nullable=False),
        sa.Column("restocked", sa.Boolean(), nullable=False),
        sa.Column("actor", sa.String(128), nullable=False),
        _ts("created_at"),
    )
    op.create_index("ix_returns_order_id", "returns", ["order_id"])
    op.create_table(
        "return_items",
        _id(),
        sa.Column("return_id", sa.Integer(), sa.ForeignKey("returns.id"), nullable=False),
        sa.Column("order_item_id", sa.Integer(), sa.ForeignKey("order_items.id"), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
    )
    op.create_index("ix_return_items_return_id", "return_items", ["return_id"])
    op.create_table(
        "cancellations",
        _id(),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id"), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("refund_cents", sa.Integer(), nullable=False),
        sa.Column("actor", sa.String(128), nullable=False),
        _ts("created_at"),
    )
    op.create_index("ix_cancellations_order_id", "cancellations", ["order_id"])
    op.create_table(
        "order_notes",
        _id(),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id"), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("actor", sa.String(128), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        _ts("created_at"),
        sa.UniqueConstraint("actor", "idempotency_key", name="uq_order_notes_actor_key"),
    )
    op.create_index("ix_order_notes_order_id", "order_notes", ["order_id"])
    op.create_table(
        "pending_actions",
        sa.Column("token", sa.String(64), primary_key=True),
        sa.Column("action", _enum("action_kind", ACTION_KIND), nullable=False),
        sa.Column("args", pg.JSONB(), nullable=False),
        sa.Column("actor", sa.String(128), nullable=False),
        _ts("expires_at"),
        _ts("consumed_at", nullable=True),
        sa.Column("result", pg.JSONB()),
    )
    op.create_table(
        "api_keys",
        _id(),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("key_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("scopes", sa.ARRAY(_enum("scope", SCOPE)), nullable=False),
        _ts("created_at"),
        _ts("revoked_at", nullable=True),
    )
    op.create_table(
        "audit_log",
        _id(big=True),
        _ts("at"),
        sa.Column("request_id", sa.String(64), nullable=False),
        sa.Column("actor", sa.String(128), nullable=False),
        sa.Column("transport", sa.String(16), nullable=False),
        sa.Column("tool", sa.String(64), nullable=False),
        sa.Column("args", pg.JSONB(), nullable=False),
        sa.Column("outcome", _enum("audit_outcome", AUDIT_OUTCOME), nullable=False),
        sa.Column("detail", sa.Text()),
    )

    _grant_roles()


def _grant_roles() -> None:
    # NOLOGIN group roles; login users are created at deploy time by ensure_login_roles.
    for role in ("storeops_read", "storeops_write"):
        op.execute(
            f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') "
            f"THEN CREATE ROLE {role} NOLOGIN; END IF; END $$"
        )

    read_tables = (
        "customers, products, orders, order_items, returns, return_items, "
        "cancellations, order_notes, api_keys"
    )
    for role in ("storeops_read", "storeops_write"):
        op.execute(f"GRANT SELECT ON {read_tables} TO {role}")
        op.execute(f"GRANT INSERT ON audit_log TO {role}")
        op.execute(f"GRANT USAGE ON SEQUENCE audit_log_id_seq TO {role}")

    op.execute(
        "GRANT INSERT ON returns, return_items, cancellations, order_notes, pending_actions "
        "TO storeops_write"
    )
    op.execute("GRANT SELECT ON pending_actions TO storeops_write")
    op.execute("GRANT UPDATE (stock_qty) ON products TO storeops_write")
    op.execute("GRANT UPDATE (status) ON orders TO storeops_write")
    op.execute("GRANT UPDATE (returned_qty) ON order_items TO storeops_write")
    op.execute("GRANT UPDATE (consumed_at, result) ON pending_actions TO storeops_write")
    op.execute(
        "GRANT USAGE ON SEQUENCE returns_id_seq, return_items_id_seq, cancellations_id_seq, "
        "order_notes_id_seq TO storeops_write"
    )


def downgrade() -> None:
    for table in (
        "audit_log",
        "api_keys",
        "pending_actions",
        "order_notes",
        "cancellations",
        "return_items",
        "returns",
        "order_items",
        "orders",
        "products",
        "customers",
    ):
        op.drop_table(table)
    for name in (
        "scope",
        "audit_outcome",
        "action_kind",
        "return_reason",
        "category",
        "order_status",
    ):
        pg.ENUM(name=name).drop(op.get_bind())
