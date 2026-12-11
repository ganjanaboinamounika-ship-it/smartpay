import asyncio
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


def test_readiness_returns_200_when_dependencies_are_available(monkeypatch):
    import app.main as main_module

    class FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, statement):
            return 1

    class FakeEngine:
        def connect(self):
            return FakeConnection()

    monkeypatch.setattr(main_module, "engine", FakeEngine())
    monkeypatch.setattr(main_module, "check_redis_connection", lambda: True)

    app = create_app("production", "https://frontend.example.com")
    response = TestClient(app).get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "status": "ready",
        "dependencies": {
            "database": "connected",
            "redis": "connected",
        },
    }


def test_readiness_returns_503_when_database_is_unavailable(monkeypatch):
    import app.main as main_module

    class FakeEngine:
        def connect(self):
            raise RuntimeError("internal database connection details")

    monkeypatch.setattr(main_module, "engine", FakeEngine())
    monkeypatch.setattr(main_module, "check_redis_connection", lambda: True)

    app = create_app("production", "https://frontend.example.com")
    response = TestClient(app).get("/health/ready")

    assert response.status_code == 503
    assert response.json()["status"] == "not_ready"
    assert response.json()["dependencies"] == {
        "database": "unavailable",
        "redis": "connected",
    }
    assert "internal database connection details" not in response.text


def test_readiness_returns_503_when_redis_is_unavailable(monkeypatch):
    import app.main as main_module

    class FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, statement):
            return 1

    class FakeEngine:
        def connect(self):
            return FakeConnection()

    monkeypatch.setattr(main_module, "engine", FakeEngine())
    monkeypatch.setattr(main_module, "check_redis_connection", lambda: False)

    app = create_app("production", "https://frontend.example.com")
    response = TestClient(app).get("/health/ready")

    assert response.status_code == 503
    assert response.json()["status"] == "not_ready"
    assert response.json()["dependencies"] == {
        "database": "connected",
        "redis": "unavailable",
    }


def test_readiness_returns_503_when_both_dependencies_are_unavailable(monkeypatch):
    import app.main as main_module

    class FakeEngine:
        def connect(self):
            raise RuntimeError("internal database connection details")

    monkeypatch.setattr(main_module, "engine", FakeEngine())
    monkeypatch.setattr(main_module, "check_redis_connection", lambda: False)

    app = create_app("production", "https://frontend.example.com")
    response = TestClient(app).get("/health/ready")

    assert response.status_code == 503
    assert response.json()["status"] == "not_ready"
    assert response.json()["dependencies"] == {
        "database": "unavailable",
        "redis": "unavailable",
    }
    assert "internal database connection details" not in response.text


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



def test_database_operational_error_returns_safe_503():
    from sqlalchemy.exc import OperationalError

    app = create_app("testing")

    @app.get("/test-database-operational-error")
    def raise_database_error():
        raise OperationalError(
            "SELECT 1",
            {},
            Exception("connection refused; password=secret"),
        )

    response = TestClient(app).get("/test-database-operational-error")

    assert response.status_code == 503
    assert response.json() == {
        "success": False,
        "detail": "Database temporarily unavailable. Please try again.",
    }
    assert "secret" not in response.text
    assert "connection refused" not in response.text


def test_database_interface_error_returns_safe_503():
    from sqlalchemy.exc import InterfaceError

    app = create_app("testing")

    @app.get("/test-database-interface-error")
    def raise_database_error():
        raise InterfaceError(
            "SELECT 1",
            {},
            Exception("database connection details"),
        )

    response = TestClient(app).get("/test-database-interface-error")

    assert response.status_code == 503
    assert response.json() == {
        "success": False,
        "detail": "Database temporarily unavailable. Please try again.",
    }
    assert "connection details" not in response.text

def test_production_lifespan_starts_and_stops_recovery_loop(
    monkeypatch,
):
    import threading
    import app.main as main_module

    started = threading.Event()
    stopped = threading.Event()

    async def fake_recovery_loop():
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    monkeypatch.setattr(
        main_module,
        "_webhook_recovery_loop",
        fake_recovery_loop,
    )

    app = create_app(
        "production",
        "https://frontend.example.com",
    )

    with TestClient(app):
        assert started.wait(timeout=2)

    assert stopped.wait(timeout=2)


def test_nonproduction_lifespan_does_not_start_recovery_loop(
    monkeypatch,
):
    import threading
    import app.main as main_module

    started = threading.Event()

    async def fake_recovery_loop():
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(
        main_module,
        "_webhook_recovery_loop",
        fake_recovery_loop,
    )

    app = create_app("testing")

    with TestClient(app):
        assert not started.wait(timeout=0.2)