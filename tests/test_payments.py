from types import SimpleNamespace

import pytest
import redis

import app.services.payment_verification_service as verification_service
import app.services.wallet_service as wallet_service


def register_and_login(client, email="paymentuser@example.com"):
    client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "Password123",
        },
    )

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": email,
            "password": "Password123",
        },
    )

    assert response.status_code == 200

    return response.json()["access_token"]


def create_test_payment(client, token, key="payment-key-001", amount="100.00", payment_method="UPI"):
    return client.post(
        "/api/v1/payments/create",
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": key,
        },
        json={
            "amount": amount,
            "currency": "INR",
            "payment_method": payment_method,
        },
    )


def test_create_payment(client):
    token = register_and_login(client)

    response = create_test_payment(client, token)

    assert response.status_code == 201
    assert response.json()["amount"] == "100.00"
    assert response.json()["currency"] == "INR"
    assert response.json()["status"] == "PENDING"


def test_missing_idempotency_key(client):
    token = register_and_login(client)

    response = client.post(
        "/api/v1/payments/create",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "amount": "100.00",
            "currency": "INR",
            "payment_method": "UPI",
        },
    )

    assert response.status_code == 422


def test_invalid_idempotency_key(client):
    token = register_and_login(client)

    response = create_test_payment(
        client,
        token,
        key="bad key!!",
    )

    assert response.status_code == 400


def test_same_idempotency_key_returns_original_payment(client):
    token = register_and_login(client)

    first = create_test_payment(client, token)
    second = create_test_payment(client, token)

    assert first.status_code == 201
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]
    assert first.json()["transaction_id"] == second.json()["transaction_id"]


def test_different_details_with_same_key_returns_conflict(client):
    token = register_and_login(client)

    first = create_test_payment(
        client, token, amount="100.00"
    )

    second = create_test_payment(
        client, token, amount="500.00"
    )

    assert first.status_code == 201
    assert second.status_code == 409


def test_payment_verification_success(client, monkeypatch):
    token = register_and_login(client)
    payment = create_test_payment(client, token)

    payment_id = payment.json()["id"]

    monkeypatch.setattr(
        verification_service,
        "record_transaction_and_count",
        lambda **kwargs: 1,
    )

    monkeypatch.setattr(
        verification_service,
        "dispatch_webhook_deliveries",
        lambda deliveries: None,
    )

    response = client.post(
        "/api/v1/payments/verify",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "payment_id": payment_id,
            "gateway_status": "SUCCESS",
        },
    )

    assert response.status_code == 200
    assert response.json()["status"] == "SUCCESS"
    assert response.json()["gateway_transaction_id"] is not None


def test_payment_verification_failed(client, monkeypatch):
    token = register_and_login(client)
    payment = create_test_payment(client, token)

    monkeypatch.setattr(
        verification_service,
        "record_transaction_and_count",
        lambda **kwargs: 1,
    )

    monkeypatch.setattr(
        verification_service,
        "dispatch_webhook_deliveries",
        lambda deliveries: None,
    )

    response = client.post(
        "/api/v1/payments/verify",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "payment_id": payment.json()["id"],
            "gateway_status": "FAILED",
        },
    )

    assert response.status_code == 200
    assert response.json()["status"] == "FAILED"


def test_payment_verification_timeout(client, monkeypatch):
    token = register_and_login(client)
    payment = create_test_payment(client, token)

    monkeypatch.setattr(
        verification_service,
        "record_transaction_and_count",
        lambda **kwargs: 1,
    )

    monkeypatch.setattr(
        verification_service,
        "dispatch_webhook_deliveries",
        lambda deliveries: None,
    )

    response = client.post(
        "/api/v1/payments/verify",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "payment_id": payment.json()["id"],
            "gateway_status": "TIMEOUT",
        },
    )

    assert response.status_code == 200
    assert response.json()["status"] == "PENDING"


def test_high_risk_payment_is_rejected(client, monkeypatch):
    token = register_and_login(client)
    payment = create_test_payment(client, token)

    monkeypatch.setattr(
        verification_service,
        "record_transaction_and_count",
        lambda **kwargs: 1,
    )

    monkeypatch.setattr(
        verification_service,
        "evaluate_payment",
        lambda **kwargs: SimpleNamespace(
            total_score=85,
            risk_level="HIGH",
        ),
    )

    monkeypatch.setattr(
        verification_service,
        "dispatch_webhook_deliveries",
        lambda deliveries: None,
    )

    response = client.post(
        "/api/v1/payments/verify",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "payment_id": payment.json()["id"],
            "gateway_status": "SUCCESS",
        },
    )

    assert response.status_code == 200
    assert response.json()["status"] == "FAILED"
    assert response.json()["fraud_score"] == 85
    assert response.json()["risk_level"] == "HIGH"


