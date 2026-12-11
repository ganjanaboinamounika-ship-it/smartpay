import hashlib

import redis

from app.core.redis import get_redis


MAX_FAILED_LOGIN_ATTEMPTS = 5
LOGIN_RATE_LIMIT_WINDOW_SECONDS = 900
KEY_PREFIX = "smartpay:auth:login-failures:"

MAX_REGISTRATION_ATTEMPTS = 10
REGISTRATION_RATE_LIMIT_WINDOW_SECONDS = 900
REGISTRATION_KEY_PREFIX = "smartpay:auth:registration-attempts:"

CHECK_AND_INCREMENT_SCRIPT = """
local current = tonumber(redis.call("GET", KEYS[1]) or "0")

if current >= tonumber(ARGV[1]) then
    return 0
end

local count = redis.call("INCR", KEYS[1])

if count == 1 then
    redis.call("EXPIRE", KEYS[1], ARGV[2])
end

return 1
"""


class AuthRateLimitUnavailable(Exception):
    """Raised when the login or registration rate-limit service is unavailable."""


def _get_key(email: str) -> str:
    normalized_email = email.strip().lower()
    digest = hashlib.sha256(normalized_email.encode("utf-8")).hexdigest()
    return f"{KEY_PREFIX}{digest}"


def check_and_record_login_attempt(email: str) -> bool:
    try:
        result = get_redis().eval(
            CHECK_AND_INCREMENT_SCRIPT,
            1,
            _get_key(email),
            MAX_FAILED_LOGIN_ATTEMPTS,
            LOGIN_RATE_LIMIT_WINDOW_SECONDS,
        )
        return bool(result)
    except redis.RedisError as exc:
        raise AuthRateLimitUnavailable from exc


def reset_login_attempts(email: str) -> None:
    try:
        get_redis().delete(_get_key(email))
    except redis.RedisError as exc:
        raise AuthRateLimitUnavailable from exc


def _get_registration_key(client_ip: str) -> str:
    normalized_ip = client_ip.strip()
    digest = hashlib.sha256(normalized_ip.encode("utf-8")).hexdigest()
    return f"{REGISTRATION_KEY_PREFIX}{digest}"


def check_and_record_registration_attempt(client_ip: str) -> bool:
    """Atomically allow up to 10 registration attempts per IP per window."""
    try:
        result = get_redis().eval(
            CHECK_AND_INCREMENT_SCRIPT,
            1,
            _get_registration_key(client_ip),
            MAX_REGISTRATION_ATTEMPTS,
            REGISTRATION_RATE_LIMIT_WINDOW_SECONDS,
        )
        return bool(result)
    except redis.RedisError as exc:
        raise AuthRateLimitUnavailable from exc
