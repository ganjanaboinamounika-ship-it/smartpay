import os

import pytest

from starlette.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.main import app, build_allowed_origins


def test_development_allows_localhost_origins():
    origins = build_allowed_origins("development")

    assert origins == [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]


def test_testing_allows_localhost_origins():
    origins = build_allowed_origins("testing")

    assert origins == [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]


def test_production_does_not_allow_localhost_origins():
    origins = build_allowed_origins("production")

    assert origins == []


def test_production_allows_only_configured_frontend():
    origins = build_allowed_origins(
        "production",
        "https://frontend.example.com/",
    )

    assert origins == ["https://frontend.example.com"]


def test_development_adds_configured_frontend():
    origins = build_allowed_origins(
        "development",
        "https://frontend.example.com/",
    )

    assert origins == [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "https://frontend.example.com",
    ]


def test_frontend_origin_whitespace_is_normalized():
    origins = build_allowed_origins(
        "production",
        "  https://frontend.example.com/  ",
    )

    assert origins == ["https://frontend.example.com"]


def test_cors_middleware_uses_environment_specific_origins():
    cors_middleware = next(
        middleware
        for middleware in app.user_middleware
        if middleware.cls is CORSMiddleware
    )

    expected_origins = build_allowed_origins(
        settings.ENVIRONMENT,
        os.getenv("FRONTEND_URL", ""),
    )

    assert cors_middleware.kwargs["allow_origins"] == expected_origins
    assert cors_middleware.kwargs["allow_credentials"] is True


@pytest.mark.parametrize(
    "frontend_origin",
    [
        "http://frontend.example.com",
        "https://",
        "https://user:password@example.com",
        "https://frontend.example.com/path",
        "https://frontend.example.com?token=value",
        "https://frontend.example.com#fragment",
        "https://frontend.example.com:invalid",
        "https://*.example.com",
    ],
)
def test_production_rejects_invalid_frontend_origins(frontend_origin):
    with pytest.raises(ValueError):
        build_allowed_origins("production", frontend_origin)
