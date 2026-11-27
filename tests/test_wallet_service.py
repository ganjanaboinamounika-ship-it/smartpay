from decimal import Decimal
import pytest
from sqlalchemy import select

from app.models import (
    LedgerAccount,
    LedgerEntryType,
    LedgerTransactionType,
    User,
    UserRole,
    Wallet,
    LedgerEntry,
LedgerTransaction,
WalletStatus,
)
from app.services.ledger_service import post_ledger_transaction
from app.services.wallet_service import (
    WalletError,
    create_wallet,
    get_system_funding_account,
    get_user_wallet,
    get_wallet_balance,
    get_wallet_ledger_account,
    top_up_wallet,
    transfer_wallet,
)
def create_test_user(db_session, email):
    user = User(
        email=email,
        password_hash="test-password-hash",
        role=UserRole.CUSTOMER,
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


def test_create_wallet_and_ledger_account(db_session):
    user = create_test_user(db_session, "wallet@example.com")

    wallet = create_wallet(db_session, user)
    db_session.commit()

    assert wallet.user_id == user.id
    assert wallet.currency == "INR"
    assert wallet.status == "ACTIVE"

    account = db_session.scalar(
        select(LedgerAccount).where(
            LedgerAccount.wallet_id == wallet.id
        )
    )

    assert account is not None
    assert account.account_type == "WALLET"
    assert account.currency == "INR"

    existing_wallet = get_user_wallet(db_session, user.id)
    assert existing_wallet.id == wallet.id


def test_wallet_balance_from_ledger_entries(db_session):
    user = create_test_user(db_session, "balance@example.com")

    wallet = create_wallet(db_session, user)
    funding_account = get_system_funding_account(db_session)
    wallet_account = get_wallet_ledger_account(
        db_session,
        wallet.id,
    )

    assert get_wallet_balance(db_session, wallet.id) == Decimal("0.00")

    post_ledger_transaction(
        db=db_session,
        transaction_type=LedgerTransactionType.TOPUP,
        transaction_reference="TEST-WALLET-TOPUP-001",
        entries=[
            {
                "ledger_account_id": funding_account.id,
                "entry_type": LedgerEntryType.DEBIT,
                "amount": Decimal("500.00"),
            },
            {
                "ledger_account_id": wallet_account.id,
                "entry_type": LedgerEntryType.CREDIT,
                "amount": Decimal("500.00"),
            },
        ],
    )

    db_session.commit()

    assert get_wallet_balance(db_session, wallet.id) == Decimal("500.00")

def test_successful_wallet_top_up(db_session):
    user = create_test_user(db_session, "topup@example.com")
    wallet = create_wallet(db_session, user)

    transaction = top_up_wallet(
        db=db_session,
        user_id=user.id,
        amount=Decimal("500.00"),
        transaction_reference="TEST-TOPUP-SERVICE-001",
    )

    db_session.commit()

    assert transaction.transaction_type == "TOPUP"
    assert transaction.status == "POSTED"

    assert get_wallet_balance(db_session, wallet.id) == Decimal("500.00")

    entries = db_session.scalars(
        select(LedgerEntry).where(
            LedgerEntry.ledger_transaction_id == transaction.id
        )
    ).all()

    assert len(entries) == 2

    entry_types = {
        entry.entry_type: entry.amount
        for entry in entries
    }

    assert entry_types["DEBIT"] == Decimal("500.00")
    assert entry_types["CREDIT"] == Decimal("500.00")


def test_wallet_top_up_rejects_invalid_amounts(db_session):
    from app.services.wallet_service import WalletError

    user = create_test_user(db_session, "invalid-topup@example.com")
    create_wallet(db_session, user)

    invalid_amounts = [
        Decimal("0"),
        Decimal("-100"),
        Decimal("10.999"),
        Decimal("1000000000000"),
    ]

    for amount in invalid_amounts:
        with pytest.raises(WalletError):
            top_up_wallet(
                db=db_session,
                user_id=user.id,
                amount=amount,
            )


def test_frozen_wallet_rejects_top_up(db_session):
    from app.services.wallet_service import WalletError

    user = create_test_user(db_session, "frozen-topup@example.com")
    wallet = create_wallet(db_session, user)

    wallet.status = WalletStatus.FROZEN.value
    db_session.flush()

    with pytest.raises(WalletError, match="Wallet is not active"):
        top_up_wallet(
            db=db_session,
            user_id=user.id,
            amount=Decimal("500.00"),
        )

def test_successful_wallet_transfer(db_session):
    sender = create_test_user(db_session, "sender@example.com")
    receiver = create_test_user(db_session, "receiver@example.com")

    create_wallet(db_session, sender)
    receiver_wallet = create_wallet(db_session, receiver)

    top_up_wallet(
        db=db_session,
        user_id=sender.id,
        amount=Decimal("500.00"),
        transaction_reference="TEST-TRANSFER-FUND-001",
    )

    transaction, sender_wallet, receiver_wallet, sender_balance = (
        transfer_wallet(
            db=db_session,
            sender_user_id=sender.id,
            receiver_wallet_reference=receiver_wallet.wallet_reference,
            amount=Decimal("150.00"),
            transaction_reference="TEST-TRANSFER-001",
        )
    )

    db_session.commit()

    assert transaction.transaction_type == "TRANSFER"
    assert transaction.status == "POSTED"
    assert sender_balance == Decimal("350.00")

    assert get_wallet_balance(db_session, sender_wallet.id) == Decimal("350.00")
    assert get_wallet_balance(db_session, receiver_wallet.id) == Decimal("150.00")

    entries = db_session.scalars(
        select(LedgerEntry).where(
            LedgerEntry.ledger_transaction_id == transaction.id
        )
    ).all()

    assert len(entries) == 2

    debit = next(entry for entry in entries if entry.entry_type == "DEBIT")
    credit = next(entry for entry in entries if entry.entry_type == "CREDIT")

    assert debit.amount == Decimal("150.00")
    assert credit.amount == Decimal("150.00")


def test_wallet_transfer_rejects_insufficient_balance(db_session):
    sender = create_test_user(db_session, "poor-sender@example.com")
    receiver = create_test_user(db_session, "poor-receiver@example.com")

    create_wallet(db_session, sender)
    receiver_wallet = create_wallet(db_session, receiver)

    with pytest.raises(WalletError, match="Insufficient wallet balance"):
        transfer_wallet(
            db=db_session,
            sender_user_id=sender.id,
            receiver_wallet_reference=receiver_wallet.wallet_reference,
            amount=Decimal("100.00"),
        )


def test_wallet_transfer_rejects_unknown_receiver(db_session):
    sender = create_test_user(db_session, "unknown-sender@example.com")
    create_wallet(db_session, sender)

    with pytest.raises(WalletError, match="Receiver wallet not found"):
        transfer_wallet(
            db=db_session,
            sender_user_id=sender.id,
            receiver_wallet_reference="UNKNOWN-WALLET-12345",
            amount=Decimal("100.00"),
        )


def test_wallet_transfer_rejects_self_transfer(db_session):
    sender = create_test_user(db_session, "self-transfer@example.com")
    sender_wallet = create_wallet(db_session, sender)

    with pytest.raises(WalletError, match="cannot transfer money to your own wallet"):
        transfer_wallet(
            db=db_session,
            sender_user_id=sender.id,
            receiver_wallet_reference=sender_wallet.wallet_reference,
            amount=Decimal("100.00"),
        )


def test_frozen_sender_wallet_rejects_transfer(db_session):
    sender = create_test_user(db_session, "frozen-sender@example.com")
    receiver = create_test_user(db_session, "active-receiver@example.com")

    sender_wallet = create_wallet(db_session, sender)
    receiver_wallet = create_wallet(db_session, receiver)

    top_up_wallet(
        db=db_session,
        user_id=sender.id,
        amount=Decimal("500.00"),
    )

    sender_wallet.status = WalletStatus.FROZEN.value
    db_session.flush()

    with pytest.raises(WalletError, match="Sender wallet is not active"):
        transfer_wallet(
            db=db_session,
            sender_user_id=sender.id,
            receiver_wallet_reference=receiver_wallet.wallet_reference,
            amount=Decimal("100.00"),
        )


def test_frozen_receiver_wallet_rejects_transfer(db_session):
    sender = create_test_user(db_session, "active-sender@example.com")
    receiver = create_test_user(db_session, "frozen-receiver@example.com")

    create_wallet(db_session, sender)
    receiver_wallet = create_wallet(db_session, receiver)

    top_up_wallet(
        db=db_session,
        user_id=sender.id,
        amount=Decimal("500.00"),
    )

    receiver_wallet.status = WalletStatus.FROZEN.value
    db_session.flush()

    with pytest.raises(WalletError, match="Receiver wallet is not active"):
        transfer_wallet(
            db=db_session,
            sender_user_id=sender.id,
            receiver_wallet_reference=receiver_wallet.wallet_reference,
            amount=Decimal("100.00"),
        )