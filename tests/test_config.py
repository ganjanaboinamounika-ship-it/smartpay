from cryptography.fernet import Fernet
from pydantic import ValidationError
import pytest

from app.core.config import Settings


def make_settings(**overrides):
    values = {
        "ENVIRONMENT": "development",
        "DATABASE_URL": "postgresql+psycopg://user:password@localhost:5432/test",
        "REDIS_URL": "redis://localhost:6379/0",
        "RABBITMQ_URL": "amqp://guest:guest@localhost:5672//",
        "JWT_SECRET": "development-jwt-secret",
        "WEBHOOK_SECRET": "development-webhook-secret",
        "WEBHOOK_ENCRYPTION_KEY": "not-required-to-be-valid-outside-production",
    }
    values.update(overrides)

    return Settings(_env_file=None, **values)


def test_development_settings_accept_short_secrets():
    settings = make_settings()

    assert settings.ENVIRONMENT == "development"


def test_environment_is_normalized():
    settings = make_settings(ENVIRONMENT="  TESTING  ")

    assert settings.ENVIRONMENT == "testing"


def test_production_rejects_short_jwt_secret():
    with pytest.raises(ValidationError):
        make_settings(
            ENVIRONMENT="production",
            JWT_SECRET="too-short",
            WEBHOOK_SECRET="w" * 40,
            WEBHOOK_ENCRYPTION_KEY=Fernet.generate_key().decode(),
        )


def test_production_rejects_short_webhook_secret():
    with pytest.raises(ValidationError):
        make_settings(
            ENVIRONMENT="production",
            JWT_SECRET="j" * 40,
            WEBHOOK_SECRET="too-short",
            WEBHOOK_ENCRYPTION_KEY=Fernet.generate_key().decode(),
        )


def test_production_rejects_placeholder_secrets():
    with pytest.raises(ValidationError):
        make_settings(
            ENVIRONMENT="production",
            JWT_SECRET="CHANGE_THIS_TO_A_LONG_RANDOM_SECRET",
            WEBHOOK_SECRET="w" * 40,
            WEBHOOK_ENCRYPTION_KEY=Fernet.generate_key().decode(),
        )


def test_production_rejects_invalid_fernet_key():
    with pytest.raises(ValidationError):
        make_settings(
            ENVIRONMENT="production",
            JWT_SECRET="j" * 40,
            WEBHOOK_SECRET="w" * 40,
            WEBHOOK_ENCRYPTION_KEY="invalid-fernet-key",
        )


def test_production_accepts_valid_secrets():
    settings = make_settings(
        ENVIRONMENT="production",
        JWT_SECRET="j" * 40,
        WEBHOOK_SECRET="w" * 40,
        WEBHOOK_ENCRYPTION_KEY=Fernet.generate_key().decode(),
    )

    assert settings.ENVIRONMENT == "production"


@pytest.mark.parametrize("environment", ["development", "testing"])
def test_non_production_requires_rabbitmq_url(environment):
    with pytest.raises(ValidationError):
        make_settings(
            ENVIRONMENT=environment,
            RABBITMQ_URL=None,
        )

def test_production_allows_missing_rabbitmq_url():
    settings = make_settings(
        ENVIRONMENT="production",
        RABBITMQ_URL=None,
        JWT_SECRET="j" * 40,
        WEBHOOK_SECRET="w" * 40,
        WEBHOOK_ENCRYPTION_KEY=Fernet.generate_key().decode(),
    )

    assert settings.RABBITMQ_URL is None


def test_migration_database_url_is_optional():
    settings = make_settings()

    assert settings.MIGRATION_DATABASE_URL is None


def test_migration_database_url_can_be_configured_separately():
    runtime_url = "postgresql+psycopg://runtime:password@localhost:5432/smartpay"
    migration_url = "postgresql+psycopg://migrator:password@localhost:5432/smartpay"

    settings = make_settings(
        DATABASE_URL=runtime_url,
        MIGRATION_DATABASE_URL=migration_url,
    )

    assert settings.DATABASE_URL == runtime_url
    assert settings.MIGRATION_DATABASE_URL == migration_url


def test_test_database_url_is_optional():
    settings = make_settings()

    assert settings.TEST_DATABASE_URL is None


def test_test_database_url_can_be_configured_separately():
    runtime_url = (
        "postgresql+psycopg://runtime:password@localhost:5433/smartpay"
    )
    test_url = (
        "postgresql+psycopg://tester:password@localhost:5433/smartpay"
    )

    settings = make_settings(
        DATABASE_URL=runtime_url,
        TEST_DATABASE_URL=test_url,
    )

    assert settings.DATABASE_URL == runtime_url
    assert settings.TEST_DATABASE_URL == test_url
