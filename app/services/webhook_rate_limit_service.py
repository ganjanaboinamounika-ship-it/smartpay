import hashlib

import redis

from app.core.redis import get_redis


MAX_ACTIVE_WEBHOOK_ENDPOINTS = 10
MAX_WEBHOOK_REGISTRATIONS = 5
MAX_MANUAL_WEBHOOK_RETRIES = 10
MAX_WEBHOOK_DELIVERY_ATTEMPTS = 10
WEBHOOK_RATE_LIMIT_WINDOW_SECONDS = 900

REGISTRATION_KEY_PREFIX = "smartpay:webhooks:registration:"
RETRY_KEY_PREFIX = "smartpay:webhooks:manual-retries:"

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


class WebhookRateLimitUnavailable(Exception):
    """Raised when the webhook rate-limit service is unavailable."""


def _user_key(prefix: str, user_id: int | str) -> str:
    digest = hashlib.sha256(str(user_id).encode("utf-8")).hexdigest()
    return f"{prefix}{digest}"


def _check_rate_limit(key: str, maximum: int) -> bool:
    try:
        result = get_redis().eval(
            CHECK_AND_INCREMENT_SCRIPT,
            1,
            key,
            maximum,
            WEBHOOK_RATE_LIMIT_WINDOW_SECONDS,
        )
        return bool(result)
    except redis.RedisError as exc:
        raise WebhookRateLimitUnavailable from exc


def check_and_record_webhook_registration(user_id: int | str) -> bool:
    """Allow up to five webhook registrations per user per 15 minutes."""
    return _check_rate_limit(
        _user_key(REGISTRATION_KEY_PREFIX, user_id),
        MAX_WEBHOOK_REGISTRATIONS,
    )


def check_and_record_webhook_retry(user_id: int | str) -> bool:
    """Allow up to ten manual webhook retries per user per 15 minutes."""
    return _check_rate_limit(
        _user_key(RETRY_KEY_PREFIX, user_id),
        MAX_MANUAL_WEBHOOK_RETRIES,
    )
