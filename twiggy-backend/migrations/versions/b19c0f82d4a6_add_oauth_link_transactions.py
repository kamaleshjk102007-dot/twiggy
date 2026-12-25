"""add short-lived one-use Logto account-linking transactions

Revision ID: b19c0f82d4a6
Revises: e12f4a8c9d71
Create Date: 2026-12-26 00:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b19c0f82d4a6"
down_revision: Union[str, None] = "e12f4a8c9d71"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "oauth_link_transactions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("state_hash", sa.String(length=64), nullable=False),
        sa.Column("nonce_hash", sa.String(length=64), nullable=False),
        sa.Column("cookie_binding_hash", sa.String(length=64), nullable=False),
        sa.Column("code_verifier_ciphertext", sa.Text(), nullable=False),
        sa.Column("verified_subject_ciphertext", sa.Text(), nullable=True),
        sa.Column("completion_ticket_hash", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'exchanging', 'verified', 'consumed', 'failed', 'cancelled')",
            name="ck_oauth_link_transactions_status_values",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_oauth_link_transactions"),
        sa.UniqueConstraint("completion_ticket_hash", name="uq_oauth_link_transactions_completion_ticket_hash"),
        sa.UniqueConstraint("state_hash", name="uq_oauth_link_transactions_state_hash"),
    )
    op.create_index(
        "ix_oauth_link_transactions_user_status", "oauth_link_transactions", ["user_id", "status"]
    )
    op.create_index("ix_oauth_link_transactions_expires_at", "oauth_link_transactions", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_oauth_link_transactions_expires_at", table_name="oauth_link_transactions")
    op.drop_index("ix_oauth_link_transactions_user_status", table_name="oauth_link_transactions")
    op.drop_table("oauth_link_transactions")
