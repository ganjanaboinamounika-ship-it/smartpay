import hashlib
import re

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.core.database import get_db
from app.models import (
    LedgerEntry,
    LedgerEntryType,
    LedgerTransaction,
    LedgerTransactionType,
    User,
    Wallet,
)
from app.schemas.wallet import (
    WalletBalanceResponse,
    WalletTopUpRequest,
    WalletTopUpResponse,
    WalletTransferRequest,
    WalletTransferResponse,
    WalletTransactionHistoryResponse,
)
from app.services.wallet_service import (
    WalletError,
    get_user_wallet,
    get_wallet_balance,
    get_wallet_ledger_account,
    get_wallet_transaction_history,
    top_up_wallet,
    transfer_wallet,
)
router = APIRouter(
    prefix="/wallet",
    tags=["Wallet"],
)


@router.get(
    "/balance",
    response_model=WalletBalanceResponse,
)
def get_wallet_balance_endpoint(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        wallet = get_user_wallet(db, current_user.id)
        balance = get_wallet_balance(db, wallet.id)

        return WalletBalanceResponse(
            wallet_reference=wallet.wallet_reference,
            currency=wallet.currency,
            status=wallet.status,
            balance=balance,
            created_at=wallet.created_at,
        )

    except WalletError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.post(
    "/top-up",
    response_model=WalletTopUpResponse,
    status_code=status.HTTP_201_CREATED,
)
def top_up_wallet_endpoint(
    top_up_data: WalletTopUpRequest,
    response: Response,
    idempotency_key: str = Header(
        ...,
        alias="Idempotency-Key",
        min_length=8,
        max_length=255,
    ),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not re.fullmatch(r"[A-Za-z0-9._:-]{8,255}", idempotency_key):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Idempotency-Key format.",
        )

    key_hash = hashlib.sha256(
        idempotency_key.encode("utf-8")
    ).hexdigest()

    transaction_reference = (
        f"WALLET-TOPUP-{current_user.id}-{key_hash}"
    )

    try:
        wallet = get_user_wallet(db, current_user.id)
        wallet_account = get_wallet_ledger_account(db, wallet.id)

        def find_existing_transaction():
            return db.scalar(
                select(LedgerTransaction).where(
                    LedgerTransaction.transaction_reference
                    == transaction_reference
                )
            )

        def build_existing_response(transaction):
            if (
                transaction is None
                or transaction.transaction_type
                != LedgerTransactionType.TOPUP.value
                or transaction.status != "POSTED"
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Idempotency key cannot be reused.",
                )

            credit_entry = db.scalar(
                select(LedgerEntry).where(
                    LedgerEntry.ledger_transaction_id == transaction.id,
                    LedgerEntry.ledger_account_id == wallet_account.id,
                    LedgerEntry.entry_type == LedgerEntryType.CREDIT.value,
                )
            )

            if (
                credit_entry is None
                or credit_entry.amount != top_up_data.amount
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Idempotency-Key was already used with different top-up details.",
                )

            response.status_code = status.HTTP_200_OK

            return WalletTopUpResponse(
                transaction_reference=transaction.transaction_reference,
                transaction_type=transaction.transaction_type,
                status=transaction.status,
                amount=credit_entry.amount,
                currency=credit_entry.currency,
                wallet_reference=wallet.wallet_reference,
                balance=get_wallet_balance(db, wallet.id),
                created_at=transaction.created_at,
            )

        # Check whether this request was already completed.
        existing_transaction = find_existing_transaction()

        if existing_transaction is not None:
            return build_existing_response(existing_transaction)

        transaction = top_up_wallet(
            db=db,
            user_id=current_user.id,
            amount=top_up_data.amount,
            transaction_reference=transaction_reference,
        )

        # Calculate balance before committing.
        balance = get_wallet_balance(db, wallet.id)

        result = WalletTopUpResponse(
            transaction_reference=transaction.transaction_reference,
            transaction_type=transaction.transaction_type,
            status=transaction.status,
            amount=top_up_data.amount,
            currency="INR",
            wallet_reference=wallet.wallet_reference,
            balance=balance,
            created_at=transaction.created_at,
        )

        db.commit()

        return result

    except IntegrityError:
        db.rollback()

        # Another request may have completed the same key first.
        existing_transaction = find_existing_transaction()

        if existing_transaction is not None:
            return build_existing_response(existing_transaction)

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Top-up could not be completed. Please retry using the same Idempotency-Key.",
        )

    except WalletError as exc:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    except Exception:
        db.rollback()
        raise
