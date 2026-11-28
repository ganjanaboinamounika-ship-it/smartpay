from datetime import datetime, timezone
from enum import Enum

from sqlalchemy import CheckConstraint, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class LedgerTransactionType(str, Enum):
    TOPUP = "TOPUP"
    TRANSFER = "TRANSFER"
    REFUND = "REFUND"
    ADJUSTMENT = "ADJUSTMENT"
    PAYMENT = "PAYMENT"


class LedgerTransactionStatus(str, Enum):
    PENDING = "PENDING"
    POSTED = "POSTED"
    REVERSED = "REVERSED"


class LedgerTransaction(Base):
    __tablename__ = "ledger_transactions"

    __table_args__ = (
        CheckConstraint(
            "transaction_type IN ('TOPUP', 'TRANSFER', 'REFUND', 'ADJUSTMENT', 'PAYMENT')",
            name="ck_ledger_transaction_type",
        ),
        CheckConstraint(
            "status IN ('PENDING', 'POSTED', 'REVERSED')",
            name="ck_ledger_transaction_status",
        ),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True,
    )

    transaction_reference: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
        index=True,
    )

    transaction_type: Mapped[LedgerTransactionType] = mapped_column(
        String(30),
        nullable=False,
    )

    status: Mapped[LedgerTransactionStatus] = mapped_column(
        String(20),
        nullable=False,
        default=LedgerTransactionStatus.PENDING,
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    entries = relationship(
        "LedgerEntry",
        back_populates="transaction",
    )
