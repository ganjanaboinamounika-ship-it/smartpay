from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

from fastapi import Response
from sqlalchemy import create_engine, delete, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

from app.api.v1.payments import create_payment_endpoint
from app.models import (
    IdempotencyRecord,
    Payment,
    PaymentMethod,
    User,
    UserRole,
)
from app.schemas.payment import PaymentCreate


class CoordinatedSession(Session):
    def scalar(self, statement, *args, **kwargs):
        result = super().scalar(statement, *args, **kwargs)

        if self.info.pop("synchronize_idempotency_lookup", False):
            self.info["idempotency_barrier"].wait(timeout=10)

        return result


def test_concurrent_payment_creation_with_same_idempotency_key(
    postgres_concurrency_engine,
):
    SessionLocal = sessionmaker(
        bind=postgres_concurrency_engine,
        class_=CoordinatedSession,
        autoflush=False,
        autocommit=False,
    )

    unique_id = uuid4().hex
    email = f"idempotency-concurrency-{unique_id}@example.com"
    idempotency_key = f"CONCURRENT-{unique_id}"
    barrier = Barrier(2)
    user_id = None

    try:
        # Create one customer for both concurrent requests.
        with SessionLocal() as setup_db:
            user = User(
                email=email,
                password_hash="test-password-hash",
                role=UserRole.CUSTOMER,
                is_active=True,
            )
            setup_db.add(user)
            setup_db.commit()
            user_id = user.id

        def create_payment_worker():
            with SessionLocal() as worker_db:
                current_user = worker_db.get(User, user_id)
                assert current_user is not None

                worker_db.info["synchronize_idempotency_lookup"] = True
                worker_db.info["idempotency_barrier"] = barrier

                response = Response(status_code=201)

                payment = create_payment_endpoint(
                    payment_data=PaymentCreate(
                        amount=Decimal("100.00"),
                        currency="INR",
                        payment_method=PaymentMethod.UPI,
                    ),
                    response=response,
                    idempotency_key=idempotency_key,
                    current_user=current_user,
                    db=worker_db,
                )

                return response.status_code, payment.id, payment.transaction_id

        # Force both requests to observe that the key is initially unused.
        with ThreadPoolExecutor(max_workers=2) as executor:
            first_future = executor.submit(create_payment_worker)
            second_future = executor.submit(create_payment_worker)

            first_result = first_future.result(timeout=20)
            second_result = second_future.result(timeout=20)

        # One request creates the payment; the other reuses it.
        assert sorted([first_result[0], second_result[0]]) == [200, 201]
        assert first_result[1] == second_result[1]
        assert first_result[2] == second_result[2]

        # Confirm exactly one payment and one idempotency record exist.
        with SessionLocal() as verify_db:
            payment_count = verify_db.scalar(
                select(func.count())
                .select_from(Payment)
                .where(Payment.user_id == user_id)
            )

            idempotency_count = verify_db.scalar(
                select(func.count())
                .select_from(IdempotencyRecord)
                .where(
                    IdempotencyRecord.user_id == user_id,
                    IdempotencyRecord.idempotency_key == idempotency_key,
                )
            )

            assert payment_count == 1
            assert idempotency_count == 1

    finally:
        if user_id is not None:
            migration_url = make_url(settings.MIGRATION_DATABASE_URL)

            if (
                migration_url.username != "smartpay_migrator"
                or migration_url.host not in ("localhost", "127.0.0.1")
                or migration_url.port != 5433
                or migration_url.database != "smartpay"
            ):
                raise RuntimeError(
                    "Unsafe cleanup connection. Expected local SmartPay migrator."
                )

            cleanup_url = migration_url.set(
                database="smartpay_concurrency_test"
            )
            cleanup_engine = create_engine(cleanup_url)

            try:
                with sessionmaker(bind=cleanup_engine)() as cleanup_db:
                    with cleanup_db.begin():
                        matching_user = cleanup_db.scalar(
                            select(User.id).where(
                                User.id == user_id,
                                User.email == email,
                            )
                        )

                        if matching_user is not None:
                            cleanup_db.execute(
                                delete(IdempotencyRecord).where(
                                    IdempotencyRecord.user_id == user_id,
                                    IdempotencyRecord.idempotency_key
                                    == idempotency_key,
                                )
                            )
                            cleanup_db.execute(
                                delete(Payment).where(
                                    Payment.user_id == user_id
                                )
                            )
                            cleanup_db.execute(
                                delete(User).where(
                                    User.id == user_id,
                                    User.email == email,
                                )
                            )
            finally:
                cleanup_engine.dispose()
