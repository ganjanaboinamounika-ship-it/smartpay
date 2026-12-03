import ssl

from celery import Celery

from app.core.config import settings


celery_app = Celery(
    "smartpay",
    # Production demo runs without a RabbitMQ worker.
    broker=settings.RABBITMQ_URL or "memory://",
    backend=settings.REDIS_URL,
    include=["app.workers.tasks"],
)

environment = settings.ENVIRONMENT.lower()

if environment in {"prod", "production"}:
    beat_schedule = {
        "recover-pending-webhooks-every-minute": {
            "task": "smartpay.recover_pending_webhooks",
            "schedule": 60.0,
        },
    }
else:
    beat_schedule = {
        "local-safe-test-task-every-minute": {
            "task": "smartpay.test_task",
            "schedule": 60.0,
            "args": ("SmartPay local Beat test",),
        },
    }

celery_config = {
    "task_serializer": "json",
    "accept_content": ["json"],
    "result_serializer": "json",
    "timezone": "Asia/Kolkata",
    "enable_utc": True,
    "task_track_started": True,
    "task_acks_late": True,
    "worker_prefetch_multiplier": 1,
    "beat_schedule": beat_schedule,
}

# Enable verified TLS only when using a TLS-enabled Redis URL (rediss://).
if settings.REDIS_URL.lower().startswith("rediss://"):
    celery_config["redis_backend_use_ssl"] = {
        "ssl_cert_reqs": ssl.CERT_REQUIRED,
    }

celery_app.conf.update(**celery_config)
