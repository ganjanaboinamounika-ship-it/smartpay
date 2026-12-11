# SMARTPAY - Smart Payment & Fraud Detection API

A backend payment processing simulation and fraud detection platform built using **Python, FastAPI, PostgreSQL, Redis, RabbitMQ, and Celery**.

SmartPay demonstrates secure authentication, payment verification, fraud risk scoring, asynchronous webhook delivery, retry handling, and automated recovery.

> **Project type:** Educational / Academic Backend Project
> **Version:** 1.0.0

## 1. Project Overview

SmartPay simulates a digital payment processing platform that allows users to create and verify payments while applying fraud detection and risk assessment.

The platform also supports asynchronous webhook notifications, automatic retry handling, and recovery of pending webhook deliveries.

## 2. Key Features

- User registration and login
- JWT-based authentication
- Argon2 password hashing
- Role-based access control (RBAC)
- Payment creation and verification
- Mock payment gateway integration
- Fraud detection and risk scoring
- Idempotency protection
- Redis caching and rate limiting
- RabbitMQ message broker
- Celery background task processing
- Webhook registration and delivery
- Automatic webhook retry and recovery
- Payment and webhook delivery tracking
- PostgreSQL database integration
- Alembic database migrations
- Swagger/OpenAPI documentation
- Automated API testing
- Docker Compose infrastructure

## 3. Technology Stack

| Component | Technology |
|---|---|
| Backend | Python, FastAPI |
| Database | PostgreSQL |
| ORM | SQLAlchemy |
| Migrations | Alembic |
| Authentication | JWT |
| Password Security | Argon2 |
| Cache | Redis |
| Message Broker | RabbitMQ |
| Background Tasks | Celery |
| API Documentation | Swagger / OpenAPI |
| Testing | Pytest, HTTPX |
| Containerization | Docker, Docker Compose |

## 4. System Architecture

```text
                 Client / Swagger UI
                         |
                         v
                  FastAPI Backend
                         |
          +--------------+--------------+
          |              |              |
          v              v              v
      PostgreSQL       Redis        Fraud Engine
          |                             |
          +--------------+--------------+
                         |
                         v
                   RabbitMQ
                         |
                         v
                   Celery Worker
                         |
                         v
                 Webhook Delivery
                         |
                         v
                  External Receiver
```

Celery Beat periodically schedules pending webhook recovery tasks.

## 5. API Endpoints

### Authentication

| Method | Endpoint |
|---|---|
| POST | `/api/v1/auth/register` |
| POST | `/api/v1/auth/login` |
| GET | `/api/v1/auth/me` |

### Role-Based Access Control

| Method | Endpoint |
|---|---|
| GET | `/api/v1/rbac/customer-test` |
| GET | `/api/v1/rbac/admin-test` |
| GET | `/api/v1/rbac/fraud-analyst-test` |

### Payments

| Method | Endpoint |
|---|---|
| POST | `/api/v1/payments/create` |
| POST | `/api/v1/payments/verify` |
| GET | `/api/v1/payments/{payment_id}` |

### Webhooks

| Method | Endpoint |
|---|---|
| GET | `/api/v1/webhooks` |
| POST | `/api/v1/webhooks` |
| POST | `/api/v1/webhooks/{endpoint_id}/deactivate` |
| GET | `/api/v1/webhooks/deliveries` |
| GET | `/api/v1/webhooks/deliveries/{delivery_id}` |
| POST | `/api/v1/webhooks/deliveries/{delivery_id}/retry` |

### Health Checks

| Method | Endpoint |
|---|---|
| GET | `/health` |
| GET | `/health/redis` |

### Development Mock Gateway

| Method | Endpoint |
|---|---|
| POST | `/mock-gateway/payment` |

The mock gateway is available only in development and testing environments.

## 6. Installation and Setup

### Prerequisites

- Python 3.14 or compatible version
- PostgreSQL
- Redis
- RabbitMQ
- Docker Desktop
- Git

### Clone the repository

```powershell
git clone YOUR_GITHUB_REPOSITORY_URL
cd smartpay
```

### Create a virtual environment

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

### Install dependencies

```powershell
pip install -r requirements.txt
```

### Configure environment variables

Create a `.env` file using `.env.example` as a reference.

Configure the required database, Redis, RabbitMQ, JWT, and webhook settings.

Never commit `.env` or actual secrets to GitHub.

### Start infrastructure

```powershell
docker compose up -d
```

### PostgreSQL database roles

SmartPay uses separate PostgreSQL roles with different permissions:

- `smartpay_runtime`: API and Celery application operations.
- `smartpay_migrator`: Alembic database schema migrations.
- `smartpay_tester`: isolated PostgreSQL integration tests.

Configure `DATABASE_URL`, `MIGRATION_DATABASE_URL`, and
`TEST_DATABASE_URL` in your local `.env` file using `.env.example`.

### Run database migrations

Alembic uses `MIGRATION_DATABASE_URL` for schema changes. If it is
unset, Alembic falls back to `DATABASE_URL`.

Run migrations from the project root:

```powershell
.\venv\Scripts\python.exe -m alembic upgrade head
```

For Render deployments, application services should use the
`smartpay_runtime` connection through `DATABASE_URL`. Do not add
`MIGRATION_DATABASE_URL` to the API or Celery service environments.
Run migrations separately as a controlled operator task using the
`smartpay_migrator` credentials from a trusted environment.

## 7. Running the Application

Keep each service running in a separate PowerShell terminal.

### Terminal 1 – FastAPI

