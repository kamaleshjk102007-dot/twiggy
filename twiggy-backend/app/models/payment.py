from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, utcnow
from app.models.user import new_uuid

PAYMENT_STATUSES = ("PENDING", "AUTHORIZED", "CAPTURED", "FAILED", "REFUNDED")


class Payment(Base):
    """Payment record prepared for a future gateway integration (for example Razorpay).

    No gateway is integrated yet. Orders create a PENDING record only. Nothing in
    this codebase marks a payment as captured or paid.
    """

    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING','AUTHORIZED','CAPTURED','FAILED','REFUNDED')",
            name="payment_status_valid",
        ),
        CheckConstraint("amount >= 0", name="amount_non_negative"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    order_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    # cash_on_delivery | upi | card | netbanking | wallet (only cash_on_delivery is used today)
    method: Mapped[str] = mapped_column(String(24), nullable=False, default="cash_on_delivery")
    gateway_reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING", server_default="PENDING")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