@router.post(
    "/transfer",
    response_model=WalletTransferResponse,
    status_code=status.HTTP_201_CREATED,
)
def transfer_wallet_endpoint(
    transfer_data: WalletTransferRequest,
    response: Response,
    idempotency_key: str = Header(
        ...,
        alias="Idempotency-Key",
        min_length=8,
        max_length=255,
    ),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not re.fullmatch(r"[A-Za-z0-9._:-]{8,255}", idempotency_key):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Idempotency-Key format.",
        )

    key_hash = hashlib.sha256(
        idempotency_key.encode("utf-8")
    ).hexdigest()

    transaction_reference = (
        f"WALLET-TRANSFER-{current_user.id}-{key_hash}"
    )

    try:
        sender_wallet = get_user_wallet(db, current_user.id)
        sender_account = get_wallet_ledger_account(
            db,
            sender_wallet.id,
        )

        def find_existing_transaction():
            return db.scalar(
                select(LedgerTransaction).where(
                    LedgerTransaction.transaction_reference
                    == transaction_reference
                )
            )

        def build_existing_response(transaction):
            if (
                transaction is None
                or transaction.transaction_type
                != LedgerTransactionType.TRANSFER.value
                or transaction.status != "POSTED"
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Idempotency key cannot be reused.",
                )

            debit_entry = db.scalar(
                select(LedgerEntry).where(
                    LedgerEntry.ledger_transaction_id == transaction.id,
                    LedgerEntry.ledger_account_id == sender_account.id,
                    LedgerEntry.entry_type == LedgerEntryType.DEBIT.value,
                )
            )

            credit_entry = db.scalar(
                select(LedgerEntry).where(
                    LedgerEntry.ledger_transaction_id == transaction.id,
                    LedgerEntry.entry_type == LedgerEntryType.CREDIT.value,
                )
            )

            if (
                debit_entry is None
                or credit_entry is None
                or debit_entry.amount != transfer_data.amount
                or credit_entry.amount != transfer_data.amount
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Idempotency-Key was already used with different transfer details.",
                )

            receiver_wallet = db.scalar(
                select(Wallet).where(
                   Wallet.id == credit_entry.account.wallet_id
                )
            )

            if (
                receiver_wallet is None
                or receiver_wallet.wallet_reference
                != transfer_data.receiver_wallet_reference
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Idempotency-Key was already used with different transfer details.",
                )

            response.status_code = status.HTTP_200_OK

            return WalletTransferResponse(
                transaction_reference=transaction.transaction_reference,
                transaction_type=transaction.transaction_type,
                status=transaction.status,
                amount=debit_entry.amount,
                currency=debit_entry.currency,
                sender_wallet_reference=sender_wallet.wallet_reference,
                receiver_wallet_reference=receiver_wallet.wallet_reference,
                sender_balance=get_wallet_balance(
                    db,
                    sender_wallet.id,
                ),
                created_at=transaction.created_at,
            )

        existing_transaction = find_existing_transaction()

        if existing_transaction is not None:
            return build_existing_response(existing_transaction)

        transaction, sender_wallet, receiver_wallet, sender_balance = (
            transfer_wallet(
                db=db,
                sender_user_id=current_user.id,
                receiver_wallet_reference=transfer_data.receiver_wallet_reference,
                amount=transfer_data.amount,
                transaction_reference=transaction_reference,
            )
        )

        result = WalletTransferResponse(
            transaction_reference=transaction.transaction_reference,
            transaction_type=transaction.transaction_type,
            status=transaction.status,
            amount=transfer_data.amount,
            currency="INR",
            sender_wallet_reference=sender_wallet.wallet_reference,
            receiver_wallet_reference=receiver_wallet.wallet_reference,
            sender_balance=sender_balance,
            created_at=transaction.created_at,
        )

        db.commit()

        return result

    except IntegrityError:
        db.rollback()

        existing_transaction = find_existing_transaction()

        if existing_transaction is not None:
            return build_existing_response(existing_transaction)

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Transfer could not be completed. Please retry using the same Idempotency-Key.",
        )

    except WalletError as exc:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    except HTTPException:
        db.rollback()
        raise

    except Exception:
        db.rollback()
        raise
@router.get(
    "/transactions",
    response_model=WalletTransactionHistoryResponse,
)
def get_wallet_transaction_history_endpoint(
    limit: int = 20,
    offset: int = 0,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return get_wallet_transaction_history(
            db=db,
            user_id=current_user.id,
            limit=limit,
            offset=offset,
        )

    except WalletError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc