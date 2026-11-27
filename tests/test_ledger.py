
from decimal import Decimal

import pytest

from app.models import (
    User,
    Wallet,
    WalletStatus,
    LedgerAccount,
    LedgerAccountType,
    LedgerAccountStatus,
    LedgerTransaction,
    LedgerTransactionType,
    LedgerTransactionStatus,
    LedgerEntry,
    LedgerEntryType,
)
from app.services.ledger_service import (
    LedgerValidationError,
    post_ledger_transaction,
)


def create_test_accounts(db):
    """Create one customer wallet account and one system account."""

    user = User(
        email="ledgeruser@example.com",
        password_hash="test-password-hash",
    )
    db.add(user)
    db.flush()

    wallet = Wallet(
        user_id=user.id,
        wallet_reference="WALLET-TEST-001",
        currency="INR",
        status=WalletStatus.ACTIVE.value,
    )
    db.add(wallet)
    db.flush()

    wallet_account = LedgerAccount(
        wallet_id=wallet.id,
        account_reference="ACCOUNT-WALLET-001",
        account_type=LedgerAccountType.WALLET.value,
        currency="INR",
        status=LedgerAccountStatus.ACTIVE.value,
    )

    funding_account = LedgerAccount(
        wallet_id=None,
        account_reference="ACCOUNT-FUNDING-001",
        account_type=LedgerAccountType.SYSTEM_FUNDING.value,
        currency="INR",
        status=LedgerAccountStatus.ACTIVE.value,
    )

    db.add_all([wallet_account, funding_account])
    db.flush()

    return wallet_account, funding_account


def valid_entries(wallet_account, funding_account):
    return [
        {
            "ledger_account_id": funding_account.id,
            "entry_type": LedgerEntryType.DEBIT.value,
            "amount": Decimal("500.00"),
            "currency": "INR",
        },
        {
            "ledger_account_id": wallet_account.id,
            "entry_type": LedgerEntryType.CREDIT.value,
            "amount": Decimal("500.00"),
            "currency": "INR",
        },
    ]


def test_balanced_transaction_posts_successfully(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)

    transaction = post_ledger_transaction(
        db=db_session,
        transaction_type=LedgerTransactionType.TOPUP,
        transaction_reference="LEDGER-TEST-001",
        entries=valid_entries(wallet_account, funding_account),
    )

    assert transaction.id is not None
    assert transaction.status == "POSTED"
    assert transaction.transaction_type == "TOPUP"

    entries = (
        db_session.query(LedgerEntry)
        .filter_by(ledger_transaction_id=transaction.id)
        .all()
    )

    assert len(entries) == 2

    debit_total = sum(
        entry.amount for entry in entries
        if entry.entry_type == "DEBIT"
    )
    credit_total = sum(
        entry.amount for entry in entries
        if entry.entry_type == "CREDIT"
    )

    assert debit_total == Decimal("500.00")
    assert credit_total == Decimal("500.00")
    assert debit_total == credit_total


def test_unbalanced_transaction_is_rejected(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)

    entries = valid_entries(wallet_account, funding_account)
    entries[1]["amount"] = Decimal("400.00")

    with pytest.raises(LedgerValidationError, match="must equal"):
        post_ledger_transaction(
            db_session,
            LedgerTransactionType.TOPUP,
            entries,
        )

    assert db_session.query(LedgerTransaction).count() == 0
    assert db_session.query(LedgerEntry).count() == 0


def test_transaction_requires_at_least_two_entries(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)

    entries = valid_entries(wallet_account, funding_account)[:1]

    with pytest.raises(LedgerValidationError, match="at least two"):
        post_ledger_transaction(
            db_session,
            LedgerTransactionType.TOPUP,
            entries,
        )

    assert db_session.query(LedgerTransaction).count() == 0


@pytest.mark.parametrize(
    "amount",
    [
        Decimal("0.00"),
        Decimal("-10.00"),
        10.25,
        Decimal("10.001"),
    ],
)
def test_invalid_amounts_are_rejected(
    db_session,
    amount,
):
    wallet_account, funding_account = create_test_accounts(db_session)

    entries = valid_entries(wallet_account, funding_account)
    entries[0]["amount"] = amount

    with pytest.raises(LedgerValidationError):
        post_ledger_transaction(
            db_session,
            LedgerTransactionType.TOPUP,
            entries,
        )

    assert db_session.query(LedgerTransaction).count() == 0


def test_missing_account_is_rejected(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)

    entries = valid_entries(wallet_account, funding_account)
    entries[0]["ledger_account_id"] = 99999

    with pytest.raises(LedgerValidationError, match="do not exist"):
        post_ledger_transaction(
            db_session,
            LedgerTransactionType.TOPUP,
            entries,
        )

    assert db_session.query(LedgerTransaction).count() == 0


def test_closed_account_is_rejected(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)

    funding_account.status = LedgerAccountStatus.CLOSED.value
    db_session.flush()

    with pytest.raises(LedgerValidationError, match="not active"):
        post_ledger_transaction(
            db_session,
            LedgerTransactionType.TOPUP,
            valid_entries(wallet_account, funding_account),
        )

    assert db_session.query(LedgerTransaction).count() == 0


def test_duplicate_transaction_reference_is_rejected(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)

    entries = valid_entries(wallet_account, funding_account)

    post_ledger_transaction(
        db_session,
        LedgerTransactionType.TOPUP,
        entries,
        transaction_reference="LEDGER-DUPLICATE-001",
    )

    with pytest.raises(LedgerValidationError, match="already exists"):
        post_ledger_transaction(
            db_session,
            LedgerTransactionType.TOPUP,
            entries,
            transaction_reference="LEDGER-DUPLICATE-001",
        )

    assert db_session.query(LedgerTransaction).count() == 1
    assert db_session.query(LedgerEntry).count() == 2


def test_non_inr_currency_is_rejected(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)

    entries = valid_entries(wallet_account, funding_account)
    entries[0]["currency"] = "USD"

    with pytest.raises(LedgerValidationError, match="Only INR"):
        post_ledger_transaction(
            db_session,
            LedgerTransactionType.TOPUP,
            entries,
        )

    assert db_session.query(LedgerTransaction).count() == 0


def test_posted_ledger_entry_cannot_be_modified(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)

    transaction = post_ledger_transaction(
        db_session,
        LedgerTransactionType.TOPUP,
        valid_entries(wallet_account, funding_account),
    )

    entry = (
        db_session.query(LedgerEntry)
        .filter_by(ledger_transaction_id=transaction.id)
        .first()
    )

    entry.amount = Decimal("999.00")

    with pytest.raises(ValueError, match="immutable"):
        db_session.flush()

    db_session.rollback()


def test_posted_ledger_entry_cannot_be_deleted(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)

    transaction = post_ledger_transaction(
        db_session,
        LedgerTransactionType.TOPUP,
        valid_entries(wallet_account, funding_account),
    )

    entry = (
        db_session.query(LedgerEntry)
        .filter_by(ledger_transaction_id=transaction.id)
        .first()
    )

    db_session.delete(entry)

    with pytest.raises(ValueError, match="immutable"):
        db_session.flush()

    db_session.rollback()


def test_posted_ledger_transaction_cannot_be_modified(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)

    transaction = post_ledger_transaction(
        db_session,
        LedgerTransactionType.TOPUP,
        valid_entries(wallet_account, funding_account),
    )

    transaction.description = "Modified transaction"

    with pytest.raises(ValueError, match="cannot be modified"):
        db_session.flush()

    db_session.rollback()


def test_posted_ledger_transaction_cannot_be_deleted(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)

    transaction = post_ledger_transaction(
        db_session,
        LedgerTransactionType.TOPUP,
        valid_entries(wallet_account, funding_account),
    )

    db_session.delete(transaction)

    with pytest.raises(ValueError, match="cannot be deleted"):
        db_session.flush()

    db_session.rollback()

def test_ledger_transaction_rollback_removes_all_records(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)

    transaction = post_ledger_transaction(
        db_session,
        LedgerTransactionType.TOPUP,
        valid_entries(wallet_account, funding_account),
        transaction_reference="LEDGER-ROLLBACK-001",
    )

    transaction_id = transaction.id

    assert db_session.query(LedgerTransaction).count() == 1
    assert db_session.query(LedgerEntry).count() == 2

    db_session.rollback()

    assert (
        db_session.query(LedgerTransaction)
        .filter_by(id=transaction_id)
        .count()
        == 0
    )

    assert db_session.query(LedgerEntry).count() == 0

def test_invalid_transaction_type_is_rejected(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)

    with pytest.raises(
        LedgerValidationError,
        match="Invalid ledger transaction type",
    ):
        post_ledger_transaction(
            db=db_session,
            transaction_type="INVALID_TYPE",
            entries=valid_entries(wallet_account, funding_account),
        )

    assert db_session.query(LedgerTransaction).count() == 0
    assert db_session.query(LedgerEntry).count() == 0

def test_invalid_ledger_entry_type_is_rejected(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)

    entries = valid_entries(wallet_account, funding_account)
    entries[0]["entry_type"] = "INVALID_ENTRY"

    with pytest.raises(
        LedgerValidationError,
        match="Entry type must be DEBIT or CREDIT",
    ):
        post_ledger_transaction(
            db_session,
            LedgerTransactionType.TOPUP,
            entries,
        )

    assert db_session.query(LedgerTransaction).count() == 0
    assert db_session.query(LedgerEntry).count() == 0
def test_empty_transaction_reference_is_rejected(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)

    with pytest.raises(
        LedgerValidationError,
        match="Transaction reference cannot be empty",
    ):
        post_ledger_transaction(
            db=db_session,
            transaction_type=LedgerTransactionType.TOPUP,
            entries=valid_entries(wallet_account, funding_account),
            transaction_reference="   ",
        )

    assert db_session.query(LedgerTransaction).count() == 0
    assert db_session.query(LedgerEntry).count() == 0

def test_transaction_reference_over_100_characters_is_rejected(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)

    with pytest.raises(
        LedgerValidationError,
        match="cannot exceed 100 characters",
    ):
        post_ledger_transaction(
            db=db_session,
            transaction_type=LedgerTransactionType.TOPUP,
            entries=valid_entries(wallet_account, funding_account),
            transaction_reference="A" * 101,
        )

    assert db_session.query(LedgerTransaction).count() == 0
    assert db_session.query(LedgerEntry).count() == 0

def test_transaction_reference_is_generated_automatically(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)

    transaction = post_ledger_transaction(
        db=db_session,
        transaction_type=LedgerTransactionType.TOPUP,
        entries=valid_entries(wallet_account, funding_account),
    )

    assert transaction.transaction_reference.startswith("LEDGER-")
    assert len(transaction.transaction_reference) == 23
    assert transaction.status == "POSTED"
def test_non_string_transaction_reference_is_rejected(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)

    with pytest.raises(
        LedgerValidationError,
        match="Transaction reference must be a string",
    ):
        post_ledger_transaction(
            db=db_session,
            transaction_type=LedgerTransactionType.TOPUP,
            entries=valid_entries(wallet_account, funding_account),
            transaction_reference=123,
        )

    assert db_session.query(LedgerTransaction).count() == 0
    assert db_session.query(LedgerEntry).count() == 0

def test_debit_only_transaction_is_rejected(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)
    entries = valid_entries(wallet_account, funding_account)
    entries[1]["entry_type"] = LedgerEntryType.DEBIT.value

    with pytest.raises(
        LedgerValidationError,
        match="at least one debit and one credit",
    ):
        post_ledger_transaction(
            db_session,
            LedgerTransactionType.TOPUP,
            entries,
        )

    assert db_session.query(LedgerTransaction).count() == 0
    assert db_session.query(LedgerEntry).count() == 0


