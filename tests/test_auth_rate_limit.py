import hashlib

import redis
import pytest

from app.services import auth_rate_limit_service as rate_limit
from app.services.auth_rate_limit_service import (
    AuthRateLimitUnavailable,
)


class FakeRedis:
    def __init__(self):
        self.values = {}
        self.expirations = {}
        self.last_key = None

    def eval(self, script, number_of_keys, key, maximum, window):
        self.last_key = key
        current = self.values.get(key, 0)

        if current >= int(maximum):
            return 0

        current += 1
        self.values[key] = current

        if current == 1:
            self.expirations[key] = int(window)

        return 1

    def delete(self, key):
        self.values.pop(key, None)
        self.expirations.pop(key, None)
        return 1


def test_first_five_login_attempts_are_allowed(monkeypatch):
    fake_redis = FakeRedis()
    monkeypatch.setattr(rate_limit, "get_redis", lambda: fake_redis)

    results = [
        rate_limit.check_and_record_login_attempt("user@example.com")
        for _ in range(5)
    ]

    assert results == [True, True, True, True, True]


def test_sixth_login_attempt_is_blocked(monkeypatch):
    fake_redis = FakeRedis()
    monkeypatch.setattr(rate_limit, "get_redis", lambda: fake_redis)

    for _ in range(5):
        assert rate_limit.check_and_record_login_attempt(
            "user@example.com"
        ) is True

    assert rate_limit.check_and_record_login_attempt(
        "user@example.com"
    ) is False


def test_rate_limit_uses_fifteen_minute_expiration(monkeypatch):
    fake_redis = FakeRedis()
    monkeypatch.setattr(rate_limit, "get_redis", lambda: fake_redis)

    rate_limit.check_and_record_login_attempt("user@example.com")

    assert fake_redis.expirations[fake_redis.last_key] == 900


def test_email_is_normalized_and_hashed_in_redis_key(monkeypatch):
    fake_redis = FakeRedis()
    monkeypatch.setattr(rate_limit, "get_redis", lambda: fake_redis)

    rate_limit.check_and_record_login_attempt(" User@Example.com ")

    expected_digest = hashlib.sha256(
        b"user@example.com"
    ).hexdigest()

    assert fake_redis.last_key == (
        f"{rate_limit.KEY_PREFIX}{expected_digest}"
    )
    assert "user@example.com" not in fake_redis.last_key


def test_different_emails_have_separate_counters(monkeypatch):
    fake_redis = FakeRedis()
    monkeypatch.setattr(rate_limit, "get_redis", lambda: fake_redis)

    assert rate_limit.check_and_record_login_attempt(
        "first@example.com"
    ) is True

    assert rate_limit.check_and_record_login_attempt(
        "second@example.com"
    ) is True

    first_key = rate_limit._get_key("first@example.com")
    second_key = rate_limit._get_key("second@example.com")

    assert fake_redis.values[first_key] == 1
    assert fake_redis.values[second_key] == 1
    assert first_key != second_key


def test_reset_login_attempts_deletes_counter(monkeypatch):
    fake_redis = FakeRedis()
    monkeypatch.setattr(rate_limit, "get_redis", lambda: fake_redis)

    rate_limit.check_and_record_login_attempt("user@example.com")
    key = rate_limit._get_key("user@example.com")

    rate_limit.reset_login_attempts("user@example.com")

    assert key not in fake_redis.values
    assert key not in fake_redis.expirations


def test_redis_error_during_check_becomes_unavailable(monkeypatch):
    class BrokenRedis:
        def eval(self, *args):
            raise redis.RedisError("Redis unavailable")

    monkeypatch.setattr(
        rate_limit,
        "get_redis",
        lambda: BrokenRedis(),
    )

    with pytest.raises(AuthRateLimitUnavailable):
        rate_limit.check_and_record_login_attempt("user@example.com")


def test_redis_error_during_reset_becomes_unavailable(monkeypatch):
    class BrokenRedis:
        def delete(self, *args):
            raise redis.RedisError("Redis unavailable")

    monkeypatch.setattr(
        rate_limit,
        "get_redis",
        lambda: BrokenRedis(),
    )

    with pytest.raises(AuthRateLimitUnavailable):
        rate_limit.reset_login_attempts("user@example.com")


