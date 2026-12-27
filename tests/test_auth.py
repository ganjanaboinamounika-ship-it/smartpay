from app.core.security import hash_password
from app.models import (
    LedgerAccount,
    LedgerAccountType,
    User,
    UserRole,
    Wallet,
)
from app.api.dependencies import get_current_user
from app.core.jwt import create_access_token

from sqlalchemy import select
def test_register_user(client, db_session):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "newuser@example.com",
            "password": "Password123"
        }
    )

    assert response.status_code == 201
    assert response.json()["email"] == "newuser@example.com"
    assert response.json()["role"] == "CUSTOMER"

    user = db_session.scalar(
        select(User).where(User.email == "newuser@example.com")
    )
    assert user is not None

    wallet = db_session.scalar(
        select(Wallet).where(Wallet.user_id == user.id)
    )
    assert wallet is not None
    assert wallet.currency == "INR"
    assert wallet.status == "ACTIVE"

    ledger_account = db_session.scalar(
        select(LedgerAccount).where(
            LedgerAccount.wallet_id == wallet.id
        )
    )
    assert ledger_account is not None
    assert ledger_account.account_type == LedgerAccountType.WALLET.value

def test_duplicate_email_registration(client):
    data = {
        "email": "duplicate@example.com",
        "password": "Password123"
    }

    first = client.post("/api/v1/auth/register", json=data)
    second = client.post("/api/v1/auth/register", json=data)

    assert first.status_code == 201
    assert second.status_code == 409


def test_successful_login(client):
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "login@example.com",
            "password": "Password123"
        }
    )

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "login@example.com",
            "password": "Password123"
        }
    )

    assert response.status_code == 200
    assert response.json()["access_token"]
    assert response.json()["token_type"] == "bearer"


def test_invalid_password(client):
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "invalid@example.com",
            "password": "Password123"
        }
    )

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "invalid@example.com",
            "password": "WrongPass123"
        }
    )

    assert response.status_code == 401


def test_inactive_user_login(client, db_session):
    user = User(
        email="inactive@example.com",
        password_hash=hash_password("Password123"),
        role=UserRole.CUSTOMER,
        is_active=False,
    )

    db_session.add(user)
    db_session.commit()

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "inactive@example.com",
            "password": "Password123"
        }
    )

    assert response.status_code == 403


def test_get_current_user(client):
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "me@example.com",
            "password": "Password123"
        }
    )

    login = client.post(
        "/api/v1/auth/login",
        json={
            "email": "me@example.com",
            "password": "Password123"
        }
    )

    token = login.json()["access_token"]

    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 200
    assert response.json()["email"] == "me@example.com"


def test_get_current_user_without_token(client):
    response = client.get("/api/v1/auth/me")

    assert response.status_code == 401

def create_user_token(db_session, email, role):
    user = User(
        email=email,
        password_hash=hash_password("Password123"),
        role=role,
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    return create_access_token(
        user_id=user.id,
        role=user.role.value,
    )


def test_customer_can_access_customer_route(client):
    # Use the existing registration flow to create a customer.
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "rbac_customer@example.com",
            "password": "Password123",
        },
    )
    login = client.post(
        "/api/v1/auth/login",
        json={
            "email": "rbac_customer@example.com",
            "password": "Password123",
        },
    )
    token = login.json()["access_token"]

    response = client.get(
        "/api/v1/rbac/customer-test",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json()["role"] == "CUSTOMER"


def test_customer_cannot_access_admin_route(client):
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "rbac_customer_admin@example.com",
            "password": "Password123",
        },
    )
    login = client.post(
        "/api/v1/auth/login",
        json={
            "email": "rbac_customer_admin@example.com",
            "password": "Password123",
        },
    )
    token = login.json()["access_token"]

    response = client.get(
        "/api/v1/rbac/admin-test",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 403


def test_customer_cannot_access_fraud_analyst_route(client):
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "rbac_customer_fraud@example.com",
            "password": "Password123",
        },
    )
    login = client.post(
        "/api/v1/auth/login",
        json={
            "email": "rbac_customer_fraud@example.com",
            "password": "Password123",
        },
    )
    token = login.json()["access_token"]

    response = client.get(
        "/api/v1/rbac/fraud-analyst-test",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 403


def test_admin_can_access_admin_route(client, db_session):
    token = create_user_token(
        db_session,
        "rbac_admin@example.com",
        UserRole.ADMIN,
    )

    response = client.get(
        "/api/v1/rbac/admin-test",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json()["role"] == "ADMIN"


def test_admin_cannot_access_customer_route(client, db_session):
    token = create_user_token(
        db_session,
        "rbac_admin_customer@example.com",
        UserRole.ADMIN,
    )

    response = client.get(
        "/api/v1/rbac/customer-test",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 403


def test_fraud_analyst_can_access_fraud_analyst_route(
    client,
    db_session,
):
    token = create_user_token(
        db_session,
        "rbac_analyst@example.com",
        UserRole.FRAUD_ANALYST,
    )

    response = client.get(
        "/api/v1/rbac/fraud-analyst-test",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json()["role"] == "FRAUD_ANALYST"


def test_rbac_route_rejects_missing_token(client):
    response = client.get("/api/v1/rbac/admin-test")

    assert response.status_code == 401
def test_expired_access_token_is_rejected(client):
    from datetime import datetime, timedelta, timezone
    from jose import jwt
    from app.core.config import settings

    token = jwt.encode(
        {
            "sub": "1",
            "role": "CUSTOMER",
            "exp": datetime.now(timezone.utc) - timedelta(minutes=5),
        },
        settings.JWT_SECRET,
        algorithm="HS256",
    )

    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401


def test_tampered_access_token_is_rejected(client):
    token = create_access_token(user_id=1, role="CUSTOMER")
    parts = token.split(".")
    parts[2] = ("A" if parts[2][0] != "A" else "B") + parts[2][1:]
    tampered_token = ".".join(parts)

    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tampered_token}"},
    )

    assert response.status_code == 401


def test_access_token_without_subject_is_rejected(client):
    from datetime import datetime, timedelta, timezone
    from jose import jwt
    from app.core.config import settings

    token = jwt.encode(
        {
            "role": "CUSTOMER",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
        },
        settings.JWT_SECRET,
        algorithm="HS256",
    )

    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401
