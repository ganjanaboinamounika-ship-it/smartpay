from decimal import Decimal, InvalidOperation
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    LedgerAccount,
    LedgerAccountStatus,
    LedgerAccountType,
    LedgerEntry,
    LedgerEntryType,
    LedgerTransactionType,
    User,
    Wallet,
    WalletStatus,
)
from app.services.ledger_service import (
    LedgerValidationError,
    post_ledger_transaction,
)


SYSTEM_FUNDING_ACCOUNT_REFERENCE = "SMARTPAY-SYSTEM-FUNDING"
SYSTEM_SETTLEMENT_ACCOUNT_REFERENCE = "SMARTPAY-SYSTEM-SETTLEMENT"


class WalletError(ValueError):
    """Raised when a wallet operation violates business rules."""


def create_wallet(db: Session, user: User) -> Wallet:
    """Create a wallet and its ledger account for a user."""

    existing_wallet = db.scalar(
        select(Wallet).where(Wallet.user_id == user.id)
    )

    if existing_wallet is not None:
        return existing_wallet

    wallet = Wallet(
        user_id=user.id,
        wallet_reference=f"WALLET-{uuid4().hex[:16].upper()}",
        currency="INR",
        status=WalletStatus.ACTIVE.value,
    )

    db.add(wallet)
    db.flush()

    ledger_account = LedgerAccount(
        wallet_id=wallet.id,
        account_reference=f"ACCOUNT-{uuid4().hex[:16].upper()}",
        account_type=LedgerAccountType.WALLET.value,
        currency="INR",
        status=LedgerAccountStatus.ACTIVE.value,
    )

    db.add(ledger_account)
    db.flush()

    return wallet


def get_user_wallet(db: Session, user_id: int) -> Wallet:
    """Retrieve a user's wallet."""

    wallet = db.scalar(
        select(Wallet).where(Wallet.user_id == user_id)
    )

    if wallet is None:
        raise WalletError("Wallet not found.")

    return wallet


def get_wallet_ledger_account(
    db: Session,
    wallet_id: int,
) -> LedgerAccount:
    """Retrieve the ledger account belonging to a wallet."""

    account = db.scalar(
        select(LedgerAccount).where(
            LedgerAccount.wallet_id == wallet_id,
            LedgerAccount.account_type == LedgerAccountType.WALLET.value,
        )
    )

    if account is None:
        raise WalletError("Wallet ledger account not found.")

    return account


def get_wallet_balance(db: Session, wallet_id: int) -> Decimal:
    """Calculate wallet balance from immutable ledger entries."""

    account = get_wallet_ledger_account(db, wallet_id)

    result = db.execute(
        select(
            func.coalesce(
                func.sum(
                    LedgerEntry.amount
                ).filter(
                    LedgerEntry.entry_type == LedgerEntryType.CREDIT.value
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    LedgerEntry.amount
                ).filter(
                    LedgerEntry.entry_type == LedgerEntryType.DEBIT.value
                ),
                0,
            ),
        ).where(
            LedgerEntry.ledger_account_id == account.id
        )
    ).one()

    total_credits = Decimal(str(result[0]))
    total_debits = Decimal(str(result[1]))

    balance = total_credits - total_debits

    if balance < Decimal("0.00"):
        raise WalletError("Wallet balance cannot be negative.")

    return balance.quantize(Decimal("0.01"))


def get_system_funding_account(db: Session) -> LedgerAccount:
    """Get or create the system funding ledger account."""

    account = db.scalar(
        select(LedgerAccount).where(
            LedgerAccount.account_reference
            == SYSTEM_FUNDING_ACCOUNT_REFERENCE
        )
    )

    if account is None:
        account = LedgerAccount(
            wallet_id=None,
            account_reference=SYSTEM_FUNDING_ACCOUNT_REFERENCE,
            account_type=LedgerAccountType.SYSTEM_FUNDING.value,
            currency="INR",
            status=LedgerAccountStatus.ACTIVE.value,
        )

        try:
            # Use a savepoint so a concurrent duplicate insert does not
            # invalidate the caller's entire database transaction.
            with db.begin_nested():
                db.add(account)
                db.flush()

        except IntegrityError:
            # Another request may have created the account first.
            account = db.scalar(
                select(LedgerAccount).where(
                    LedgerAccount.account_reference
                    == SYSTEM_FUNDING_ACCOUNT_REFERENCE
                )
            )

            if account is None:
                raise WalletError(
                    "System funding account could not be created."
                )

    if account.account_type != LedgerAccountType.SYSTEM_FUNDING.value:
        raise WalletError(
            "System funding account has an invalid account type."
        )

    if account.status != LedgerAccountStatus.ACTIVE.value:
        raise WalletError(
            "System funding account is not active."
        )

    return account