def test_lua_script_contains_atomic_counter_operations():
    script = rate_limit.CHECK_AND_INCREMENT_SCRIPT.upper()

    assert "GET" in script
    assert "INCR" in script
    assert "EXPIRE" in script


def test_successful_login_resets_attempt_counter(
    client,
    monkeypatch,
):
    from app.api.v1 import auth

    reset_calls = []

    monkeypatch.setattr(
        auth,
        "check_and_record_login_attempt",
        lambda email: True,
    )
    monkeypatch.setattr(
        auth,
        "reset_login_attempts",
        lambda email: reset_calls.append(email),
    )

    registration = client.post(
        "/api/v1/auth/register",
        json={
            "email": "rate-limit-success@example.com",
            "password": "Password123",
        },
    )
    assert registration.status_code == 201

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "rate-limit-success@example.com",
            "password": "Password123",
        },
    )

    assert response.status_code == 200
    assert reset_calls == ["rate-limit-success@example.com"]


def test_invalid_password_does_not_reset_attempt_counter(
    client,
    monkeypatch,
):
    from app.api.v1 import auth

    reset_calls = []

    monkeypatch.setattr(
        auth,
        "check_and_record_login_attempt",
        lambda email: True,
    )
    monkeypatch.setattr(
        auth,
        "reset_login_attempts",
        lambda email: reset_calls.append(email),
    )

    registration = client.post(
        "/api/v1/auth/register",
        json={
            "email": "rate-limit-invalid@example.com",
            "password": "Password123",
        },
    )
    assert registration.status_code == 201

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "rate-limit-invalid@example.com",
            "password": "WrongPassword123",
        },
    )

    assert response.status_code == 401
    assert reset_calls == []


def test_blocked_login_returns_429(client, monkeypatch):
    from app.api.v1 import auth

    monkeypatch.setattr(
        auth,
        "check_and_record_login_attempt",
        lambda email: False,
    )

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "blocked@example.com",
            "password": "Password123",
        },
    )

    assert response.status_code == 429
    assert response.json()["detail"] == (
        "Too many login attempts. Please try again later."
    )


def test_redis_unavailable_returns_503(client, monkeypatch):
    from app.api.v1 import auth

    def raise_unavailable(email):
        raise AuthRateLimitUnavailable

    monkeypatch.setattr(
        auth,
        "check_and_record_login_attempt",
        raise_unavailable,
    )

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "redis-down@example.com",
            "password": "Password123",
        },
    )

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "Login is temporarily unavailable. Please try again later."
    )
# PHASE 10 STEP 2 - REGISTRATION RATE LIMIT TESTS

def test_first_ten_registration_attempts_are_allowed(monkeypatch):
    fake_redis = FakeRedis()
    monkeypatch.setattr(rate_limit, "get_redis", lambda: fake_redis)

    results = [
        rate_limit.check_and_record_registration_attempt("192.0.2.10")
        for _ in range(10)
    ]

    assert results == [True] * 10


def test_eleventh_registration_attempt_is_blocked(monkeypatch):
    fake_redis = FakeRedis()
    monkeypatch.setattr(rate_limit, "get_redis", lambda: fake_redis)

    for _ in range(10):
        assert rate_limit.check_and_record_registration_attempt(
            "192.0.2.10"
        ) is True

    assert rate_limit.check_and_record_registration_attempt(
        "192.0.2.10"
    ) is False


def test_registration_rate_limit_uses_fifteen_minute_expiration(
    monkeypatch,
):
    fake_redis = FakeRedis()
    monkeypatch.setattr(rate_limit, "get_redis", lambda: fake_redis)

    rate_limit.check_and_record_registration_attempt("192.0.2.10")

    assert fake_redis.expirations[fake_redis.last_key] == 900


def test_registration_ip_is_hashed_in_redis_key(monkeypatch):
    fake_redis = FakeRedis()
    monkeypatch.setattr(rate_limit, "get_redis", lambda: fake_redis)

    rate_limit.check_and_record_registration_attempt("192.0.2.10")

    expected_digest = hashlib.sha256(b"192.0.2.10").hexdigest()

    assert fake_redis.last_key == (
        f"{rate_limit.REGISTRATION_KEY_PREFIX}{expected_digest}"
    )
    assert "192.0.2.10" not in fake_redis.last_key


