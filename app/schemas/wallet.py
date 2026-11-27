from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class WalletBalanceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    wallet_reference: str
    currency: str
    status: str
    balance: Decimal
    created_at: datetime

class WalletTopUpRequest(BaseModel):
    amount: Decimal = Field(
        gt=0,
        max_digits=12,
        decimal_places=2,
    )
class WalletTopUpResponse(BaseModel):
    transaction_reference: str
    transaction_type: str
    status: str
    amount: Decimal
    currency: str
    wallet_reference: str
    balance: Decimal
    created_at: datetime
class WalletTransferRequest(BaseModel):
    receiver_wallet_reference: str = Field(
        min_length=10,
        max_length=100,
    )
    amount: Decimal = Field(
        gt=0,
        max_digits=12,
        decimal_places=2,
    )


class WalletTransferResponse(BaseModel):
    transaction_reference: str
    transaction_type: str
    status: str
    amount: Decimal
    currency: str
    sender_wallet_reference: str
    receiver_wallet_reference: str
    sender_balance: Decimal
    created_at: datetime

class WalletTransactionHistoryItem(BaseModel):
    transaction_reference: str
    transaction_type: str
    status: str
    amount: Decimal
    currency: str
    direction: str
    description: str | None = None
    created_at: datetime


class WalletTransactionHistoryResponse(BaseModel):
    items: list[WalletTransactionHistoryItem]
    total: int
    limit: int
    offset: int