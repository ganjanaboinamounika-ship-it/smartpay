from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import create_app


def get_route_paths(app):
    return {route.path for route in app.routes if hasattr(route, "path")}


def test_production_disables_api_documentation():
    app = create_app("production", "https://frontend.example.com")
    client = TestClient(app)

    assert app.docs_url is None
    assert app.redoc_url is None
    assert app.openapi_url is None

    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404


def test_development_keeps_api_documentation_enabled():
    app = create_app("development")
    client = TestClient(app)

    assert client.get("/docs").status_code == 200
    assert client.get("/redoc").status_code == 200
    assert client.get("/openapi.json").status_code == 200


def test_production_root_does_not_expose_environment():
    app = create_app("production", "https://frontend.example.com")
    response = TestClient(app).get("/")

    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "message": "Welcome to SMARTPAY API",
        "version": settings.APP_VERSION,
    }
    assert "environment" not in response.json()


def test_health_endpoint_remains_available_in_production():
    app = create_app("production", "https://frontend.example.com")

    response = TestClient(app).get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "status": "healthy",
    }


def test_production_does_not_register_detailed_health_routes():
    app = create_app("production", "https://frontend.example.com")
    client = TestClient(app)

    assert "/health/redis" not in get_route_paths(app)
    assert "/health/db" not in get_route_paths(app)

    assert client.get("/health/redis").status_code == 404
    assert client.get("/health/db").status_code == 404


def test_development_registers_detailed_health_routes():
    app = create_app("development")

    assert "/health/redis" in get_route_paths(app)
    assert "/health/db" in get_route_paths(app)