def test_different_registration_ips_have_separate_counters(monkeypatch):
    fake_redis = FakeRedis()
    monkeypatch.setattr(rate_limit, "get_redis", lambda: fake_redis)

    assert rate_limit.check_and_record_registration_attempt(
        "192.0.2.10"
    ) is True
    assert rate_limit.check_and_record_registration_attempt(
        "192.0.2.11"
    ) is True

    first_key = rate_limit._get_registration_key("192.0.2.10")
    second_key = rate_limit._get_registration_key("192.0.2.11")

    assert fake_redis.values[first_key] == 1
    assert fake_redis.values[second_key] == 1
    assert first_key != second_key


def test_registration_redis_error_becomes_unavailable(monkeypatch):
    class BrokenRedis:
        def eval(self, *args):
            raise redis.RedisError("Redis unavailable")

    monkeypatch.setattr(
        rate_limit,
        "get_redis",
        lambda: BrokenRedis(),
    )

    with pytest.raises(AuthRateLimitUnavailable):
        rate_limit.check_and_record_registration_attempt("192.0.2.10")


def test_blocked_registration_returns_429(client, monkeypatch):
    from app.api.v1 import auth

    monkeypatch.setattr(
        auth,
        "check_and_record_registration_attempt",
        lambda client_ip: False,
    )

    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "registration-blocked@example.com",
            "password": "Password123",
        },
    )

    assert response.status_code == 429
    assert response.json()["detail"] == (
        "Too many registration attempts. Please try again later."
    )


def test_registration_redis_unavailable_returns_503(client, monkeypatch):
    from app.api.v1 import auth

    def raise_unavailable(client_ip):
        raise AuthRateLimitUnavailable

    monkeypatch.setattr(
        auth,
        "check_and_record_registration_attempt",
        raise_unavailable,
    )

    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "registration-redis-down@example.com",
            "password": "Password123",
        },
    )

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "Registration service temporarily unavailable"
    )


def test_production_registration_without_cf_header_returns_503(
    client,
    monkeypatch,
):
    from app.api.v1 import auth

    monkeypatch.setattr(auth.settings, "ENVIRONMENT", "production")

    limiter_calls = []
    monkeypatch.setattr(
        auth,
        "check_and_record_registration_attempt",
        lambda client_ip: limiter_calls.append(client_ip) or True,
    )

    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "production-no-header@example.com",
            "password": "Password123",
        },
    )

    assert response.status_code == 503
    assert limiter_calls == []


def test_production_registration_with_invalid_cf_ip_returns_503(
    client,
    monkeypatch,
):
    from app.api.v1 import auth

    monkeypatch.setattr(auth.settings, "ENVIRONMENT", "production")

    limiter_calls = []
    monkeypatch.setattr(
        auth,
        "check_and_record_registration_attempt",
        lambda client_ip: limiter_calls.append(client_ip) or True,
    )

    response = client.post(
        "/api/v1/auth/register",
        headers={"CF-Connecting-IP": "not-an-ip-address"},
        json={
            "email": "production-invalid-ip@example.com",
            "password": "Password123",
        },
    )

    assert response.status_code == 503
    assert limiter_calls == []


def test_production_registration_uses_validated_cf_ip(
    client,
    monkeypatch,
):
    from app.api.v1 import auth

    monkeypatch.setattr(auth.settings, "ENVIRONMENT", "production")

    received_ips = []
    monkeypatch.setattr(
        auth,
        "check_and_record_registration_attempt",
        lambda client_ip: received_ips.append(client_ip) or True,
    )

    response = client.post(
        "/api/v1/auth/register",
        headers={"CF-Connecting-IP": "203.0.113.7"},
        json={
            "email": "production-valid-ip@example.com",
            "password": "Password123",
        },
    )

    assert response.status_code == 201
    assert received_ips == ["203.0.113.7"]


def test_development_registration_uses_request_client_ip(
    client,
    monkeypatch,
):
    from app.api.v1 import auth

    monkeypatch.setattr(auth.settings, "ENVIRONMENT", "development")

    received_ips = []
    monkeypatch.setattr(
        auth,
        "check_and_record_registration_attempt",
        lambda client_ip: received_ips.append(client_ip) or True,
    )

    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "development-ip@example.com",
            "password": "Password123",
        },
    )

    assert response.status_code == 201
    assert received_ips == ["testclient"]
