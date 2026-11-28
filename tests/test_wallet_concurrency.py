
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Event
from time import monotonic, sleep
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from app.models import (
    LedgerAccount,
    LedgerAccountStatus,
    LedgerAccountType,
    User,
    UserRole,
    Wallet,
    WalletStatus,
)
from app.services.wallet_service import WalletError, top_up_wallet


def test_top_up_waits_for_wallet_lock_and_rechecks_status(postgres_engine):
    SessionLocal = sessionmaker(
        bind=postgres_engine,
        autoflush=False,
        autocommit=False,
    )

    unique_id = uuid4().hex
    user_id = wallet_id = account_id = None

    try:
        with SessionLocal() as setup_db:
            user = User(
                email=f"concurrency-{unique_id}@example.com",
                password_hash="test-password-hash",
                role=UserRole.CUSTOMER,
                is_active=True,
            )
            setup_db.add(user)
            setup_db.flush()

            wallet = Wallet(
                user_id=user.id,
                wallet_reference=f"WALLET-{unique_id[:16].upper()}",
                currency="INR",
                status=WalletStatus.ACTIVE.value,
            )
            setup_db.add(wallet)
            setup_db.flush()

            account = LedgerAccount(
                wallet_id=wallet.id,
                account_reference=f"ACCOUNT-{unique_id[:16].upper()}",
                account_type=LedgerAccountType.WALLET.value,
                currency="INR",
                status=LedgerAccountStatus.ACTIVE.value,
            )
            setup_db.add(account)
            setup_db.commit()

            user_id = user.id
            wallet_id = wallet.id
            account_id = account.id

        worker_started = Event()
        worker_info = {}

        def attempt_top_up():
            with SessionLocal() as worker_db:
                worker_info["pid"] = worker_db.execute(
                    text("SELECT pg_backend_pid()")
                ).scalar_one()
                worker_started.set()

                try:
                    top_up_wallet(
                        db=worker_db,
                        user_id=user_id,
                        amount=Decimal("100.00"),
                        transaction_reference=f"CONCURRENCY-{unique_id}",
                    )
                    worker_db.commit()
                    return "POSTED"
                except WalletError:
                    worker_db.rollback()
                    return "REJECTED"

        with ThreadPoolExecutor(max_workers=1) as executor:
            with SessionLocal() as locking_db:
                with locking_db.begin():
                    wallet_row = locking_db.scalar(
                        select(Wallet)
                        .where(Wallet.id == wallet_id)
                        .with_for_update()
                    )
                    assert wallet_row is not None

                    locking_pid = locking_db.execute(
                        text("SELECT pg_backend_pid()")
                    ).scalar_one()

                    future = executor.submit(attempt_top_up)
                    assert worker_started.wait(timeout=5)

                    worker_pid = worker_info["pid"]
                    deadline = monotonic() + 10
                    blocked = False

                    while monotonic() < deadline:
                        with postgres_engine.connect() as monitor:
                            blocked = monitor.execute(
                                text(
                                    """
                                    SELECT
                                        :locking_pid = ANY(
                                            pg_blocking_pids(:worker_pid)
                                        )
                                    """
                                ),
                                {
                                    "locking_pid": locking_pid,
                                    "worker_pid": worker_pid,
                                },
                            ).scalar_one()

                        if blocked:
                            break

                        sleep(0.05)

                    assert blocked, (
                        "PostgreSQL did not report the worker waiting "
                        "for the wallet lock."
                    )

                    wallet_row.status = WalletStatus.FROZEN.value

            # The wallet lock is released after the transaction commits.
            result = future.result(timeout=10)

        assert result == "REJECTED"

    finally:
        if user_id is not None:
            with postgres_engine.begin() as connection:
                transaction_ids = connection.execute(
                    text(
                        """
                        SELECT DISTINCT ledger_transaction_id
                        FROM ledger_entries
                        WHERE ledger_account_id = :account_id
                        """
                    ),
                    {"account_id": account_id},
                ).scalars().all()

                for transaction_id in transaction_ids:
                    connection.execute(
                        text(
                            """
                            DELETE FROM ledger_entries
                            WHERE ledger_transaction_id = :transaction_id
                            """
                        ),
                        {"transaction_id": transaction_id},
                    )
                    connection.execute(
                        text(
                            """
                            DELETE FROM ledger_transactions
                            WHERE id = :transaction_id
                            """
                        ),
                        {"transaction_id": transaction_id},
                    )

                connection.execute(
                    text(
                        "DELETE FROM ledger_accounts WHERE id = :account_id"
                    ),
                    {"account_id": account_id},
                )
                connection.execute(
                    text("DELETE FROM wallets WHERE id = :wallet_id"),
                    {"wallet_id": wallet_id},
                )
                connection.execute(
                    text("DELETE FROM users WHERE id = :user_id"),
                    {"user_id": user_id},
                )