def get_system_settlement_account(db: Session) -> LedgerAccount:
    """Get or safely create the system settlement ledger account."""

    account = db.scalar(
        select(LedgerAccount).where(
            LedgerAccount.account_reference
            == SYSTEM_SETTLEMENT_ACCOUNT_REFERENCE
        )
    )

    if account is None:
        account = LedgerAccount(
            wallet_id=None,
            account_reference=SYSTEM_SETTLEMENT_ACCOUNT_REFERENCE,
            account_type=LedgerAccountType.SYSTEM_SETTLEMENT.value,
            currency="INR",
            status=LedgerAccountStatus.ACTIVE.value,
        )

        try:
            with db.begin_nested():
                db.add(account)
                db.flush()
        except IntegrityError:
            account = db.scalar(
                select(LedgerAccount).where(
                    LedgerAccount.account_reference
                    == SYSTEM_SETTLEMENT_ACCOUNT_REFERENCE
                )
            )

            if account is None:
                raise WalletError(
                    "System settlement account could not be created."
                )

    if account.account_type != LedgerAccountType.SYSTEM_SETTLEMENT.value:
        raise WalletError(
            "System settlement account has an invalid account type."
        )

    if account.status != LedgerAccountStatus.ACTIVE.value:
        raise WalletError(
            "System settlement account is not active."
        )

    return account



def debit_wallet_for_payment(
    db: Session,
    user_id: int,
    amount: Decimal,
    transaction_reference: str,
):
    """Debit a wallet and credit system settlement for a payment.

    The caller controls commit and rollback so the payment and ledger
    transaction can be completed atomically.
    """

    if isinstance(amount, float):
        raise WalletError("Amount must not be a floating-point number.")

    try:
        amount = Decimal(str(amount))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise WalletError("Invalid payment amount.") from exc

    if not amount.is_finite() or amount <= Decimal("0"):
        raise WalletError("Payment amount must be greater than zero.")

    if amount.as_tuple().exponent < -2:
        raise WalletError(
            "Payment amount cannot have more than two decimal places."
        )

    if amount >= Decimal("1000000000000"):
        raise WalletError("Payment amount exceeds the supported limit.")

    if not isinstance(transaction_reference, str):
        raise WalletError("Invalid payment transaction reference.")

    transaction_reference = transaction_reference.strip()

    if not transaction_reference:
        raise WalletError("Payment transaction reference is required.")

    if len(transaction_reference) > 100:
        raise WalletError("Payment transaction reference is too long.")

    wallet = db.scalar(
        select(Wallet)
        .where(Wallet.user_id == user_id)
        .with_for_update()
    )

    if wallet is None:
        raise WalletError("Wallet not found.")

    if wallet.status != WalletStatus.ACTIVE.value:
        raise WalletError("Wallet is not active. Payment is not allowed.")

    wallet_account = get_wallet_ledger_account(db, wallet.id)

    if wallet_account.status != LedgerAccountStatus.ACTIVE.value:
        raise WalletError("Wallet ledger account is not active.")

    if wallet_account.currency != "INR":
        raise WalletError("Only INR wallet payments are supported.")

    available_balance = get_wallet_balance(db, wallet.id)

    if available_balance < amount:
        raise WalletError("Insufficient wallet balance.")

    settlement_account = get_system_settlement_account(db)

    try:
        transaction = post_ledger_transaction(
            db=db,
            transaction_type=LedgerTransactionType.PAYMENT,
            transaction_reference=transaction_reference,
            description="Wallet payment settlement",
            entries=[
                {
                    "ledger_account_id": wallet_account.id,
                    "entry_type": LedgerEntryType.DEBIT,
                    "amount": amount,
                    "currency": "INR",
                },
                {
                    "ledger_account_id": settlement_account.id,
                    "entry_type": LedgerEntryType.CREDIT,
                    "amount": amount,
                    "currency": "INR",
                },
            ],
        )
    except LedgerValidationError as exc:
        raise WalletError(str(exc)) from exc

    return transaction


