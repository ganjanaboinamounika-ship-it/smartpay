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

    database_url = make_url(settings.DATABASE_URL).set(
        database="smartpay_test"
    )

    test_engine = create_engine(
        database_url,
        pool_pre_ping=True,
    )

    try:
        with test_engine.connect() as connection:
            database_name = connection.execute(
                text("SELECT current_database()")
            ).scalar_one()

            if database_name != "smartpay_test":
                pytest.fail(
                    "Safety check failed: PostgreSQL tests may only use "
                    "smartpay_test"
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