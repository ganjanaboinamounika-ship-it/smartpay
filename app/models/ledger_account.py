from datetime import datetime, timezone
from enum import Enum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship, backref

from app.core.database import Base


class LedgerAccountType(str, Enum):
    WALLET = "WALLET"
    SYSTEM_FUNDING = "SYSTEM_FUNDING"
    SYSTEM_SETTLEMENT = "SYSTEM_SETTLEMENT"


class LedgerAccountStatus(str, Enum):
    ACTIVE = "ACTIVE"
    CLOSED = "CLOSED"


class LedgerAccount(Base):
    __tablename__ = "ledger_accounts"

    __table_args__ = (
        UniqueConstraint(
            "wallet_id",
            name="uq_ledger_account_wallet_id",
        ),
        CheckConstraint(
            "currency = 'INR'",
            name="ck_ledger_account_currency_inr",
        ),
        CheckConstraint(
            "(account_type = 'WALLET' AND wallet_id IS NOT NULL) "
            "OR (account_type IN ('SYSTEM_FUNDING', 'SYSTEM_SETTLEMENT') "
            "AND wallet_id IS NULL)",
            name="ck_ledger_account_wallet_relationship",
        ),
        CheckConstraint(
            "status IN ('ACTIVE', 'CLOSED')",
            name="ck_ledger_account_status",
        ),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True,
    )

    wallet_id: Mapped[int | None] = mapped_column(
        ForeignKey("wallets.id"),
        nullable=True,
    )

    account_reference: Mapped[str] = mapped_column(
        String(60),
        unique=True,
        nullable=False,
        index=True,
    )

    account_type: Mapped[LedgerAccountType] = mapped_column(
        String(30),
        nullable=False,
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        default="INR",
    )

    status: Mapped[LedgerAccountStatus] = mapped_column(
        String(20),
        nullable=False,
        default=LedgerAccountStatus.ACTIVE,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    wallet = relationship("Wallet", backref=backref("ledger_account", uselist=False))