def top_up_wallet(
    db: Session,
    user_id: int,
    amount: Decimal,
    transaction_reference: str | None = None,
):
    """Credit a customer's wallet through a balanced ledger transaction."""

    if isinstance(amount, float):
        raise WalletError("Amount must not be a floating-point number.")

    try:
        amount = Decimal(str(amount))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise WalletError("Invalid top-up amount.") from exc

    if not amount.is_finite() or amount <= Decimal("0"):
        raise WalletError("Top-up amount must be greater than zero.")

    if amount.as_tuple().exponent < -2:
        raise WalletError(
            "Top-up amount cannot have more than two decimal places."
        )

    if amount >= Decimal("1000000000000"):
        raise WalletError("Top-up amount exceeds the supported limit.")

          # Lock the wallet before checking its status or posting funds.
    wallet = db.scalar(
        select(Wallet)
        .where(Wallet.user_id == user_id)
        .with_for_update()
    )

    if wallet is None:
        raise WalletError("Wallet not found.")
    if wallet.status != WalletStatus.ACTIVE.value:
        raise WalletError("Wallet is not active. Top-up is not allowed.")

    wallet_account = get_wallet_ledger_account(db, wallet.id)

    if wallet_account.status != LedgerAccountStatus.ACTIVE.value:
        raise WalletError("Wallet ledger account is not active.")

    funding_account = get_system_funding_account(db)

    try:
        transaction = post_ledger_transaction(
            db=db,
            transaction_type=LedgerTransactionType.TOPUP,
            transaction_reference=transaction_reference,
            description="Wallet top-up",
            entries=[
                {
                    "ledger_account_id": funding_account.id,
                    "entry_type": LedgerEntryType.DEBIT,
                    "amount": amount,
                    "currency": "INR",
                },
                {
                    "ledger_account_id": wallet_account.id,
                    "entry_type": LedgerEntryType.CREDIT,
                    "amount": amount,
                    "currency": "INR",
                },
            ],
        )
    except LedgerValidationError as exc:
        raise WalletError(str(exc)) from exc

    return transaction

