from sqlalchemy import select

from app.models import (
    LedgerTransaction,
    User,
    Wallet,
    WalletStatus,
)
def register_and_login(client, email):
    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "Password123",
        },
    )

    assert register_response.status_code == 201

    login_response = client.post(
        "/api/v1/auth/login",
        json={
            "email": email,
            "password": "Password123",
        },
    )

    assert login_response.status_code == 200

    return login_response.json()["access_token"]


def test_wallet_balance_without_authentication(client):
    response = client.get("/api/v1/wallet/balance")

    assert response.status_code == 401


def test_customer_can_view_own_wallet_balance(client):
    token = register_and_login(
        client,
        "walletcustomer@example.com",
    )

    response = client.get(
        "/api/v1/wallet/balance",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200

    data = response.json()

    assert data["wallet_reference"].startswith("WALLET-")
    assert data["currency"] == "INR"
    assert data["status"] == "ACTIVE"
    assert data["balance"] == "0.00"
    assert data["created_at"] is not None


def test_customers_only_receive_their_own_wallet(client):
    first_token = register_and_login(
        client,
        "firstcustomer@example.com",
    )

    second_token = register_and_login(
        client,
        "secondcustomer@example.com",
    )

    first_response = client.get(
        "/api/v1/wallet/balance",
        headers={"Authorization": f"Bearer {first_token}"},
    )

    second_response = client.get(
        "/api/v1/wallet/balance",
        headers={"Authorization": f"Bearer {second_token}"},
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 200

    first_wallet = first_response.json()
    second_wallet = second_response.json()

    assert first_wallet["wallet_reference"] != second_wallet["wallet_reference"]

def test_wallet_top_up_without_authentication(client):
    response = client.post(
        "/api/v1/wallet/top-up",
        headers={"Idempotency-Key": "topup-unauth-001"},
        json={"amount": "500.00"},
    )

    assert response.status_code == 401


def test_customer_can_top_up_wallet(client):
    token = register_and_login(
        client,
        "topupcustomer@example.com",
    )

    response = client.post(
        "/api/v1/wallet/top-up",
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": "topup-success-001",
        },
        json={"amount": "500.00"},
    )

    assert response.status_code == 201

    data = response.json()

    assert data["transaction_type"] == "TOPUP"
    assert data["status"] == "POSTED"
    assert data["amount"] == "500.00"
    assert data["currency"] == "INR"
    assert data["balance"] == "500.00"
    assert data["wallet_reference"].startswith("WALLET-")


def test_repeated_top_up_returns_original_transaction(client):
    token = register_and_login(
        client,
        "topupretry@example.com",
    )

    headers = {
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": "topup-retry-001",
    }

    first_response = client.post(
        "/api/v1/wallet/top-up",
        headers=headers,
        json={"amount": "300.00"},
    )

    second_response = client.post(
        "/api/v1/wallet/top-up",
        headers=headers,
        json={"amount": "300.00"},
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 200

    assert (
        first_response.json()["transaction_reference"]
        == second_response.json()["transaction_reference"]
    )

    assert second_response.json()["balance"] == "300.00"


def test_reusing_idempotency_key_with_different_amount_returns_conflict(client):
    token = register_and_login(
        client,
        "topupconflict@example.com",
    )

    headers = {
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": "topup-conflict-001",
    }

    first_response = client.post(
        "/api/v1/wallet/top-up",
        headers=headers,
        json={"amount": "300.00"},
    )

    second_response = client.post(
        "/api/v1/wallet/top-up",
        headers=headers,
        json={"amount": "500.00"},
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 409


def test_wallet_top_up_requires_idempotency_key(client):
    token = register_and_login(
        client,
        "topupheader@example.com",
    )

    response = client.post(
        "/api/v1/wallet/top-up",
        headers={
            "Authorization": f"Bearer {token}",
        },
        json={"amount": "100.00"},
    )

    assert response.status_code == 422


def test_wallet_top_up_rejects_invalid_amounts(client):
    token = register_and_login(
        client,
        "topupinvalid@example.com",
    )

    for amount in ["0", "-100", "10.999"]:
        response = client.post(
            "/api/v1/wallet/top-up",
            headers={
                "Authorization": f"Bearer {token}",
                "Idempotency-Key": f"invalid-{amount}",
            },
            json={"amount": amount},
        )

        assert response.status_code == 422


def test_frozen_wallet_rejects_top_up(client, db_session):
    token = register_and_login(
        client,
        "topupfrozen@example.com",
    )

    user = db_session.scalar(
        select(User).where(
            User.email == "topupfrozen@example.com"
        )
    )

    wallet = db_session.scalar(
        select(Wallet).where(
            Wallet.user_id == user.id
        )
    )

    wallet.status = WalletStatus.FROZEN.value
    db_session.commit()

    response = client.post(
        "/api/v1/wallet/top-up",
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": "topup-frozen-001",
        },
        json={"amount": "100.00"},
    )

    assert response.status_code == 400
    assert "not active" in response.json()["detail"].lower()


def test_wallet_transfer_without_authentication(client):
    response = client.post(
        "/api/v1/wallet/transfer",
        headers={"Idempotency-Key": "transfer-unauth-001"},
        json={
            "receiver_wallet_reference": "WALLET-UNKNOWN-001",
            "amount": "100.00",
        },
    )

    assert response.status_code == 401


def test_customer_can_transfer_money_to_another_wallet(client):
    sender_token = register_and_login(
        client,
        "transfer-sender@example.com",
    )

    receiver_token = register_and_login(
        client,
        "transfer-receiver@example.com",
    )

    sender_headers = {
        "Authorization": f"Bearer {sender_token}",
        "Idempotency-Key": "transfer-success-001",
    }

    receiver_headers = {
        "Authorization": f"Bearer {receiver_token}",
    }

    # Add money to the sender's wallet.
    top_up_response = client.post(
        "/api/v1/wallet/top-up",
        headers={
            "Authorization": f"Bearer {sender_token}",
            "Idempotency-Key": "transfer-funding-001",
        },
        json={"amount": "500.00"},
    )

    assert top_up_response.status_code == 201

    # Get the receiver's wallet reference.
    receiver_balance_response = client.get(
        "/api/v1/wallet/balance",
        headers=receiver_headers,
    )

    assert receiver_balance_response.status_code == 200

    receiver_wallet_reference = (
        receiver_balance_response.json()["wallet_reference"]
    )

    # Transfer money.
    transfer_response = client.post(
        "/api/v1/wallet/transfer",
        headers=sender_headers,
        json={
            "receiver_wallet_reference": receiver_wallet_reference,
            "amount": "150.00",
        },
    )

    assert transfer_response.status_code == 201

    data = transfer_response.json()

    assert data["transaction_type"] == "TRANSFER"
    assert data["status"] == "POSTED"
    assert data["amount"] == "150.00"
    assert data["currency"] == "INR"
    assert data["sender_balance"] == "350.00"
    assert data["receiver_wallet_reference"] == receiver_wallet_reference

    # Verify the receiver's balance increased.
    receiver_balance_response = client.get(
        "/api/v1/wallet/balance",
        headers=receiver_headers,
    )

    assert receiver_balance_response.status_code == 200
    assert receiver_balance_response.json()["balance"] == "150.00"


def test_repeated_wallet_transfer_does_not_transfer_twice(client):
    sender_token = register_and_login(
        client,
        "transfer-retry-sender@example.com",
    )

    receiver_token = register_and_login(
        client,
        "transfer-retry-receiver@example.com",
    )

    receiver_balance = client.get(
        "/api/v1/wallet/balance",
        headers={
            "Authorization": f"Bearer {receiver_token}",
        },
    )

    receiver_wallet_reference = (
        receiver_balance.json()["wallet_reference"]
    )

    client.post(
        "/api/v1/wallet/top-up",
        headers={
            "Authorization": f"Bearer {sender_token}",
            "Idempotency-Key": "transfer-retry-fund-001",
        },
        json={"amount": "500.00"},
    )

    headers = {
        "Authorization": f"Bearer {sender_token}",
        "Idempotency-Key": "transfer-retry-001",
    }

    payload = {
        "receiver_wallet_reference": receiver_wallet_reference,
        "amount": "100.00",
    }

    first_response = client.post(
        "/api/v1/wallet/transfer",
        headers=headers,
        json=payload,
    )

    second_response = client.post(
        "/api/v1/wallet/transfer",
        headers=headers,
        json=payload,
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 200

    assert (
        first_response.json()["transaction_reference"]
        == second_response.json()["transaction_reference"]
    )

    assert second_response.json()["sender_balance"] == "400.00"


def test_wallet_transfer_rejects_insufficient_balance(client):
    sender_token = register_and_login(
        client,
        "transfer-insufficient-sender@example.com",
    )

    receiver_token = register_and_login(
        client,
        "transfer-insufficient-receiver@example.com",
    )

    receiver_balance = client.get(
        "/api/v1/wallet/balance",
        headers={
            "Authorization": f"Bearer {receiver_token}",
        },
    )

    receiver_wallet_reference = (
        receiver_balance.json()["wallet_reference"]
    )

    response = client.post(
        "/api/v1/wallet/transfer",
        headers={
            "Authorization": f"Bearer {sender_token}",
            "Idempotency-Key": "transfer-insufficient-001",
        },
        json={
            "receiver_wallet_reference": receiver_wallet_reference,
            "amount": "100.00",
        },
    )

    assert response.status_code == 400
    assert "insufficient" in response.json()["detail"].lower()


def test_wallet_transfer_rejects_unknown_receiver(client):
    sender_token = register_and_login(
        client,
        "transfer-unknown-sender@example.com",
    )

    response = client.post(
        "/api/v1/wallet/transfer",
        headers={
            "Authorization": f"Bearer {sender_token}",
            "Idempotency-Key": "transfer-unknown-001",
        },
        json={
            "receiver_wallet_reference": "WALLET-UNKNOWN-001",
            "amount": "100.00",
        },
    )

    assert response.status_code == 400


def test_wallet_transfer_requires_idempotency_key(client):
    sender_token = register_and_login(
        client,
        "transfer-header-sender@example.com",
    )

    response = client.post(
        "/api/v1/wallet/transfer",
        headers={
            "Authorization": f"Bearer {sender_token}",
        },
        json={
            "receiver_wallet_reference": "WALLET-UNKNOWN-001",
            "amount": "100.00",
        },
    )

    assert response.status_code == 422


def test_wallet_transfer_rejects_self_transfer(client):
    token = register_and_login(
        client,
        "transfer-self@example.com",
    )

    balance_response = client.get(
        "/api/v1/wallet/balance",
        headers={"Authorization": f"Bearer {token}"},
    )

    wallet_reference = balance_response.json()["wallet_reference"]

    response = client.post(
        "/api/v1/wallet/transfer",
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": "transfer-self-001",
        },
        json={
            "receiver_wallet_reference": wallet_reference,
            "amount": "100.00",
        },
    )

    assert response.status_code == 400
    assert "own wallet" in response.json()["detail"].lower()


def test_transfer_idempotency_key_rejects_different_amount(client):
    sender_token = register_and_login(
        client,
        "transfer-amount-sender@example.com",
    )

    receiver_token = register_and_login(
        client,
        "transfer-amount-receiver@example.com",
    )

    receiver_response = client.get(
        "/api/v1/wallet/balance",
        headers={"Authorization": f"Bearer {receiver_token}"},
    )

    receiver_reference = receiver_response.json()["wallet_reference"]

    client.post(
        "/api/v1/wallet/top-up",
        headers={
            "Authorization": f"Bearer {sender_token}",
            "Idempotency-Key": "transfer-amount-fund-001",
        },
        json={"amount": "500.00"},
    )

    headers = {
        "Authorization": f"Bearer {sender_token}",
        "Idempotency-Key": "transfer-amount-key-001",
    }

    first_response = client.post(
        "/api/v1/wallet/transfer",
        headers=headers,
        json={
            "receiver_wallet_reference": receiver_reference,
            "amount": "100.00",
        },
    )

    second_response = client.post(
        "/api/v1/wallet/transfer",
        headers=headers,
        json={
            "receiver_wallet_reference": receiver_reference,
            "amount": "200.00",
        },
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 409


def test_transfer_idempotency_key_rejects_different_receiver(client):
    sender_token = register_and_login(
        client,
        "transfer-receiver-sender@example.com",
    )

    first_receiver_token = register_and_login(
        client,
        "transfer-receiver-first@example.com",
    )

    second_receiver_token = register_and_login(
        client,
        "transfer-receiver-second@example.com",
    )

    first_receiver = client.get(
        "/api/v1/wallet/balance",
        headers={"Authorization": f"Bearer {first_receiver_token}"},
    ).json()["wallet_reference"]

    second_receiver = client.get(
        "/api/v1/wallet/balance",
        headers={"Authorization": f"Bearer {second_receiver_token}"},
    ).json()["wallet_reference"]

    client.post(
        "/api/v1/wallet/top-up",
        headers={
            "Authorization": f"Bearer {sender_token}",
            "Idempotency-Key": "transfer-receiver-fund-001",
        },
        json={"amount": "500.00"},
    )

    headers = {
        "Authorization": f"Bearer {sender_token}",
        "Idempotency-Key": "transfer-receiver-key-001",
    }

    first_response = client.post(
        "/api/v1/wallet/transfer",
        headers=headers,
        json={
            "receiver_wallet_reference": first_receiver,
            "amount": "100.00",
        },
    )

    second_response = client.post(
        "/api/v1/wallet/transfer",
        headers=headers,
        json={
            "receiver_wallet_reference": second_receiver,
            "amount": "100.00",
        },
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 409


def test_frozen_sender_wallet_rejects_transfer(client, db_session):
    sender_token = register_and_login(
        client,
        "transfer-frozen-sender@example.com",
    )

    receiver_token = register_and_login(
        client,
        "transfer-frozen-receiver@example.com",
    )

    client.post(
        "/api/v1/wallet/top-up",
        headers={
            "Authorization": f"Bearer {sender_token}",
            "Idempotency-Key": "transfer-frozen-fund-001",
        },
        json={"amount": "500.00"},
    )

    sender = db_session.scalar(
        select(User).where(
            User.email == "transfer-frozen-sender@example.com"
        )
    )

    sender_wallet = db_session.scalar(
        select(Wallet).where(Wallet.user_id == sender.id)
    )

    receiver_balance = client.get(
        "/api/v1/wallet/balance",
        headers={"Authorization": f"Bearer {receiver_token}"},
    )

    receiver_reference = receiver_balance.json()["wallet_reference"]

    sender_wallet.status = WalletStatus.FROZEN.value
    db_session.commit()

    response = client.post(
        "/api/v1/wallet/transfer",
        headers={
            "Authorization": f"Bearer {sender_token}",
            "Idempotency-Key": "transfer-frozen-sender-001",
        },
        json={
            "receiver_wallet_reference": receiver_reference,
            "amount": "100.00",
        },
    )

    assert response.status_code == 400
    assert "not active" in response.json()["detail"].lower()


def test_frozen_receiver_wallet_rejects_transfer(client, db_session):
    sender_token = register_and_login(
        client,
        "transfer-active-sender@example.com",
    )

    receiver_token = register_and_login(
        client,
        "transfer-frozen-target@example.com",
    )

    client.post(
        "/api/v1/wallet/top-up",
        headers={
            "Authorization": f"Bearer {sender_token}",
            "Idempotency-Key": "transfer-receiver-fund-001",
        },
        json={"amount": "500.00"},
    )

    receiver = db_session.scalar(
        select(User).where(
            User.email == "transfer-frozen-target@example.com"
        )
    )

    receiver_wallet = db_session.scalar(
        select(Wallet).where(Wallet.user_id == receiver.id)
    )

    receiver_reference = receiver_wallet.wallet_reference

    receiver_wallet.status = WalletStatus.FROZEN.value
    db_session.commit()

    response = client.post(
        "/api/v1/wallet/transfer",
        headers={
            "Authorization": f"Bearer {sender_token}",
            "Idempotency-Key": "transfer-frozen-target-001",
        },
        json={
            "receiver_wallet_reference": receiver_reference,
            "amount": "100.00",
        },
    )

    assert response.status_code == 400
    assert "not active" in response.json()["detail"].lower()


def test_wallet_transfer_rejects_invalid_amounts(client):
    sender_token = register_and_login(
        client,
        "transfer-invalid-amount@example.com",
    )

    receiver_token = register_and_login(
        client,
        "transfer-invalid-target@example.com",
    )

    receiver_reference = client.get(
        "/api/v1/wallet/balance",
        headers={"Authorization": f"Bearer {receiver_token}"},
    ).json()["wallet_reference"]

    for index, amount in enumerate(["0", "-100", "10.999"]):
        response = client.post(
            "/api/v1/wallet/transfer",
            headers={
                "Authorization": f"Bearer {sender_token}",
                "Idempotency-Key": f"transfer-invalid-{index:03d}",
            },
            json={
                "receiver_wallet_reference": receiver_reference,
                "amount": amount,
            },
        )

        assert response.status_code == 422

def test_wallet_transactions_without_authentication(client):
    response = client.get("/api/v1/wallet/transactions")

    assert response.status_code == 401


def test_customer_can_view_top_up_in_transaction_history(client):
    token = register_and_login(
        client,
        "history-topup@example.com",
    )

    headers = {
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": "history-topup-001",
    }

    top_up_response = client.post(
        "/api/v1/wallet/top-up",
        headers=headers,
        json={"amount": "250.00"},
    )

    assert top_up_response.status_code == 201

    history_response = client.get(
        "/api/v1/wallet/transactions",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert history_response.status_code == 200

    data = history_response.json()

    assert data["total"] == 1
    assert len(data["items"]) == 1

    item = data["items"][0]

    assert item["transaction_type"] == "TOPUP"
    assert item["status"] == "POSTED"
    assert item["amount"] == "250.00"
    assert item["direction"] == "CREDIT"
    assert item["currency"] == "INR"


def test_wallet_transfer_history_shows_correct_directions(client):
    sender_token = register_and_login(
        client,
        "history-sender@example.com",
    )

    receiver_token = register_and_login(
        client,
        "history-receiver@example.com",
    )

    client.post(
        "/api/v1/wallet/top-up",
        headers={
            "Authorization": f"Bearer {sender_token}",
            "Idempotency-Key": "history-transfer-fund-001",
        },
        json={"amount": "500.00"},
    )

    receiver_balance = client.get(
        "/api/v1/wallet/balance",
        headers={"Authorization": f"Bearer {receiver_token}"},
    )

    receiver_reference = receiver_balance.json()["wallet_reference"]

    transfer_response = client.post(
        "/api/v1/wallet/transfer",
        headers={
            "Authorization": f"Bearer {sender_token}",
            "Idempotency-Key": "history-transfer-001",
        },
        json={
            "receiver_wallet_reference": receiver_reference,
            "amount": "150.00",
        },
    )

    assert transfer_response.status_code == 201

    sender_history = client.get(
        "/api/v1/wallet/transactions",
        headers={"Authorization": f"Bearer {sender_token}"},
    )

    receiver_history = client.get(
        "/api/v1/wallet/transactions",
        headers={"Authorization": f"Bearer {receiver_token}"},
    )

    assert sender_history.status_code == 200
    assert receiver_history.status_code == 200

    sender_transfer = next(
        item
        for item in sender_history.json()["items"]
        if item["transaction_type"] == "TRANSFER"
    )

    receiver_transfer = next(
        item
        for item in receiver_history.json()["items"]
        if item["transaction_type"] == "TRANSFER"
    )

    assert sender_transfer["direction"] == "DEBIT"
    assert receiver_transfer["direction"] == "CREDIT"

    assert sender_transfer["amount"] == "150.00"
    assert receiver_transfer["amount"] == "150.00"

    assert (
        sender_transfer["transaction_reference"]
        == receiver_transfer["transaction_reference"]
    )


def test_customers_only_see_their_own_transaction_history(client):
    first_token = register_and_login(
        client,
        "history-first@example.com",
    )

    second_token = register_and_login(
        client,
        "history-second@example.com",
    )

    client.post(
        "/api/v1/wallet/top-up",
        headers={
            "Authorization": f"Bearer {first_token}",
            "Idempotency-Key": "history-isolation-001",
        },
        json={"amount": "300.00"},
    )

    first_history = client.get(
        "/api/v1/wallet/transactions",
        headers={"Authorization": f"Bearer {first_token}"},
    )

    second_history = client.get(
        "/api/v1/wallet/transactions",
        headers={"Authorization": f"Bearer {second_token}"},
    )

    assert first_history.status_code == 200
    assert second_history.status_code == 200

    assert first_history.json()["total"] == 1
    assert second_history.json()["total"] == 0
    assert second_history.json()["items"] == []


def test_wallet_transaction_history_pagination(client):
    token = register_and_login(
        client,
        "history-pagination@example.com",
    )

    for index, amount in enumerate(["100.00", "200.00", "300.00"]):
        response = client.post(
            "/api/v1/wallet/top-up",
            headers={
                "Authorization": f"Bearer {token}",
                "Idempotency-Key": f"history-page-{index:03d}",
            },
            json={"amount": amount},
        )

        assert response.status_code == 201

    first_page = client.get(
        "/api/v1/wallet/transactions?limit=2&offset=0",
        headers={"Authorization": f"Bearer {token}"},
    )

    second_page = client.get(
        "/api/v1/wallet/transactions?limit=2&offset=2",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert first_page.status_code == 200
    assert second_page.status_code == 200

    assert first_page.json()["total"] == 3
    assert len(first_page.json()["items"]) == 2

    assert second_page.json()["total"] == 3
    assert len(second_page.json()["items"]) == 1

    assert first_page.json()["items"][0]["amount"] == "300.00"
    assert first_page.json()["items"][1]["amount"] == "200.00"
    assert second_page.json()["items"][0]["amount"] == "100.00"


def test_wallet_transaction_history_rejects_invalid_pagination(client):
    token = register_and_login(
        client,
        "history-invalid-pagination@example.com",
    )

    headers = {"Authorization": f"Bearer {token}"}

    invalid_responses = [
        client.get(
            "/api/v1/wallet/transactions?limit=0",
            headers=headers,
        ),
        client.get(
            "/api/v1/wallet/transactions?limit=101",
            headers=headers,
        ),
        client.get(
            "/api/v1/wallet/transactions?offset=-1",
            headers=headers,
        ),
    ]

    for response in invalid_responses:
        assert response.status_code == 400
