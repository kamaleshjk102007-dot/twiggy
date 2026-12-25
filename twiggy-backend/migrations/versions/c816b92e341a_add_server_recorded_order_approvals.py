"""add server-recorded order approvals

Revision ID: c816b92e341a
Revises: af80f4ce152c
Create Date: 2026-12-23 00:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c816b92e341a"
down_revision: Union[str, None] = "af80f4ce152c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("tokens_valid_after", sa.DateTime(timezone=True), nullable=True))
    op.add_column("order_confirmations", sa.Column("cart_id", sa.String(length=36), nullable=True))
    op.add_column("order_confirmations", sa.Column("address_id", sa.String(length=36), nullable=True))
    op.add_column("order_confirmations", sa.Column("address_fingerprint", sa.String(length=64), nullable=True))

    op.create_table(
        "order_approvals",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("confirmation_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("cart_id", sa.String(length=36), nullable=False),
        sa.Column("restaurant_id", sa.String(length=16), nullable=False),
        sa.Column("cart_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("address_id", sa.String(length=36), nullable=True),
        sa.Column("address_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("subtotal", sa.Integer(), nullable=False),
        sa.Column("delivery_fee", sa.Integer(), nullable=False),
        sa.Column("taxes", sa.Integer(), nullable=False),
        sa.Column("discount", sa.Integer(), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("extra_charge_approved", sa.Boolean(), nullable=False),
        sa.Column("approval_channel", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="active", nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("order_id", sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(["confirmation_id"], ["order_confirmations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("confirmation_id"),
    )
    op.create_index("ix_order_approvals_user_status", "order_approvals", ["user_id", "status"])
    op.create_index("ix_order_approvals_cart", "order_approvals", ["cart_id"])


def downgrade() -> None:
    op.drop_index("ix_order_approvals_cart", table_name="order_approvals")
    op.drop_index("ix_order_approvals_user_status", table_name="order_approvals")
    op.drop_table("order_approvals")
    op.drop_column("order_confirmations", "address_fingerprint")
    op.drop_column("order_confirmations", "address_id")
    op.drop_column("order_confirmations", "cart_id")
    op.drop_column("users", "tokens_valid_after")
