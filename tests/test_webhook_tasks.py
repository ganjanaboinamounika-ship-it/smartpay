
from datetime import timedelta
import ipaddress
from decimal import Decimal

from sqlalchemy.orm import sessionmaker

import app.workers.tasks as webhook_tasks

from app.models import (
    User,
    Payment,
    WebhookEndpoint,
    WebhookDelivery,
)


def create_test_delivery(db_session, status="PENDING",
                         attempts=0, max_attempts=5,
                         processing_started_at=None,
                         processing_token=None):
    user = User(
        email=f"worker-test-{id(db_session)}-{attempts}-{status}@example.com",
        password_hash="test-password-hash",
    )
    db_session.add(user)
    db_session.flush()

    payment = Payment(
        transaction_id=f"worker-test-payment-{id(db_session)}-{attempts}-{status}",
        user_id=user.id,
        amount=Decimal("100.00"),
        currency="INR",
        payment_method="UPI",
        status="PENDING",
    )
    db_session.add(payment)
    db_session.flush()

    endpoint = WebhookEndpoint(
        user_id=user.id,
        url="https://example.com/webhook",
        secret_encrypted="test-encrypted-secret",
        events=["payment.success"],
        is_active=True,
    )
    db_session.add(endpoint)
    db_session.flush()

    delivery = WebhookDelivery(
        event_id=f"evt-worker-{id(db_session)}-{attempts}-{status}",
        endpoint_id=endpoint.id,
        payment_id=payment.id,
        event_type="payment.success",
        payload={"payment_id": payment.id},
        status=status,
        attempts=attempts,
        max_attempts=max_attempts,
        processing_started_at=processing_started_at,
        processing_token=processing_token,
    )
    db_session.add(delivery)
    db_session.commit()
    db_session.refresh(delivery)

    return delivery


