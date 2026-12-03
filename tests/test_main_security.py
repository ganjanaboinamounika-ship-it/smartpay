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

def test_production_middleware_preserves_background_task_order(
    monkeypatch,
):
    import app.main as main_module
    from starlette.background import BackgroundTask
    from starlette.responses import JSONResponse

    events = []

    monkeypatch.setattr(
        main_module,
        "recover_pending_webhooks_locally",
        lambda max_deliveries: events.append("recovery"),
    )

    app = create_app("production", "https://frontend.example.com")

    @app.get("/api/v1/test-background-order")
    def test_background_order():
        return JSONResponse(
            {"success": True},
            background=BackgroundTask(events.append, "route"),
        )

    response = TestClient(app).get(
        "/api/v1/test-background-order"
    )

    assert response.status_code == 200
    assert events == ["route", "recovery"]


def test_production_middleware_skips_root_and_health(
    monkeypatch,
):
    import app.main as main_module

    recovery_calls = []

    monkeypatch.setattr(
        main_module,
        "recover_pending_webhooks_locally",
        lambda max_deliveries: recovery_calls.append(max_deliveries),
    )

    app = create_app("production", "https://frontend.example.com")
    client = TestClient(app)

    assert client.get("/").status_code == 200
    assert client.get("/health").status_code == 200
    assert recovery_calls == []
