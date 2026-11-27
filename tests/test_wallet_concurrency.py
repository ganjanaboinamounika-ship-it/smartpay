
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