def test_credit_only_transaction_is_rejected(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)
    entries = valid_entries(wallet_account, funding_account)
    entries[0]["entry_type"] = LedgerEntryType.CREDIT.value

    with pytest.raises(
        LedgerValidationError,
        match="at least one debit and one credit",
    ):
        post_ledger_transaction(
            db_session,
            LedgerTransactionType.TOPUP,
            entries,
        )

    assert db_session.query(LedgerTransaction).count() == 0
    assert db_session.query(LedgerEntry).count() == 0


@pytest.mark.parametrize(
    "amount",
    [
        Decimal("NaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
    ],
)
def test_non_finite_amounts_are_rejected(db_session, amount):
    wallet_account, funding_account = create_test_accounts(db_session)
    entries = valid_entries(wallet_account, funding_account)
    entries[0]["amount"] = amount

    with pytest.raises(LedgerValidationError, match="must be positive"):
        post_ledger_transaction(
            db_session,
            LedgerTransactionType.TOPUP,
            entries,
        )

    assert db_session.query(LedgerTransaction).count() == 0
    assert db_session.query(LedgerEntry).count() == 0


def test_amount_at_or_above_supported_limit_is_rejected(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)
    entries = valid_entries(wallet_account, funding_account)
    entries[0]["amount"] = Decimal("1000000000000")

    with pytest.raises(
        LedgerValidationError,
        match="exceeds the supported limit",
    ):
        post_ledger_transaction(
            db_session,
            LedgerTransactionType.TOPUP,
            entries,
        )

    assert db_session.query(LedgerTransaction).count() == 0
    assert db_session.query(LedgerEntry).count() == 0


def test_boolean_ledger_account_id_is_rejected(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)
    entries = valid_entries(wallet_account, funding_account)
    entries[0]["ledger_account_id"] = True

    with pytest.raises(
        LedgerValidationError,
        match="valid ledger account ID",
    ):
        post_ledger_transaction(
            db_session,
            LedgerTransactionType.TOPUP,
            entries,
        )

    assert db_session.query(LedgerTransaction).count() == 0
    assert db_session.query(LedgerEntry).count() == 0


def test_non_dictionary_ledger_entry_is_rejected(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)
    entries = valid_entries(wallet_account, funding_account)
    entries[0] = "invalid"

    with pytest.raises(
        LedgerValidationError,
        match="must be a dictionary",
    ):
        post_ledger_transaction(
            db_session,
            LedgerTransactionType.TOPUP,
            entries,
        )

    assert db_session.query(LedgerTransaction).count() == 0
    assert db_session.query(LedgerEntry).count() == 0



def test_reversed_ledger_transaction_cannot_be_modified(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)

    transaction = post_ledger_transaction(
        db_session,
        LedgerTransactionType.TOPUP,
        valid_entries(wallet_account, funding_account),
    )

    # Simulate a transaction already marked REVERSED in the database.
    db_session.connection().exec_driver_sql(
        "UPDATE ledger_transactions SET status = 'REVERSED' WHERE id = ?",
        (transaction.id,),
    )
    db_session.expire(transaction)

    transaction.description = "Modified reversed transaction"

    with pytest.raises(ValueError, match="cannot be modified"):
        db_session.flush()

    db_session.rollback()


def test_reversed_ledger_transaction_cannot_be_deleted(db_session):
    wallet_account, funding_account = create_test_accounts(db_session)

    transaction = post_ledger_transaction(
        db_session,
        LedgerTransactionType.TOPUP,
        valid_entries(wallet_account, funding_account),
    )

    # Simulate a transaction already marked REVERSED in the database.
    db_session.connection().exec_driver_sql(
        "UPDATE ledger_transactions SET status = 'REVERSED' WHERE id = ?",
        (transaction.id,),
    )
    db_session.expire(transaction)

    db_session.delete(transaction)

    with pytest.raises(ValueError, match="cannot be deleted"):
        db_session.flush()

    db_session.rollback()