def test_get_payment(client):
    token = register_and_login(client)
    payment = create_test_payment(client, token)

    response = client.get(
        f"/api/v1/payments/{payment.json()['id']}",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json()["id"] == payment.json()["id"]


def test_user_cannot_access_another_users_payment(client):
    token1 = register_and_login(client, "user1@example.com")
    token2 = register_and_login(client, "user2@example.com")

    payment = create_test_payment(client, token1)

    response = client.get(
        f"/api/v1/payments/{payment.json()['id']}",
        headers={"Authorization": f"Bearer {token2}"},
    )

    assert response.status_code == 404


def test_payment_not_found(client):
    token = register_and_login(client)

    response = client.get(
        "/api/v1/payments/99999",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 404

def top_up_test_wallet(client, token, key="wallet-payment-fund-001"):
    return client.post(
        "/api/v1/wallet/top-up",
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": key,
        },
        json={"amount": "500.00"},
    )


def get_test_wallet_balance(client, token):
    return client.get(
        "/api/v1/wallet/balance",
        headers={"Authorization": f"Bearer {token}"},
    ).json()["balance"]


def test_wallet_payment_success(client, monkeypatch):
    token = register_and_login(client, "walletpayment@example.com")

    funding = top_up_test_wallet(client, token)
    assert funding.status_code == 201

    payment = create_test_payment(
        client,
        token,
        key="wallet-payment-create-001",
        amount="100.00",
        payment_method="WALLET",
    )
    assert payment.status_code == 201

    monkeypatch.setattr(
        verification_service,
        "record_transaction_and_count",
        lambda **kwargs: 1,
    )
    monkeypatch.setattr(
        verification_service,
        "dispatch_webhook_deliveries",
        lambda deliveries: None,
    )
    monkeypatch.setattr(
        verification_service,
        "process_mock_payment",
        lambda **kwargs: pytest.fail(
            "Wallet payments must not use the mock gateway."
        ),
    )

    response = client.post(
        "/api/v1/payments/verify",
        headers={"Authorization": f"Bearer {token}"},
        json={"payment_id": payment.json()["id"]},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "SUCCESS"
    assert response.json()["gateway_transaction_id"] is None
    assert get_test_wallet_balance(client, token) == "400.00"

    history = client.get(
        "/api/v1/wallet/transactions",
        headers={"Authorization": f"Bearer {token}"},
    ).json()

    payment_entries = [
        item for item in history["items"]
        if item["transaction_type"] == "PAYMENT"
    ]

    assert len(payment_entries) == 1
    assert payment_entries[0]["direction"] == "DEBIT"
    assert payment_entries[0]["amount"] == "100.00"


def test_wallet_payment_rejects_insufficient_balance(client, monkeypatch):
    token = register_and_login(
        client,
        "walletinsufficient@example.com",
    )

    payment = create_test_payment(
        client,
        token,
        key="wallet-payment-insufficient-001",
        amount="100.00",
        payment_method="WALLET",
    )
    assert payment.status_code == 201

    monkeypatch.setattr(
        verification_service,
        "record_transaction_and_count",
        lambda **kwargs: 1,
    )
    monkeypatch.setattr(
        verification_service,
        "dispatch_webhook_deliveries",
        lambda deliveries: None,
    )

    response = client.post(
        "/api/v1/payments/verify",
        headers={"Authorization": f"Bearer {token}"},
        json={"payment_id": payment.json()["id"]},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "FAILED"
    assert get_test_wallet_balance(client, token) == "0.00"


def test_high_risk_wallet_payment_does_not_debit_wallet(
    client,
    monkeypatch,
):
    token = register_and_login(
        client,
        "wallethighrisk@example.com",
    )

    funding = top_up_test_wallet(
        client,
        token,
        key="wallet-highrisk-fund-001",
    )
    assert funding.status_code == 201

    payment = create_test_payment(
        client,
        token,
        key="wallet-highrisk-payment-001",
        amount="100.00",
        payment_method="WALLET",
    )
    assert payment.status_code == 201

    monkeypatch.setattr(
        verification_service,
        "record_transaction_and_count",
        lambda **kwargs: 1,
    )
    monkeypatch.setattr(
        verification_service,
        "evaluate_payment",
        lambda **kwargs: SimpleNamespace(
            total_score=85,
            risk_level="HIGH",
        ),
    )
    monkeypatch.setattr(
        verification_service,
        "dispatch_webhook_deliveries",
        lambda deliveries: None,
    )
    monkeypatch.setattr(
        verification_service,
        "process_mock_payment",
        lambda **kwargs: pytest.fail(
            "Wallet payments must not use the mock gateway."
        ),
    )

    response = client.post(
        "/api/v1/payments/verify",
        headers={"Authorization": f"Bearer {token}"},
        json={"payment_id": payment.json()["id"]},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "FAILED"
    assert response.json()["risk_level"] == "HIGH"
    assert get_test_wallet_balance(client, token) == "500.00"


def test_repeated_wallet_payment_verification_does_not_debit_twice(
    client,
    monkeypatch,
):
    token = register_and_login(
        client,
        "walletduplicate@example.com",
    )

    funding = top_up_test_wallet(
        client,
        token,
        key="wallet-duplicate-fund-001",
    )
    assert funding.status_code == 201

    payment = create_test_payment(
        client,
        token,
        key="wallet-duplicate-payment-001",
        amount="100.00",
        payment_method="WALLET",
    )
    assert payment.status_code == 201

    monkeypatch.setattr(
        verification_service,
        "record_transaction_and_count",
        lambda **kwargs: 1,
    )
    monkeypatch.setattr(
        verification_service,
        "dispatch_webhook_deliveries",
        lambda deliveries: None,
    )

    payload = {"payment_id": payment.json()["id"]}
    headers = {"Authorization": f"Bearer {token}"}

    first = client.post(
        "/api/v1/payments/verify",
        headers=headers,
        json=payload,
    )
    second = client.post(
        "/api/v1/payments/verify",
        headers=headers,
        json=payload,
    )

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["status"] == "SUCCESS"
    assert second.json()["status"] == "SUCCESS"
    assert get_test_wallet_balance(client, token) == "400.00"

    history = client.get(
        "/api/v1/wallet/transactions",
        headers=headers,
    ).json()

    payment_entries = [
        item for item in history["items"]
        if item["transaction_type"] == "PAYMENT"
    ]
    assert len(payment_entries) == 1

def test_wallet_payment_rolls_back_on_unexpected_ledger_error(
    client,
    monkeypatch,
):
    token = register_and_login(
        client,
        "walletrollback@example.com",
    )

    funding = top_up_test_wallet(
        client,
        token,
        key="wallet-rollback-fund-001",
    )
    assert funding.status_code == 201

    payment = create_test_payment(
        client,
        token,
        key="wallet-rollback-payment-001",
        amount="100.00",
        payment_method="WALLET",
    )
    assert payment.status_code == 201

    monkeypatch.setattr(
        verification_service,
        "record_transaction_and_count",
        lambda **kwargs: 1,
    )

    original_debit = wallet_service.debit_wallet_for_payment

    def debit_then_fail(*args, **kwargs):
        original_debit(*args, **kwargs)
        raise RuntimeError("Simulated unexpected ledger failure")

    monkeypatch.setattr(
        verification_service,
        "debit_wallet_for_payment",
        debit_then_fail,
    )

    test_client = client.__class__(
        client.app,
        raise_server_exceptions=False,
    )

    headers = {"Authorization": f"Bearer {token}"}

    response = test_client.post(
        "/api/v1/payments/verify",
        headers=headers,
        json={"payment_id": payment.json()["id"]},
    )

    assert response.status_code == 500

    # The wallet balance must remain unchanged.
    assert get_test_wallet_balance(client, token) == "500.00"

    # The payment must remain pending.
    payment_response = client.get(
        f"/api/v1/payments/{payment.json()['id']}",
        headers=headers,
    )
    assert payment_response.status_code == 200
    assert payment_response.json()["status"] == "PENDING"

    # No payment debit entry may remain.
    history = client.get(
        "/api/v1/wallet/transactions",
        headers=headers,
    ).json()

    payment_entries = [
        item for item in history["items"]
        if item["transaction_type"] == "PAYMENT"
    ]

    assert payment_entries == []


def test_production_payment_verification_uses_local_dispatcher(
    client, monkeypatch
):
    import app.api.v1.payments as payments_api

    token = register_and_login(
        client,
        "production-payment@example.com",
    )

    # Step 1: Fund the user's wallet.
    funding = top_up_test_wallet(client, token)
    assert funding.status_code == 201

    # Step 2: Create a WALLET payment.
    payment_response = create_test_payment(
        client,
        token,
        key="production-wallet-payment-001",
        payment_method="WALLET",
    )

    assert payment_response.status_code == 201

    executed = []

    # Step 3: Simulate verification and webhook dispatch.
    def fake_verify_payment(**kwargs):
        kwargs["webhook_dispatcher"]([
            SimpleNamespace(id=98765)
        ])
        return kwargs["payment"]

    # Step 4: Configure production environment.
    monkeypatch.setattr(
        payments_api.settings,
        "ENVIRONMENT",
        "production",
    )

    monkeypatch.setattr(
        payments_api,
        "verify_payment",
        fake_verify_payment,
    )

    # Step 5: Verify that webhook delivery uses local execution.
    monkeypatch.setattr(
        payments_api.deliver_webhook,
        "run",
        lambda delivery_id: executed.append(delivery_id),
    )

    monkeypatch.setattr(
        payments_api.deliver_webhook,
        "delay",
        lambda delivery_id: pytest.fail(
            "Production verification must not use Celery."
        ),
    )

    # Step 6: Submit the verification request.
    response = client.post(
        "/api/v1/payments/verify",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "payment_id": payment_response.json()["id"],
        },
    )

    # Step 7: Validate the result.
    assert response.status_code == 200
    assert executed == [98765]

def test_production_rejects_mock_verification_for_non_wallet_payment(
    client,
    monkeypatch,
):
    import app.api.v1.payments as payments_api

    token = register_and_login(
        client,
        "production-upi@example.com",
    )
    payment = create_test_payment(client, token)

    assert payment.status_code == 201

    monkeypatch.setattr(
        payments_api.settings,
        "ENVIRONMENT",
        "production",
    )
    monkeypatch.setattr(
        payments_api,
        "verify_payment",
        lambda **kwargs: pytest.fail(
            "Production must not call mock payment verification."
        ),
    )

    response = client.post(
        "/api/v1/payments/verify",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "payment_id": payment.json()["id"],
            "gateway_status": "SUCCESS",
        },
    )

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "Real payment gateway integration is not configured. "
        "Mock payment verification is disabled in production."
    )

    payment_status = client.get(
        f"/api/v1/payments/{payment.json()['id']}",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert payment_status.status_code == 200
    assert payment_status.json()["status"] == "PENDING"
    assert payment_status.json()["gateway_transaction_id"] is None


def test_redis_failure_keeps_wallet_payment_pending(
    client,
    monkeypatch,
):
    token = register_and_login(
        client,
        "redisfailure@example.com",
    )

    funding = top_up_test_wallet(client, token)
    assert funding.status_code == 201

    payment = create_test_payment(
        client,
        token,
        key="redis-failure-wallet-payment",
        amount="100.00",
        payment_method="WALLET",
    )
    assert payment.status_code == 201

    def fail_redis(**kwargs):
        raise redis.RedisError("Redis unavailable")

    monkeypatch.setattr(
        verification_service,
        "record_transaction_and_count",
        fail_redis,
    )
    monkeypatch.setattr(
        verification_service,
        "debit_wallet_for_payment",
        lambda **kwargs: pytest.fail(
            "Wallet must not be debited when fraud detection is unavailable."
        ),
    )
    monkeypatch.setattr(
        verification_service,
        "process_mock_payment",
        lambda **kwargs: pytest.fail(
            "Gateway processing must not run when fraud detection is unavailable."
        ),
    )

    response = client.post(
        "/api/v1/payments/verify",
        headers={"Authorization": f"Bearer {token}"},
        json={"payment_id": payment.json()["id"]},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "Fraud detection is temporarily unavailable. "
        "Please retry payment verification."
    )

    payment_status = client.get(
        f"/api/v1/payments/{payment.json()['id']}",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert payment_status.status_code == 200
    assert payment_status.json()["status"] == "PENDING"
    assert get_test_wallet_balance(client, token) == "500.00"