def configure_worker_database(monkeypatch, db_session):
    TestingSessionLocal = sessionmaker(
        bind=db_session.get_bind(),
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    monkeypatch.setattr(
        webhook_tasks,
        "SessionLocal",
        TestingSessionLocal,
    )


class FakeResponse:
    def __init__(self, status_code=200, text="OK"):
        self.status_code = status_code
        self.body = text.encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def iter_raw(self):
        yield self.body


class FakeHTTPClient:
    def __init__(self, response):
        self.response = response

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def stream(self, *args, **kwargs):
        return self.response


class FakePinnedTransport:
    def close(self):
        pass


def configure_successful_http(monkeypatch, status_code=200):
    monkeypatch.setattr(
        webhook_tasks,
        "validate_webhook_url",
        lambda url: [ipaddress.ip_address("1.1.1.1")],
    )
    monkeypatch.setattr(
        webhook_tasks,
        "PinnedHTTPTransport",
        lambda hostname, addresses: FakePinnedTransport(),
    )
    monkeypatch.setattr(
        webhook_tasks,
        "decrypt_webhook_secret",
        lambda secret: "test-secret",
    )
    monkeypatch.setattr(
        webhook_tasks,
        "generate_webhook_signature",
        lambda payload, secret: "test-signature",
    )
    monkeypatch.setattr(
        webhook_tasks.httpx,
        "Client",
        lambda **kwargs: FakeHTTPClient(
            FakeResponse(status_code, "receiver response")
        ),
    )


def test_deliver_webhook_success(
    db_session, monkeypatch
):
    configure_worker_database(monkeypatch, db_session)
    configure_successful_http(monkeypatch)

    delivery = create_test_delivery(db_session)

    result = webhook_tasks.deliver_webhook.run(delivery.id)

    db_session.expire_all()
    saved = db_session.get(WebhookDelivery, delivery.id)

    assert result["status"] == "DELIVERED"
    assert saved.status == "DELIVERED"
    assert saved.attempts == 1
    assert saved.http_status_code == 200
    assert saved.response_body == "receiver response"
    assert saved.delivered_at is not None
    assert saved.processing_started_at is None
    assert saved.processing_token is None
    assert saved.next_retry_at is None


def test_deliver_webhook_http_failure_schedules_retry(
    db_session, monkeypatch
):
    configure_worker_database(monkeypatch, db_session)
    configure_successful_http(monkeypatch, status_code=503)

    delivery = create_test_delivery(db_session)

    result = webhook_tasks.deliver_webhook.run(delivery.id)

    db_session.expire_all()
    saved = db_session.get(WebhookDelivery, delivery.id)

    assert result["status"] == "RETRY_SCHEDULED"
    assert saved.status == "PENDING"
    assert saved.attempts == 1
    assert saved.http_status_code == 503
    assert "503" in saved.last_error
    assert saved.next_retry_at is not None
    assert saved.processing_started_at is None
    assert saved.processing_token is None


def test_recovery_requeues_expired_and_fails_exhausted(
    db_session, monkeypatch
):
    configure_worker_database(monkeypatch, db_session)

    expired_time = (
        webhook_tasks.utc_now()
        - webhook_tasks.WEBHOOK_PROCESSING_LEASE
        - timedelta(minutes=1)
    )

    recoverable = create_test_delivery(
        db_session,
        status="PROCESSING",
        attempts=1,
        max_attempts=5,
        processing_started_at=expired_time,
        processing_token="expired-token-1",
    )

    exhausted = create_test_delivery(
        db_session,
        status="PROCESSING",
        attempts=5,
        max_attempts=5,
        processing_started_at=expired_time,
        processing_token="expired-token-2",
    )

    submitted_ids = []

    monkeypatch.setattr(
        webhook_tasks.deliver_webhook,
        "delay",
        lambda delivery_id: submitted_ids.append(delivery_id),
    )

    result = webhook_tasks.recover_pending_webhooks.run()

    db_session.expire_all()
    saved_recoverable = db_session.get(
        WebhookDelivery, recoverable.id
    )
    saved_exhausted = db_session.get(
        WebhookDelivery, exhausted.id
    )

    assert result["status"] == "SUCCESS"
    assert result["expired_reclaimed"] == 1
    assert result["expired_failed"] == 1
    assert result["submitted"] == 1

    assert saved_recoverable.status == "PENDING"
    assert saved_recoverable.next_retry_at is not None
    assert saved_recoverable.processing_started_at is None
    assert saved_recoverable.processing_token is None

    assert saved_exhausted.status == "FAILED"
    assert saved_exhausted.next_retry_at is None
    assert saved_exhausted.processing_started_at is None
    assert saved_exhausted.processing_token is None

    assert submitted_ids == [recoverable.id]


def test_stale_worker_cannot_update_delivery(
    db_session,
):
    delivery = create_test_delivery(
        db_session,
        status="PROCESSING",
        attempts=2,
        processing_started_at=webhook_tasks.utc_now(),
        processing_token="current-worker-token",
    )

    completed = webhook_tasks.finish_delivery_if_owned(
        db_session,
        delivery.id,
        "old-worker-token",
        {
            "status": "DELIVERED",
            "processing_token": None,
        },
    )

    db_session.expire_all()
    saved = db_session.get(WebhookDelivery, delivery.id)

    assert completed is False
    assert saved.status == "PROCESSING"
    assert saved.processing_token == "current-worker-token"


def test_expired_processing_delivery_with_null_timestamp_is_recovered(
    db_session, monkeypatch
):
    configure_worker_database(monkeypatch, db_session)

    delivery = create_test_delivery(
        db_session,
        status="PROCESSING",
        attempts=1,
        max_attempts=5,
        processing_started_at=None,
        processing_token="legacy-worker-token",
    )

    submitted_ids = []

    monkeypatch.setattr(
        webhook_tasks.deliver_webhook,
        "delay",
        lambda delivery_id: submitted_ids.append(delivery_id),
    )

    result = webhook_tasks.recover_pending_webhooks.run()

    db_session.expire_all()
    saved = db_session.get(WebhookDelivery, delivery.id)

    assert result["expired_reclaimed"] == 1
    assert saved.status == "PENDING"
    assert saved.processing_started_at is None
    assert saved.processing_token is None
    assert submitted_ids == [delivery.id]

class FakeFailingStream:
    def __init__(self, exception):
        self.exception = exception

    def __enter__(self):
        raise self.exception

    def __exit__(self, exc_type, exc_value, traceback):
        return False


def test_webhook_response_body_is_limited_to_4096_bytes(
    db_session, monkeypatch
):
    configure_worker_database(monkeypatch, db_session)
    configure_successful_http(monkeypatch)

    monkeypatch.setattr(
        webhook_tasks.httpx,
        "Client",
        lambda **kwargs: FakeHTTPClient(
            FakeResponse(200, "X" * 6000)
        ),
    )

    delivery = create_test_delivery(db_session)

    result = webhook_tasks.deliver_webhook.run(delivery.id)

    db_session.expire_all()
    saved = db_session.get(WebhookDelivery, delivery.id)

    assert result["status"] == "DELIVERED"
    assert saved.status == "DELIVERED"
    assert len(saved.response_body.encode("utf-8")) == 4096
    assert saved.response_body == "X" * 4096


def test_webhook_request_exception_is_sanitized(
    db_session, monkeypatch
):
    configure_worker_database(monkeypatch, db_session)
    configure_successful_http(monkeypatch)

    sensitive_details = (
        "Connection failed for "
        "https://example.com/webhook?token=super-secret-value"
    )

    monkeypatch.setattr(
        webhook_tasks.httpx,
        "Client",
        lambda **kwargs: FakeHTTPClient(
            FakeFailingStream(
                webhook_tasks.httpx.ConnectError(sensitive_details)
            )
        ),
    )

    delivery = create_test_delivery(db_session)

    result = webhook_tasks.deliver_webhook.run(delivery.id)

    db_session.expire_all()
    saved = db_session.get(WebhookDelivery, delivery.id)

    assert result["status"] == "RETRY_SCHEDULED"
    assert saved.status == "PENDING"
    assert saved.last_error == (
        "Webhook connection or request failed"
    )

    assert "super-secret-value" not in saved.last_error
    assert "super-secret-value" not in repr(result)
    assert "example.com" not in saved.last_error

def test_local_recovery_processes_only_configured_limit(
    db_session, monkeypatch
):
    configure_worker_database(monkeypatch, db_session)

    first = create_test_delivery(db_session, attempts=0)
    second = create_test_delivery(db_session, attempts=1)

    executed = []

    monkeypatch.setattr(
        webhook_tasks.deliver_webhook,
        "run",
        lambda delivery_id: executed.append(delivery_id),
    )

    result = webhook_tasks.recover_pending_webhooks_locally(
        max_deliveries=1
    )

    assert result["status"] == "SUCCESS"
    assert result["found"] == 1
    assert result["processed"] == 1
    assert executed == [first.id]
    assert second.id not in executed
