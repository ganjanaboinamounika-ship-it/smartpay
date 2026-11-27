
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models import (
    LedgerAccount,
    LedgerAccountStatus,
    LedgerEntry,
    LedgerEntryType,
    LedgerTransaction,
    LedgerTransactionStatus,
    LedgerTransactionType,
)


class LedgerValidationError(ValueError):
    """Raised when a ledger transaction violates accounting rules."""


def post_ledger_transaction(
    db: Session,
    transaction_type: LedgerTransactionType,
    entries: list[dict],
    transaction_reference: str | None = None,
    description: str | None = None,
) -> LedgerTransaction:
    """
    Validate and create a balanced double-entry ledger transaction.

    The caller controls commit and rollback. This function only
    flushes validated records to the current database transaction.
    """

    if isinstance(transaction_type, str):
        try:
            transaction_type = LedgerTransactionType(transaction_type)
        except ValueError as exc:
            raise LedgerValidationError(
                "Invalid ledger transaction type."
            ) from exc

    if not isinstance(transaction_type, LedgerTransactionType):
        raise LedgerValidationError("Invalid ledger transaction type.")

    if transaction_reference is None:
        transaction_reference = f"LEDGER-{uuid4().hex[:16].upper()}"

    if not isinstance(transaction_reference, str):
        raise LedgerValidationError(
            "Transaction reference must be a string."
        )

    transaction_reference = transaction_reference.strip()

    if not transaction_reference:
        raise LedgerValidationError(
            "Transaction reference cannot be empty."
        )

    if len(transaction_reference) > 100:
        raise LedgerValidationError(
            "Transaction reference cannot exceed 100 characters."
        )

    if db.query(LedgerTransaction).filter_by(
        transaction_reference=transaction_reference
    ).first():
        raise LedgerValidationError(
            "Transaction reference already exists."
        )

    if not isinstance(entries, list) or len(entries) < 2:
        raise LedgerValidationError(
            "A ledger transaction requires at least two entries."
        )

    normalized_entries = []
    total_debit = Decimal("0.00")
    total_credit = Decimal("0.00")
    account_ids = set()

    for entry in entries:
        if not isinstance(entry, dict):
            raise LedgerValidationError(
                "Each ledger entry must be a dictionary."
            )

        account_id = entry.get("ledger_account_id")
        entry_type = entry.get("entry_type")
        raw_amount = entry.get("amount")
        currency = entry.get("currency", "INR")

        if isinstance(entry_type, str):
            try:
                entry_type = LedgerEntryType(entry_type.upper())
            except ValueError as exc:
                raise LedgerValidationError(
                    "Entry type must be DEBIT or CREDIT."
                ) from exc

        if not isinstance(entry_type, LedgerEntryType):
            raise LedgerValidationError(
                "Entry type must be DEBIT or CREDIT."
            )

        if not isinstance(account_id, int) or isinstance(account_id, bool):
            raise LedgerValidationError(
                "A valid ledger account ID is required."
            )

        if not isinstance(currency, str) or currency.upper() != "INR":
            raise LedgerValidationError(
                "Only INR ledger entries are supported."
            )

        try:
            if isinstance(raw_amount, float):
                raise LedgerValidationError(
                    "Amounts must not be supplied as floating-point numbers."
                )

            amount = Decimal(str(raw_amount))

        except (InvalidOperation, TypeError, ValueError) as exc:
            if isinstance(exc, LedgerValidationError):
                raise

            raise LedgerValidationError(
                "Invalid ledger entry amount."
            ) from exc

        if not amount.is_finite() or amount <= Decimal("0"):
            raise LedgerValidationError(
                "Ledger entry amounts must be positive."
            )

        if amount.as_tuple().exponent < -2:
            raise LedgerValidationError(
                "Ledger amounts cannot have more than two decimal places."
            )

        if amount >= Decimal("1000000000000"):
            raise LedgerValidationError(
                "Ledger entry amount exceeds the supported limit."
            )

        normalized_entries.append(
            {
                "ledger_account_id": account_id,
                "entry_type": entry_type,
                "amount": amount,
                "currency": "INR",
            }
        )

        if entry_type == LedgerEntryType.DEBIT:
            total_debit += amount
        else:
            total_credit += amount

        account_ids.add(account_id)

    if total_debit <= 0 or total_credit <= 0:
        raise LedgerValidationError(
            "A transaction must contain at least one debit and one credit."
        )

    if total_debit != total_credit:
        raise LedgerValidationError(
            "Total debits must equal total credits."
        )

    accounts = (
        db.query(LedgerAccount)
        .filter(LedgerAccount.id.in_(account_ids))
        .all()
    )

    accounts_by_id = {account.id: account for account in accounts}

    if len(accounts_by_id) != len(account_ids):
        raise LedgerValidationError(
            "One or more ledger accounts do not exist."
        )

    for account_id in account_ids:
        account = accounts_by_id[account_id]

        if account.status != LedgerAccountStatus.ACTIVE.value:
            raise LedgerValidationError(
                f"Ledger account {account_id} is not active."
            )

        if account.currency != "INR":
            raise LedgerValidationError(
                f"Ledger account {account_id} has an unsupported currency."
            )

    transaction = LedgerTransaction(
        transaction_reference=transaction_reference,
        transaction_type=transaction_type.value,
        status=LedgerTransactionStatus.PENDING.value,
        description=description,
    )

    db.add(transaction)
    db.flush()

    ledger_entries = [
        LedgerEntry(
            ledger_transaction_id=transaction.id,
            ledger_account_id=entry["ledger_account_id"],
            entry_type=entry["entry_type"].value,
            amount=entry["amount"],
            currency=entry["currency"],
        )
        for entry in normalized_entries
    ]

            # Insert entries while the transaction is still PENDING.
    db.add_all(ledger_entries)
    db.flush()

    # Mark the transaction as POSTED only after all entries exist.
    transaction.status = LedgerTransactionStatus.POSTED.value
    db.flush()

    return transaction