def transfer_wallet(
    db: Session,
    sender_user_id: int,
    receiver_wallet_reference: str,
    amount: Decimal,
    transaction_reference: str | None = None,
):
    """Transfer funds between two wallets using double-entry accounting."""

    if isinstance(amount, float):
        raise WalletError("Amount must not be a floating-point number.")

    try:
        amount = Decimal(str(amount))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise WalletError("Invalid transfer amount.") from exc

    if not amount.is_finite() or amount <= Decimal("0"):
        raise WalletError("Transfer amount must be greater than zero.")

    if amount.as_tuple().exponent < -2:
        raise WalletError(
            "Transfer amount cannot have more than two decimal places."
        )

    if amount >= Decimal("1000000000000"):
        raise WalletError("Transfer amount exceeds the supported limit.")

    if not isinstance(receiver_wallet_reference, str):
        raise WalletError("Invalid receiver wallet reference.")

    receiver_wallet_reference = receiver_wallet_reference.strip()

    if not receiver_wallet_reference:
        raise WalletError("Receiver wallet reference is required.")

    # Find the sender's wallet.
    sender_wallet = get_user_wallet(db, sender_user_id)

    # Find the receiver's wallet.
    receiver_wallet = db.scalar(
        select(Wallet).where(
            Wallet.wallet_reference == receiver_wallet_reference
        )
    )

    if receiver_wallet is None:
        raise WalletError("Receiver wallet not found.")

    if sender_wallet.id == receiver_wallet.id:
        raise WalletError("You cannot transfer money to your own wallet.")

    # Lock both wallets in a consistent order to reduce deadlock risk.
    wallet_ids = sorted([sender_wallet.id, receiver_wallet.id])

    locked_wallets = db.scalars(
        select(Wallet)
        .where(Wallet.id.in_(wallet_ids))
        .order_by(Wallet.id)
        .with_for_update()
    ).all()

    wallets_by_id = {
        wallet.id: wallet for wallet in locked_wallets
    }

    if len(wallets_by_id) != 2:
        raise WalletError("One or more wallets could not be found.")

    sender_wallet = wallets_by_id[sender_wallet.id]
    receiver_wallet = wallets_by_id[receiver_wallet.id]

    if sender_wallet.status != WalletStatus.ACTIVE.value:
        raise WalletError("Sender wallet is not active.")

    if receiver_wallet.status != WalletStatus.ACTIVE.value:
        raise WalletError("Receiver wallet is not active.")

    # Retrieve both ledger accounts.
    sender_account = get_wallet_ledger_account(
        db,
        sender_wallet.id,
    )

    receiver_account = get_wallet_ledger_account(
        db,
        receiver_wallet.id,
    )

    if sender_account.status != LedgerAccountStatus.ACTIVE.value:
        raise WalletError("Sender ledger account is not active.")

    if receiver_account.status != LedgerAccountStatus.ACTIVE.value:
        raise WalletError("Receiver ledger account is not active.")

    if sender_account.currency != receiver_account.currency:
        raise WalletError("Wallet currencies do not match.")

    if sender_account.currency != "INR":
        raise WalletError("Only INR transfers are supported.")

    # Verify available funds after acquiring wallet locks.
    sender_balance = get_wallet_balance(
        db,
        sender_wallet.id,
    )

    if sender_balance < amount:
        raise WalletError("Insufficient wallet balance.")

    # Create one balanced double-entry transaction.
    try:
        transaction = post_ledger_transaction(
            db=db,
            transaction_type=LedgerTransactionType.TRANSFER,
            transaction_reference=transaction_reference,
            description=(
                f"Transfer from {sender_wallet.wallet_reference} "
                f"to {receiver_wallet.wallet_reference}"
            ),
            entries=[
                {
                    "ledger_account_id": sender_account.id,
                    "entry_type": LedgerEntryType.DEBIT,
                    "amount": amount,
                    "currency": "INR",
                },
                {
                    "ledger_account_id": receiver_account.id,
                    "entry_type": LedgerEntryType.CREDIT,
                    "amount": amount,
                    "currency": "INR",
                },
            ],
        )

    except LedgerValidationError as exc:
        raise WalletError(str(exc)) from exc

    updated_sender_balance = get_wallet_balance(
        db,
        sender_wallet.id,
    )

    return (
        transaction,
        sender_wallet,
        receiver_wallet,
        updated_sender_balance,
    )
def get_wallet_transaction_history(
    db: Session,
    user_id: int,
    limit: int = 20,
    offset: int = 0,
):
    """Retrieve paginated transactions belonging to a user's wallet."""

    if not isinstance(limit, int) or isinstance(limit, bool):
        raise WalletError("Limit must be an integer.")

    if not isinstance(offset, int) or isinstance(offset, bool):
        raise WalletError("Offset must be an integer.")

    if limit < 1 or limit > 100:
        raise WalletError("Limit must be between 1 and 100.")

    if offset < 0:
        raise WalletError("Offset cannot be negative.")

    wallet = get_user_wallet(db, user_id)
    account = get_wallet_ledger_account(db, wallet.id)

    base_query = (
        select(LedgerEntry)
        .join(
            LedgerEntry.transaction
        )
        .where(
            LedgerEntry.ledger_account_id == account.id
        )
    )

    total = db.scalar(
        select(func.count())
        .select_from(base_query.subquery())
    )

    entries = db.scalars(
        base_query
        .order_by(
            LedgerEntry.created_at.desc(),
            LedgerEntry.id.desc(),
        )
        .limit(limit)
        .offset(offset)
    ).all()

    items = []

    for entry in entries:
        transaction = entry.transaction

        items.append({
            "transaction_reference": transaction.transaction_reference,
            "transaction_type": transaction.transaction_type,
            "status": transaction.status,
            "amount": entry.amount,
            "currency": entry.currency,
            "direction": entry.entry_type,
            "description": transaction.description,
            "created_at": transaction.created_at,
        })

    return {
        "items": items,
        "total": total or 0,
        "limit": limit,
        "offset": offset,
    }
