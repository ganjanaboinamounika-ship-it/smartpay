import logging
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.fraud_engine.engine import evaluate_payment
from app.models import (
    Payment,
    PaymentMethod,
    PaymentStatus,
    WebhookDelivery,
)
from app.services.mock_gateway_service import process_mock_payment
from app.services.fraud_velocity_service import record_transaction_and_count
from app.services.webhook_delivery_service import create_webhook_deliveries
from app.services.wallet_service import (
    WalletError,
    debit_wallet_for_payment,
)
from app.workers.tasks import deliver_webhook


logger = logging.getLogger(__name__)


def create_terminal_payment_event(
    db: Session,
    payment: Payment,
    previous_status: str,
) -> list[WebhookDelivery]:
    """Create webhook records for SUCCESS or FAILED transitions."""

    current_status = (
        payment.status.value
        if hasattr(payment.status, "value")
        else str(payment.status)
    )

    if previous_status in ("SUCCESS", "FAILED"):
        return []

    event_mapping = {
        "SUCCESS": "payment.success",
        "FAILED": "payment.failed",
    }

    event_type = event_mapping.get(current_status)

    if not event_type:
        return []

    return create_webhook_deliveries(
        db=db,
        payment=payment,
        event_type=event_type,
    )


def dispatch_webhook_deliveries(
    deliveries: list[WebhookDelivery],
) -> None:
    """Submit committed webhook deliveries to Celery."""

    for delivery in deliveries:
        try:
            deliver_webhook.delay(delivery.id)
        except Exception:
            logger.exception(
                "Could not submit webhook delivery %s to Celery",
                delivery.id,
            )


def verify_payment(
    db: Session,
    payment: Payment,
    forced_gateway_status: str | None = None,
    webhook_dispatcher=None,
) -> Payment:
    """
    Verify a payment with fraud detection.

    Wallet payments use double-entry ledger settlement instead of
    the mock gateway. Payment and ledger changes commit atomically.
    """

    # Lock and reload the payment to prevent concurrent duplicate processing.
    payment = db.scalar(
        select(Payment)
        .where(Payment.id == payment.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if payment is None:
        raise ValueError("Payment not found.")

    previous_status = (
        payment.status.value
        if hasattr(payment.status, "value")
        else str(payment.status)
    )

    # A completed payment must never be processed or debited again.
    if previous_status in ("SUCCESS", "FAILED"):
        return payment

    transaction_count = record_transaction_and_count(
        user_id=payment.user_id,
        transaction_id=payment.transaction_id,
    )

    fraud_result = evaluate_payment(
        amount=Decimal(payment.amount),
        transaction_count=transaction_count,
        is_new_device=False,
        is_unusual_location=False,
    )

    payment.fraud_score = fraud_result.total_score
    payment.risk_level = fraud_result.risk_level

    if fraud_result.risk_level == "HIGH":
        payment.status = PaymentStatus.FAILED.value

    elif payment.payment_method == PaymentMethod.WALLET.value:
        try:
            if payment.currency != "INR":
                raise WalletError(
                    "Only INR wallet payments are supported."
                )

            debit_wallet_for_payment(
                db=db,
                user_id=payment.user_id,
                amount=Decimal(payment.amount),
                transaction_reference=f"PAYMENT-{payment.transaction_id}",
            )

            payment.status = PaymentStatus.SUCCESS.value

        except WalletError as exc:
            logger.warning(
                "Wallet payment %s failed: %s",
                payment.transaction_id,
                exc,
            )
            payment.status = PaymentStatus.FAILED.value

    else:
        gateway_response = process_mock_payment(
            forced_status=forced_gateway_status,
        )

        gateway_status = gateway_response["status"]
        payment.gateway_transaction_id = (
            gateway_response["gateway_transaction_id"]
        )

        if gateway_status == "SUCCESS":
            payment.status = PaymentStatus.SUCCESS.value
        elif gateway_status == "FAILED":
            payment.status = PaymentStatus.FAILED.value
        elif gateway_status == "TIMEOUT":
            payment.status = PaymentStatus.PENDING.value

    deliveries = create_terminal_payment_event(
        db=db,
        payment=payment,
        previous_status=previous_status,
    )

    # Payment and wallet ledger entries are committed together.
    db.commit()
    db.refresh(payment)

    dispatcher = webhook_dispatcher or dispatch_webhook_deliveries
    dispatcher(deliveries)

    return payment
