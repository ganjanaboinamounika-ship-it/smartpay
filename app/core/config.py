from typing import Literal

from cryptography.fernet import Fernet
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "SmartPay"
    APP_VERSION: str = "1.0.0"

    ENVIRONMENT: str = "development"

    DATABASE_URL: str
    MIGRATION_DATABASE_URL: str | None = None
    TEST_DATABASE_URL: str | None = None
    REDIS_URL: str
    RABBITMQ_URL: str | None = None

    JWT_SECRET: str
    JWT_ALGORITHM: Literal["HS256"] = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=30, gt=0, le=1440)

    WEBHOOK_SECRET: str
    WEBHOOK_ENCRYPTION_KEY: str

    @field_validator("ENVIRONMENT")
    @classmethod
    def validate_environment(cls, value):
        value = value.strip().lower()

        if value not in {"development", "testing", "production"}:
            raise ValueError(
                "ENVIRONMENT must be development, testing, or production"
            )

        return value

    @model_validator(mode="after")
    def validate_production_secrets(self):
        if self.ENVIRONMENT in {"development", "testing"}:
            if not self.RABBITMQ_URL or not self.RABBITMQ_URL.strip():
                raise ValueError(
                    "RABBITMQ_URL is required outside production"
                )

        if self.ENVIRONMENT == "production":
            if len(self.JWT_SECRET) < 32:
                raise ValueError("Production JWT_SECRET must be at least 32 characters")

            if len(self.WEBHOOK_SECRET) < 32:
                raise ValueError("Production WEBHOOK_SECRET must be at least 32 characters")

            placeholders = {
                "CHANGE_THIS_TO_A_LONG_RANDOM_SECRET",
                "CHANGE_THIS_WEBHOOK_SECRET",
                "CHANGE_THIS_SECRET",
            }

            if self.JWT_SECRET in placeholders or self.WEBHOOK_SECRET in placeholders:
                raise ValueError("Production secrets cannot use example placeholders")

            try:
                Fernet(self.WEBHOOK_ENCRYPTION_KEY.encode("utf-8"))
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    "Production WEBHOOK_ENCRYPTION_KEY must be a valid Fernet key"
                ) from exc

        return self

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


settings = Settings()