def test_concurrent_wallet_payment_verification_debits_once(
    postgres_engine,
    monkeypatch,
):
    from threading import Lock
    from types import SimpleNamespace

    from app.models.ledger_entry import LedgerEntry
    from app.models.ledger_transaction import LedgerTransaction
    from app.models.payment import Payment, PaymentMethod, PaymentStatus
    from app.services import payment_verification_service as verification_service
    from app.services.wallet_service import get_wallet_balance

    SessionLocal = sessionmaker(
        bind=postgres_engine,
        autoflush=False,
        autocommit=False,
    )

    unique_id = uuid4().hex
    transaction_reference = f"CONCURRENT-PAYMENT-{unique_id}"
    payment_id = user_id = wallet_id = account_id = None

    try:
        # Create and fund a customer wallet, then create a pending payment.
        with SessionLocal() as setup_db:
            user = User(
                email=f"payment-concurrency-{unique_id}@example.com",
                password_hash="test-password-hash",
                role=UserRole.CUSTOMER,
                is_active=True,
            )
            setup_db.add(user)
            setup_db.flush()

            wallet = Wallet(
                user_id=user.id,
                wallet_reference=f"WALLET-{unique_id[:16].upper()}",
                currency="INR",
                status=WalletStatus.ACTIVE.value,
            )
            setup_db.add(wallet)
            setup_db.flush()

            account = LedgerAccount(
                wallet_id=wallet.id,
                account_reference=f"ACCOUNT-{unique_id[:16].upper()}",
                account_type=LedgerAccountType.WALLET.value,
                currency="INR",
                status=LedgerAccountStatus.ACTIVE.value,
            )
            setup_db.add(account)
            setup_db.flush()

            top_up_wallet(
                db=setup_db,
                user_id=user.id,
                amount=Decimal("500.00"),
                transaction_reference=f"FUND-{unique_id}",
            )

            payment = Payment(
                transaction_id=transaction_reference,
                user_id=user.id,
                amount=Decimal("100.00"),
                currency="INR",
                payment_method=PaymentMethod.WALLET.value,
                status=PaymentStatus.PENDING.value,
            )
            setup_db.add(payment)
            setup_db.commit()

            user_id = user.id
            wallet_id = wallet.id
            account_id = account.id
            payment_id = payment.id

        # Keep fraud scoring deterministic and prevent external task dispatch.
        monkeypatch.setattr(
            verification_service,
            "record_transaction_and_count",
            lambda **kwargs: 1,
        )
        monkeypatch.setattr(
            verification_service,
            "evaluate_payment",
            lambda **kwargs: SimpleNamespace(
                total_score=0,
                risk_level="LOW",
            ),
        )
        monkeypatch.setattr(
            verification_service,
            "dispatch_webhook_deliveries",
            lambda deliveries: None,
        )

        first_debit_paused = Event()
        release_first_debit = Event()
        second_worker_started = Event()
        first_call_lock = Lock()
        worker_info = {}
        first_call = True

        original_debit = verification_service.debit_wallet_for_payment

        # Pause the first request after it has locked the payment row.
        def pause_first_debit(*args, **kwargs):
            nonlocal first_call

            with first_call_lock:
                should_pause = first_call
                if first_call:
                    first_call = False

            if should_pause:
                first_debit_paused.set()
                if not release_first_debit.wait(timeout=15):
                    raise RuntimeError("Timed out waiting to release first debit.")

            return original_debit(*args, **kwargs)

        monkeypatch.setattr(
            verification_service,
            "debit_wallet_for_payment",
            pause_first_debit,
        )

        def verify_in_worker(worker_name):
            with SessionLocal() as worker_db:
                worker_info[worker_name] = worker_db.execute(
                    text("SELECT pg_backend_pid()")
                ).scalar_one()

                if worker_name == "second":
                    second_worker_started.set()

                try:
                    worker_payment = worker_db.get(Payment, payment_id)
                    assert worker_payment is not None

                    result = verification_service.verify_payment(
                        db=worker_db,
                        payment=worker_payment,
                    )

                    return result.status

                except Exception:
                    worker_db.rollback()
                    raise

        with ThreadPoolExecutor(max_workers=2) as executor:
            first_future = executor.submit(verify_in_worker, "first")

            try:
                assert first_debit_paused.wait(timeout=10), (
                    "The first worker did not reach the wallet debit."
                )

                second_future = executor.submit(
                    verify_in_worker,
                    "second",
                )

                assert second_worker_started.wait(timeout=5), (
                    "The second worker did not start."
                )

                first_pid = worker_info["first"]
                second_pid = worker_info["second"]

                # Prove that PostgreSQL is blocking the second worker
                # behind the first worker's payment-row lock.
                deadline = monotonic() + 10
                blocked = False

                while monotonic() < deadline:
                    with postgres_engine.connect() as monitor:
                        blocked = monitor.execute(
                            text(
                                """
                                SELECT
                                    :first_pid = ANY(
                                        pg_blocking_pids(:second_pid)
                                    )
                                """
                            ),
                            {
                                "first_pid": first_pid,
                                "second_pid": second_pid,
                            },
                        ).scalar_one()

                    if blocked:
                        break

                    sleep(0.05)

                assert blocked, (
                    "PostgreSQL did not report the second worker waiting "
                    "for the payment-row lock."
                )

            finally:
                # Always release the first worker, even if an assertion fails.
                release_first_debit.set()

            first_status = first_future.result(timeout=15)
            second_status = second_future.result(timeout=15)

        assert first_status == PaymentStatus.SUCCESS.value
        assert second_status == PaymentStatus.SUCCESS.value

        # Verify the committed payment and wallet balance.
        with SessionLocal() as verify_db:
            final_payment = verify_db.get(Payment, payment_id)

            assert final_payment is not None
            assert final_payment.status == PaymentStatus.SUCCESS.value

            balance = get_wallet_balance(verify_db, wallet_id)
            assert balance == Decimal("400.00")

            # Exactly one PAYMENT transaction must exist.
            payment_transactions = verify_db.scalars(
                select(LedgerTransaction).where(
                    LedgerTransaction.transaction_reference
                    == f"PAYMENT-{transaction_reference}"
                )
            ).all()

            assert len(payment_transactions) == 1
            assert payment_transactions[0].status == "POSTED"

            # The customer's wallet must have exactly one PAYMENT debit.
            payment_debits = verify_db.scalars(
                select(LedgerEntry).where(
                    LedgerEntry.ledger_account_id == account_id,
                    LedgerEntry.ledger_transaction_id
                    == payment_transactions[0].id,
                    LedgerEntry.entry_type == "DEBIT",
                    LedgerEntry.amount == Decimal("100.00"),
                )
            ).all()

            assert len(payment_debits) == 1

    finally:
        # Remove only records created by this test.
        if user_id is not None:
            with postgres_engine.begin() as connection:
                if payment_id is not None:
                    connection.execute(
                        text("DELETE FROM payments WHERE id = :payment_id"),
                        {"payment_id": payment_id},
                    )

                transaction_ids = connection.execute(
                    text(
                        """
                        SELECT DISTINCT ledger_transaction_id
                        FROM ledger_entries
                        WHERE ledger_account_id = :account_id
                        """
                    ),
                    {"account_id": account_id},
                ).scalars().all()

                for transaction_id in transaction_ids:
                    connection.execute(
                        text(
                            """
                            DELETE FROM ledger_entries
                            WHERE ledger_transaction_id = :transaction_id
                            """
                        ),
                        {"transaction_id": transaction_id},
                    )
                    connection.execute(
                        text(
                            """
                            DELETE FROM ledger_transactions
                            WHERE id = :transaction_id
                            """
                        ),
                        {"transaction_id": transaction_id},
                    )

                connection.execute(
                    text("DELETE FROM ledger_accounts WHERE id = :account_id"),
                    {"account_id": account_id},
                )
                connection.execute(
                    text("DELETE FROM wallets WHERE id = :wallet_id"),
                    {"wallet_id": wallet_id},
                )
                connection.execute(
                    text("DELETE FROM users WHERE id = :user_id"),
                    {"user_id": user_id},
                )
