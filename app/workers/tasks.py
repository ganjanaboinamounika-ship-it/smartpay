import json
import logging
import uuid
import ssl
import ipaddress

from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import httpx
import httpcore

from sqlalchemy import select, update

from app.workers.celery_app import celery_app
from app.core.database import SessionLocal
from app.models import WebhookDelivery

from app.services.webhook_security_service import (
    decrypt_webhook_secret,
    generate_webhook_signature,
)

from app.services.webhook_url_service import validate_webhook_url


logger = logging.getLogger(__name__)

WEBHOOK_PROCESSING_LEASE = timedelta(minutes=5)
MAX_WEBHOOK_RESPONSE_BYTES = 4096


class PinnedNetworkBackend(httpcore.SyncBackend):
    """Connect only to IP addresses already approved by URL validation."""

    def __init__(self, hostname, addresses):
        self.hostname = hostname.encode("idna").decode("ascii").lower().rstrip(".")
        self.addresses = tuple(addresses)

        if not self.addresses:
            raise ValueError("No approved webhook IP addresses")

    def connect_tcp(
        self,
        host,
        port,
        timeout=None,
        local_address=None,
        socket_options=None,
    ):
        if isinstance(host, bytes):
            host = host.decode("ascii")

        requested_host = str(host).lower().rstrip(".")

        if requested_host != self.hostname:
            raise httpcore.ConnectError("Unexpected webhook connection host")

        last_error = None

        for address in self.addresses:
            try:
                return super().connect_tcp(
                    host=str(address),
                    port=port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last_error = exc

        if last_error is not None:
            raise last_error

        raise httpcore.ConnectError("No approved webhook IP was reachable")


class PinnedHTTPTransport(httpx.HTTPTransport):
    """HTTPX transport that pins TCP connections to validated IPs.

    The request URL remains unchanged, preserving the original hostname
    for the HTTP Host header, TLS SNI, and certificate verification.
    """

    def __init__(self, hostname, addresses):
        super().__init__(
            verify=True,
            trust_env=False,
            retries=0,
        )

        # Replace the default DNS-resolving pool with a pinned pool.
        self._pool.close()
        self._pool = httpcore.ConnectionPool(
            ssl_context=ssl.create_default_context(),
            network_backend=PinnedNetworkBackend(hostname, addresses),
            max_connections=10,
            max_keepalive_connections=0,
            retries=0,
        )


def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def finish_delivery_if_owned(
    db,
    delivery_id: int,
    processing_token: str,
    values: dict,
) -> bool:
    """
    Update a delivery only if this worker still owns its processing token.

    This prevents an expired worker from overwriting a newer worker's result.
    """

    result = db.execute(
        update(WebhookDelivery)
        .where(
            WebhookDelivery.id == delivery_id,
            WebhookDelivery.status == "PROCESSING",
            WebhookDelivery.processing_token == processing_token,
        )
        .values(**values)
        .execution_options(synchronize_session=False)
    )

    if result.rowcount != 1:
        db.rollback()
        return False

    db.commit()
    return True


@celery_app.task(name="smartpay.test_task")
def test_task(name: str):
    message = f"Hello {name}! Celery is working with SMARTPAY."

    logger.info(message)

    return {
        "status": "SUCCESS",
        "message": message,
    }


@celery_app.task(
    bind=True,
    name="smartpay.deliver_webhook",
    max_retries=4,
)
def deliver_webhook(self, delivery_id: int):
    db = SessionLocal()

    try:
        delivery = db.get(WebhookDelivery, delivery_id)

        if delivery is None:
            return {
                "status": "NOT_FOUND",
                "delivery_id": delivery_id,
            }

        if delivery.status == "DELIVERED":
            return {
                "status": "ALREADY_DELIVERED",
                "delivery_id": delivery_id,
            }

        if delivery.status == "PROCESSING":
            return {
                "status": "ALREADY_PROCESSING",
                "delivery_id": delivery_id,
            }

        if delivery.status == "FAILED":
            return {
                "status": "FAILED",
                "delivery_id": delivery_id,
            }

        now = utc_now()

        # Mark pending deliveries with exhausted attempts as FAILED.
        exhausted = db.execute(
            update(WebhookDelivery)
            .where(
                WebhookDelivery.id == delivery_id,
                WebhookDelivery.status == "PENDING",
                WebhookDelivery.attempts >= WebhookDelivery.max_attempts,
            )
            .values(
                status="FAILED",
                next_retry_at=None,
                processing_started_at=None,
                processing_token=None,
                last_error="Maximum delivery attempts reached",
            )
            .execution_options(synchronize_session=False)
        )

        if exhausted.rowcount == 1:
            db.commit()

            return {
                "status": "FAILED",
                "message": "Maximum delivery attempts reached",
                "delivery_id": delivery_id,
            }

        # Give this worker a unique ownership token.
        processing_token = str(uuid.uuid4())

        # Atomically claim the pending delivery.
        claim = db.execute(
            update(WebhookDelivery)
            .where(
                WebhookDelivery.id == delivery_id,
                WebhookDelivery.status == "PENDING",
                WebhookDelivery.attempts < WebhookDelivery.max_attempts,
                (
                    WebhookDelivery.next_retry_at.is_(None)
                    | (WebhookDelivery.next_retry_at <= now)
                ),
            )
            .values(
                status="PROCESSING",
                attempts=WebhookDelivery.attempts + 1,
                last_error=None,
                next_retry_at=None,
                processing_started_at=now,
                processing_token=processing_token,
            )
            .execution_options(synchronize_session=False)
        )

        if claim.rowcount != 1:
            db.rollback()
            db.expire_all()

            current = db.get(WebhookDelivery, delivery_id)

            if current is None:
                result_status = "NOT_FOUND"
            elif current.status == "DELIVERED":
                result_status = "ALREADY_DELIVERED"
            elif current.status == "PROCESSING":
                result_status = "ALREADY_PROCESSING"
            elif current.status == "FAILED":
                result_status = "FAILED"
            else:
                result_status = "NOT_CLAIMED"

            return {
                "status": result_status,
                "delivery_id": delivery_id,
            }

        db.commit()
        db.expire_all()

        # Reload the claimed delivery and its endpoint.
        delivery = db.get(WebhookDelivery, delivery_id)
        endpoint = delivery.endpoint

        if not endpoint.is_active:
            completed = finish_delivery_if_owned(
                db,
                delivery_id,
                processing_token,
                {
                    "status": "FAILED",
                    "last_error": "Webhook endpoint is inactive",
                    "next_retry_at": None,
                    "processing_started_at": None,
                    "processing_token": None,
                },
            )

            return {
                "status": "FAILED" if completed else "STALE_WORKER",
                "message": "Webhook endpoint is inactive",
                "delivery_id": delivery_id,
            }

        response_status_code = None
        response_body = None
        error_message = None

        # Only URL validation, signing, and HTTP operations are caught here.
        stage = "validation"
        try:
            approved_addresses = validate_webhook_url(endpoint.url)
            hostname = urlsplit(endpoint.url).hostname

            if not hostname or not approved_addresses:
                raise ValueError("Webhook destination validation failed")

            stage = "signing"
            secret = decrypt_webhook_secret(
                endpoint.secret_encrypted
            )

            payload_bytes = json.dumps(
                delivery.payload,
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode("utf-8")

            signature = generate_webhook_signature(
                payload=payload_bytes,
                secret=secret,
            )

            headers = {
                "Content-Type": "application/json",
                "Accept-Encoding": "identity",
                "X-SmartPay-Event": delivery.event_type,
                "X-SmartPay-Event-ID": delivery.event_id,
                "X-SmartPay-Signature": signature,
            }

            timeout = httpx.Timeout(
                connect=5.0,
                read=10.0,
                write=10.0,
                pool=5.0,
            )

            transport = PinnedHTTPTransport(
                hostname,
                approved_addresses,
            )

            stage = "request"
            with httpx.Client(
                transport=transport,
                timeout=timeout,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                with client.stream(
                    "POST",
                    endpoint.url,
                    content=payload_bytes,
                    headers=headers,
                ) as response:
                    response_status_code = response.status_code

                    response_chunks = []
                    response_size = 0

                    for chunk in response.iter_raw():
                        remaining = (
                            MAX_WEBHOOK_RESPONSE_BYTES - response_size
                        )

                        if remaining <= 0:
                            break

                        accepted_chunk = chunk[:remaining]
                        response_chunks.append(accepted_chunk)
                        response_size += len(accepted_chunk)

                        if len(chunk) > remaining:
                            break

            response_body = b"".join(response_chunks).decode(
                "utf-8",
                errors="replace",
            )

            if not 200 <= response_status_code < 300:
                error_message = (
                    f"Webhook receiver returned HTTP {response_status_code}"
                )

        except httpx.TimeoutException:
            error_message = "Webhook request timed out"

        except httpx.RequestError:
            error_message = "Webhook connection or request failed"

        except ValueError:
            if stage == "validation":
                error_message = "Webhook URL validation failed"
            else:
                error_message = "Webhook delivery configuration is invalid"

        except Exception:
            error_message = "Webhook delivery failed"

        if error_message is not None:
            # Never persist raw exception text, URLs, or request secrets.
            logger.warning(
                "Webhook delivery %s failed: %s",
                delivery_id,
                error_message,
            )

        # Database completion is outside the HTTP exception handler.
        if error_message is None:
            completed = finish_delivery_if_owned(
                db,
                delivery_id,
                processing_token,
                {
                    "status": "DELIVERED",
                    "http_status_code": response_status_code,
                    "response_body": response_body,
                    "delivered_at": utc_now(),
                    "next_retry_at": None,
                    "last_error": None,
                    "processing_started_at": None,
                    "processing_token": None,
                },
            )

            if not completed:
                return {
                    "status": "STALE_WORKER",
                    "delivery_id": delivery_id,
                }

            return {
                "status": "DELIVERED",
                "delivery_id": delivery_id,
                "http_status_code": response_status_code,
                "attempts": delivery.attempts,
            }

        if delivery.attempts >= delivery.max_attempts:
            final_status = "FAILED"
            next_retry_at = None
            result_status = "FAILED"
        else:
            retry_delay = min(
                30 * (2 ** (delivery.attempts - 1)),
                300,
            )

            next_retry_at = (
                utc_now() + timedelta(seconds=retry_delay)
            )

            final_status = "PENDING"
            result_status = "RETRY_SCHEDULED"

        completed = finish_delivery_if_owned(
            db,
            delivery_id,
            processing_token,
            {
                "status": final_status,
                "http_status_code": response_status_code,
                "response_body": response_body,
                "last_error": error_message,
                "next_retry_at": next_retry_at,
                "processing_started_at": None,
                "processing_token": None,
            },
        )

        if not completed:
            return {
                "status": "STALE_WORKER",
                "delivery_id": delivery_id,
            }

        result = {
            "status": result_status,
            "delivery_id": delivery_id,
            "attempts": delivery.attempts,
            "error": error_message,
        }

        if next_retry_at is not None:
            result["next_retry_at"] = next_retry_at.isoformat()

        return result

    finally:
        db.close()



def _recover_pending_webhook_delivery_ids(limit: int):
    """Recover expired leases and return IDs of due deliveries."""
    if limit < 1:
        raise ValueError("Recovery limit must be positive")

    db = SessionLocal()

    try:
        now = utc_now()
        lease_cutoff = now - WEBHOOK_PROCESSING_LEASE

        expired_lease = (
            WebhookDelivery.status == "PROCESSING",
            (
                WebhookDelivery.processing_started_at.is_(None)
                | (
                    WebhookDelivery.processing_started_at
                    <= lease_cutoff
                )
            ),
        )

        exhausted = db.execute(
            update(WebhookDelivery)
            .where(
                *expired_lease,
                WebhookDelivery.attempts >= WebhookDelivery.max_attempts,
            )
            .values(
                status="FAILED",
                next_retry_at=None,
                processing_started_at=None,
                processing_token=None,
                last_error="Processing lease expired after maximum attempts",
            )
            .execution_options(synchronize_session=False)
        )
        exhausted_count = exhausted.rowcount

        reclaimed = db.execute(
            update(WebhookDelivery)
            .where(
                *expired_lease,
                WebhookDelivery.attempts < WebhookDelivery.max_attempts,
            )
            .values(
                status="PENDING",
                next_retry_at=now,
                processing_started_at=None,
                processing_token=None,
                last_error="Processing lease expired; delivery requeued",
            )
            .execution_options(synchronize_session=False)
        )
        reclaimed_count = reclaimed.rowcount

        db.commit()

        delivery_ids = db.scalars(
            select(WebhookDelivery.id)
            .where(
                WebhookDelivery.status == "PENDING",
                (
                    WebhookDelivery.next_retry_at.is_(None)
                    | (WebhookDelivery.next_retry_at <= now)
                ),
            )
            .order_by(WebhookDelivery.id)
            .limit(limit)
        ).all()

        return reclaimed_count, exhausted_count, list(delivery_ids)

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


def recover_pending_webhooks_locally(max_deliveries: int = 1):
    """Process a small number of due deliveries without a Celery broker."""
    reclaimed, exhausted, delivery_ids = (
        _recover_pending_webhook_delivery_ids(max_deliveries)
    )

    processed = 0

    for delivery_id in delivery_ids:
        try:
            deliver_webhook.run(delivery_id)
            processed += 1
        except Exception:
            logger.exception(
                "Local recovery failed for webhook delivery %s",
                delivery_id,
            )

    return {
        "status": "SUCCESS",
        "expired_reclaimed": reclaimed,
        "expired_failed": exhausted,
        "found": len(delivery_ids),
        "processed": processed,
    }


@celery_app.task(name="smartpay.recover_pending_webhooks")
def recover_pending_webhooks():
    """Recover expired leases and submit due deliveries to Celery."""
    reclaimed, exhausted, delivery_ids = (
        _recover_pending_webhook_delivery_ids(100)
    )

    submitted = 0

    for delivery_id in delivery_ids:
        try:
            deliver_webhook.delay(delivery_id)
            submitted += 1
        except Exception:
            logger.exception(
                "Could not recover webhook delivery %s",
                delivery_id,
            )

    return {
        "status": "SUCCESS",
        "expired_reclaimed": reclaimed,
        "expired_failed": exhausted,
        "found": len(delivery_ids),
        "submitted": submitted,
    }
