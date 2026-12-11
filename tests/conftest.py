import pytest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.core.config import settings

from app.core.database import Base, get_db
from app.main import app

# Import all models so SQLAlchemy registers their tables.
from app.models import (
    User,
    Payment,
    IdempotencyRecord,
    WebhookEndpoint,
    WebhookDelivery,
)

def _get_test_database_url():
    if not settings.TEST_DATABASE_URL:
        pytest.fail(
            "PostgreSQL tests require a dedicated TEST_DATABASE_URL"
        )

    return make_url(settings.TEST_DATABASE_URL)


@pytest.fixture(scope="session")
def postgres_concurrency_engine(request):
    if not request.config.getoption("--run-postgres"):
        pytest.skip("Use --run-postgres to enable PostgreSQL tests")

    configured_url = _get_test_database_url()
    allowed_hosts = {"localhost", "127.0.0.1", "::1"}

    if (configured_url.host or "").lower() not in allowed_hosts:
        pytest.fail("PostgreSQL tests must use a local database host")

    if configured_url.port != 5433:
        pytest.fail("PostgreSQL tests must use port 5433")

    if configured_url.database != "smartpay":
        pytest.fail("Configured database must be smartpay")

    if not settings.MIGRATION_DATABASE_URL:
        pytest.fail("PostgreSQL tests require MIGRATION_DATABASE_URL")

    migration_url = make_url(settings.MIGRATION_DATABASE_URL)

    if (migration_url.host or "").lower() not in allowed_hosts:
        pytest.fail("Migration database must use a local database host")

    if migration_url.port != 5433:
        pytest.fail("Migration database must use port 5433")

    if migration_url.database != "smartpay":
        pytest.fail("Migration database must be smartpay")

    test_engine = create_engine(
        configured_url.set(database="smartpay_concurrency_test"),
        pool_pre_ping=True,
    )

    migration_engine = create_engine(
        migration_url.set(database="smartpay_concurrency_test"),
        pool_pre_ping=True,
    )

    try:
        with migration_engine.connect() as connection:
            migration_database = connection.execute(
                text("SELECT current_database()")
            ).scalar_one()

            revision = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()

            if migration_database != "smartpay_concurrency_test":
                pytest.fail("Wrong migration verification database")

            if revision != "cda9c5e573a3":
                pytest.fail("Concurrency database migration is outdated")

        with test_engine.connect() as connection:
            database_name = connection.execute(
                text("SELECT current_database()")
            ).scalar_one()

            if database_name != "smartpay_concurrency_test":
                pytest.fail("Wrong concurrency test database")

            trigger_names = set(connection.execute(text("""
                SELECT tgname
                FROM pg_trigger
                WHERE NOT tgisinternal
                  AND tgname IN (
                    'trg_guard_ledger_entry',
                    'trg_guard_ledger_transaction',
                    'trg_validate_posted_ledger_transaction'
                  )
            """)).scalars().all())

            expected = {
                "trg_guard_ledger_entry",
                "trg_guard_ledger_transaction",
                "trg_validate_posted_ledger_transaction",
            }

            if trigger_names != expected:
                pytest.fail("Ledger protection triggers are missing")

        yield test_engine
    finally:
        test_engine.dispose()
        migration_engine.dispose()

@pytest.fixture
def db_session():
    # Create a separate in-memory SQLite database.
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    TestingSessionLocal = sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=test_engine,
    )

    Base.metadata.create_all(bind=test_engine)

    db = TestingSessionLocal()

    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=test_engine)
        test_engine.dispose()


@pytest.fixture
def client(db_session):
    # Replace the application's database dependency with SQLite.
    def override_get_db():
        try:
            yield db_session
        except Exception:
            db_session.rollback()
            raise
        finally:
            if db_session.in_transaction():
                db_session.rollback()
    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()

def pytest_addoption(parser):
    parser.addoption(
        "--run-postgres",
        action="store_true",
        default=False,
        help="Run tests using the isolated PostgreSQL test database",
    )


@pytest.fixture(scope="session")
def postgres_engine(request):
    if not request.config.getoption("--run-postgres"):
        pytest.skip("Use --run-postgres to enable PostgreSQL integration tests")

    configured_url = _get_test_database_url()

    # Safety: PostgreSQL tests must use the local Docker database only.
    allowed_hosts = {"localhost", "127.0.0.1", "::1"}

    if (configured_url.host or "").lower() not in allowed_hosts:
        pytest.fail(
            "Safety check failed: PostgreSQL tests must use a local database host"
        )

    if configured_url.port != 5433:
        pytest.fail(
            "Safety check failed: PostgreSQL tests must use port 5433"
        )

    if configured_url.database != "smartpay":
        pytest.fail(
            "Safety check failed: configured database must be smartpay"
        )

    database_url = configured_url.set(database="smartpay_test")
    test_engine = create_engine(database_url, pool_pre_ping=True)

    try:
        with test_engine.connect() as connection:
            database_name = connection.execute(
                text("SELECT current_database()")
            ).scalar_one()

            if database_name != "smartpay_test":
                pytest.fail(
                    "Safety check failed: PostgreSQL tests may only use smartpay_test"
                )

        Base.metadata.create_all(bind=test_engine)
        yield test_engine
    finally:
        test_engine.dispose()

@pytest.fixture
def postgres_db_session(postgres_engine):
    connection = postgres_engine.connect()
    outer_transaction = connection.begin()

    TestingSessionLocal = sessionmaker(
        bind=connection,
        autoflush=False,
        autocommit=False,
    )

    db = TestingSessionLocal()

    try:
        yield db
    finally:
        db.close()
        outer_transaction.rollback()
        connection.close()

@pytest.fixture(autouse=True)
def isolate_auth_rate_limits(monkeypatch):
    """Keep ordinary tests independent of shared Redis rate-limit counters."""
    from app.api.v1 import auth, webhooks

    monkeypatch.setattr(
        auth,
        "check_and_record_registration_attempt",
        lambda client_ip: True,
    )
    monkeypatch.setattr(
        auth,
        "check_and_record_login_attempt",
        lambda email: True,
    )
    monkeypatch.setattr(
        auth,
        "reset_login_attempts",
        lambda email: None,
    )
    monkeypatch.setattr(
        webhooks,
        "check_and_record_webhook_registration",
        lambda user_id: True,
    )
    monkeypatch.setattr(
        webhooks,
        "check_and_record_webhook_retry",
        lambda user_id: True,
    )