```powershell
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### Terminal 2 – Celery Worker

```powershell
celery -A app.workers.celery_app:celery_app worker --loglevel=info --pool=solo
```

### Terminal 3 – Celery Beat

```powershell
celery -A app.workers.celery_app:celery_app beat --loglevel=info
```

### API Documentation

Open:

http://127.0.0.1:8000/docs

## 8. Testing

Run the complete test suite:

```powershell
.\venv\Scripts\python.exe -m pytest -q
```

Run PostgreSQL integration tests against the isolated test database:

```powershell
.\venv\Scripts\python.exe -m pytest .\tests\test_postgres_integration.py -v --run-postgres
```

The PostgreSQL test configuration uses `TEST_DATABASE_URL` and the
dedicated `smartpay_tester` role. Keep test credentials separate
from runtime and migration credentials.

Latest full-suite verification:

```text
176 passed, 4 skipped, 1 warning
```

Verify the database migration revision:

```powershell
.\venv\Scripts\python.exe -m alembic current
.\venv\Scripts\python.exe -m alembic heads
```

Both should display the same migration revision.

## 9. Verified Project Results

| Verification | Result |
|---|---|
| Automated tests | 176 passed, 4 skipped |
| PostgreSQL | Connected |
| Redis | Connected |
| RabbitMQ | Connected |
| Celery Worker | Started successfully |
| Celery Beat | Scheduled tasks successfully |
| Payment creation | HTTP 201 |
| Payment verification | HTTP 200 |
| Webhook registration | HTTP 201 |
| Webhook delivery | HTTP 200 |
| Webhook recovery task | Successful |

### Successful Payment Example

- Payment ID: 45
- Amount: INR 100.00
- Payment method: UPI
- Status: SUCCESS
- Fraud score: 0
- Risk level: LOW

### Successful Webhook Example

- Event: `payment.success`
- Delivery status: DELIVERED
- HTTP response: 200
- Delivery attempts: 1
- Maximum attempts: 5

## 10. Webhook Integration Guide

### Supported Events

SmartPay currently supports these webhook events:

| Event | Description |
|---|---|
| `payment.success` | Payment verification completed successfully. |
| `payment.failed` | Payment verification resulted in failure. |

### Webhook Request Headers

SmartPay sends webhook notifications using HTTP POST with JSON payloads.

| Header | Description |
|---|---|
| `Content-Type` | `application/json` |
| `X-SmartPay-Event` | Event type, such as `payment.success`. |
| `X-SmartPay-Event-ID` | Unique identifier for the event. |
| `X-SmartPay-Signature` | HMAC-SHA256 signature of the exact request body. |

### Signature Verification

Each webhook endpoint receives a unique signing secret during registration.

SmartPay signs the exact JSON request-body bytes using HMAC-SHA256.

The signature format is:

`sha256=<hexadecimal_digest>`

The receiving application should:

1. Read the raw HTTP request body without modifying or re-serializing it.
2. Calculate the HMAC-SHA256 digest using the endpoint's signing secret.
3. Compare the calculated signature with `X-SmartPay-Signature` using a constant-time comparison.
4. Reject requests with missing or invalid signatures.

Never expose or log webhook signing secrets.

### Duplicate Event Handling

Webhook delivery uses retries and automatic recovery. Therefore, the same event may reach a receiver more than once.

Receivers should:

1. Read the unique event ID from `X-SmartPay-Event-ID` or the payload's `id`.
2. Store processed event IDs in persistent storage.
3. Process an event only if its ID has not already been processed.
4. Return a successful HTTP response for an already-processed event.

This provides receiver-side idempotency and prevents duplicate business operations.

### Delivery and Retry Behavior

- SmartPay considers any HTTP `2xx` response successful.
- Failed delivery attempts are retried automatically.
- Each delivery has a maximum of 5 automatic attempts by default.
- Retry delays use exponential backoff, starting at 30 seconds and capped at 300 seconds.
- Expired worker processing leases are recovered automatically.
- Failed deliveries can also be retried manually through the API, subject to retry limits.

A successful HTTP response acknowledges receipt; it does not guarantee that the receiver completed its own downstream business processing.

### Example Event Payload

```json
{
  "id": "evt_example",
  "type": "payment.success",
  "created_at": "2026-12-11T10:00:00Z",
  "data": {
    "payment": {
      "id": 45,
      "transaction_id": "txn_example",
      "amount": "100.00",
      "currency": "INR",
      "payment_method": "UPI",
      "status": "SUCCESS",
      "gateway_transaction_id": null,
      "fraud_score": 0,
      "risk_level": "LOW"
    }
  }
}
```

The example values are illustrative. Actual event payload values depend on the payment.
## 11. Security Considerations

- JWT-based authentication
- Argon2 password hashing
- Role-based authorization
- Production secret validation
- Environment-based mock gateway restriction
- Idempotency protection
- Webhook delivery tracking
- Retry and recovery mechanisms

**Important:** SmartPay is an educational payment simulation. It is not a real payment processor and is not certified for PCI DSS compliance. Production use would require additional security audits, gateway integration, and operational controls.

## 12. Project Status

**Core backend implementation and initial verification completed.**

- Authentication and authorization – Completed
- Payment processing simulation – Completed
- Fraud detection – Implemented
- Idempotency – Implemented
- Redis and RabbitMQ integration – Verified
- Celery background processing – Verified
- Webhook delivery – Verified
- Automatic recovery scheduling – Verified
- Automated testing – 44 tests passed
- Deployment preparation – Pending

## 13. License

This project is developed for educational and academic purposes.
