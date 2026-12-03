import logging
import os
from urllib.parse import urlsplit

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.v1.auth import router as auth_router
from app.api.v1.mock_gateway import router as mock_gateway_router
from app.api.v1.payments import router as payments_router
from app.api.v1.rbac import router as rbac_router
from app.api.v1.webhooks import router as webhooks_router
from app.api.v1.wallets import router as wallets_router
from app.core.config import settings
from app.core.database import engine
from app.core.redis import check_redis_connection
from app.workers.tasks import recover_pending_webhooks_locally

logger = logging.getLogger(__name__)

class ProductionWebhookRecoveryMiddleware:
    """Run limited webhook recovery after an API response and its background tasks."""

    def __init__(self, app, enabled: bool):
        self.app = app
        self.enabled = enabled

    async def __call__(self, scope, receive, send):
        await self.app(scope, receive, send)

        if (
            self.enabled
            and scope["type"] == "http"
            and scope.get("path", "").startswith("/api/v1/")
        ):
            try:
                await run_in_threadpool(
                    recover_pending_webhooks_locally,
                    max_deliveries=1,
                )
            except Exception:
                logger.exception(
                    "Local webhook recovery failed after API request"
                )



def build_allowed_origins(
    environment: str,
    frontend_origin: str = "",
) -> list[str]:
    """Build and validate environment-specific CORS origins."""

    environment = environment.strip().lower()
    frontend_origin = frontend_origin.strip()

    allowed_origins = []

    if environment in {"development", "testing"}:
        allowed_origins.extend([
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ])

    if frontend_origin:
        if environment == "production":
            try:
                parsed_origin = urlsplit(frontend_origin)
                port = parsed_origin.port
            except ValueError as exc:
                raise ValueError(
                    "Production FRONTEND_URL must be a valid HTTPS origin"
                ) from exc

            if (
                parsed_origin.scheme != "https"
                or not parsed_origin.hostname
                or parsed_origin.username is not None
                or parsed_origin.password is not None
                or parsed_origin.path not in {"", "/"}
                or parsed_origin.query
                or parsed_origin.fragment
                or "?" in frontend_origin
                or "#" in frontend_origin
                or any(char.isspace() for char in parsed_origin.netloc)
                or "*" in parsed_origin.hostname
            ):
                raise ValueError(
                    "Production FRONTEND_URL must be an HTTPS origin "
                    "without credentials, path, query, or fragment"
                )

            # Accessing port validates its numeric range.
            _ = port

        allowed_origins.append(frontend_origin.rstrip("/"))

    return allowed_origins


def create_app(
    environment: str | None = None,
    frontend_origin: str | None = None,
) -> FastAPI:
    """Create a SmartPay application for the selected environment."""

    environment = (
        environment if environment is not None else settings.ENVIRONMENT
    ).strip().lower()

    frontend_origin = (
        frontend_origin
        if frontend_origin is not None
        else os.getenv("FRONTEND_URL", "")
    )

    is_production = environment == "production"
    is_development = environment in {"development", "testing"}

    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description=(
            "SMARTPAY is an educational payment processing "
            "and fraud detection API."
        ),
        docs_url=None if is_production else "/docs",
        redoc_url=None if is_production else "/redoc",
        openapi_url=None if is_production else "/openapi.json",
    )

    allowed_origins = build_allowed_origins(
        environment,
        frontend_origin,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.add_middleware(
        ProductionWebhookRecoveryMiddleware,
        enabled=is_production,
    )


    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(rbac_router, prefix="/api/v1")
    app.include_router(payments_router, prefix="/api/v1")
    app.include_router(webhooks_router, prefix="/api/v1")
    app.include_router(wallets_router, prefix="/api/v1")

    if is_development:
        app.include_router(mock_gateway_router)

    @app.get("/")
    def root():
        return {
            "success": True,
            "message": "Welcome to SMARTPAY API",
            "version": settings.APP_VERSION,
        }

    @app.get("/health")
    def health_check():
        return {
            "success": True,
            "status": "healthy",
        }

    if is_development:

        @app.get("/health/redis")
        def redis_health_check():
            is_connected = check_redis_connection()

            return {
                "success": is_connected,
                "service": "redis",
                "status": "connected" if is_connected else "disconnected",
            }

        @app.get("/health/db")
        def database_health_check():
            try:
                with engine.connect() as connection:
                    connection.execute(text("SELECT 1"))

                return {
                    "success": True,
                    "service": "postgresql",
                    "status": "connected",
                }

            except Exception:
                logger.exception("PostgreSQL health check failed")

                return {
                    "success": False,
                    "service": "postgresql",
                    "status": "disconnected",
                }

    return app


app = create_app()
