from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, utcnow
from app.models.user import new_uuid


class OrderConfirmation(Base):
    """Single-use, user-bound, cart-snapshot-bound order confirmation.

    The raw confirmation id is returned to the client once. Only its SHA-256
    hash is stored, so a database leak does not reveal usable ids.
    """

    __tablename__ = "order_confirmations"
    __table_args__ = (
        Index("ix_confirmations_user_status", "user_id", "status"),
        Index("ix_confirmations_user_cart", "user_id", "cart_fingerprint"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    confirmation_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    restaurant_id: Mapped[str | None] = mapped_column(String(16), nullable=True)
    cart_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    cart_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    address_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    address_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    subtotal: Mapped[int] = mapped_column(Integer, nullable=False)
    delivery_fee: Mapped[int] = mapped_column(Integer, nullable=False)
    taxes: Mapped[int] = mapped_column(Integer, nullable=False)
    discount: Mapped[int] = mapped_column(Integer, nullable=False)
    total: Mapped[int] = mapped_column(Integer, nullable=False)
    requires_extra_approval: Mapped[bool] = mapped_column(nullable=False, default=False)
    # active | used | invalidated | expired
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active", server_default="active")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    order_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("orders.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
