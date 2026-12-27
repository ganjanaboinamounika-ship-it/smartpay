# SmartPay – Smart Payment & Fraud Detection API

A secure payment processing simulation and fraud detection platform built using **FastAPI, Python, PostgreSQL, Redis, RabbitMQ, Celery, React, and Vite**.

SmartPay demonstrates secure authentication, payment processing, fraud risk assessment, idempotency, wallet management, asynchronous webhook delivery, and automatic recovery.

**Project Type:** Educational / Academic Full-Stack Project  
**Version:** 1.0.0  
**Status:** Implemented and deployed

---

## 1. Project Overview

SmartPay is a digital payment processing simulation designed to demonstrate how modern payment systems handle transactions securely and reliably.

The application allows users to register, authenticate, manage their wallets, create payments, and view payment history. It incorporates fraud detection mechanisms to assess transaction risk and prevent suspicious activities.

**Fraud dashboard limitation:** The current frontend fraud dashboard displays browser-local payment history, not all transactions stored in the database. Fraud monitoring is an educational simulation.

The platform also implements idempotency protection, asynchronous webhook notifications, automatic retry handling, and recovery mechanisms to improve payment reliability.

## 2. Key Features

### Authentication and Security
- User registration and login.
- JWT-based authentication.
- Argon2 password hashing.
- Role-Based Access Control (RBAC).
- Authentication rate limiting.
- Secure environment configuration.

### Payment and Wallet Management
- Payment creation and verification.
- Wallet balance management.
- Payment history tracking.
- Payment transaction processing.
- Idempotency protection against duplicate payments.
- PostgreSQL transaction management.

### Fraud Detection
- Fraud risk scoring.
- Transaction risk assessment.
- Fraud detection rules.
- Risk-level classification.

### Asynchronous Processing
- Redis caching and rate limiting.
- RabbitMQ message broker.
- Celery background task processing.
- Webhook registration and delivery.
- Automatic webhook retry and recovery.
- Payment and webhook delivery tracking.

### Development and Deployment
- RESTful API architecture.
- Swagger/OpenAPI documentation.
- Alembic database migrations.
- Automated backend testing.
- Docker Compose infrastructure.
- React-based frontend.
- Production deployment.

## 3. Technology Stack

| Component | Technology |
|---|---|
| Backend | Python, FastAPI |
| Frontend | React, Vite |
| Styling | Tailwind CSS |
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
| Deployment | Render |
| Version Control | Git, GitHub |

## 4. System Architecture

```text
             User / React Frontend
                      |
                      v
                FastAPI Backend
                      |
          +-----------+-----------+
          |           |           |
          v           v           v
      PostgreSQL    Redis     Fraud Engine
          |
          v
      Payment Processing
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

## 5. Project Structure

```text
smartpay/
│
├── app/
│   ├── api/
│   │   └── v1/
│   ├── core/
│   ├── models/
│   ├── schemas/
│   ├── services/
│   ├── workers/
│   └── main.py
│
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   ├── context/
│   │   ├── pages/
│   │   └── services/
│   └── package.json
│
├── tests/
├── alembic/
├── requirements.txt
├── docker-compose.yml
├── pytest.ini
├── README.md
└── .env.example
```

## 6. API Endpoints

Base URL: `http://127.0.0.1:8000`

### Authentication

| Method | Endpoint |
|---|---|
| POST | `/api/v1/auth/register` |
| POST | `/api/v1/auth/login` |
| GET | `/api/v1/auth/me` |

### Payments

| Method | Endpoint |
|---|---|
| POST | `/api/v1/payments/create` |
| POST | `/api/v1/payments/verify` |
| GET | `/api/v1/payments/{payment_id}` |

Payment creation requires an `Idempotency-Key` request header.

**Production payment limitation:** SmartPay currently operates as a payment simulation. Real UPI, card, and net-banking gateway integration is not configured. Mock payment verification is disabled in production, so creating a payment record does not mean that an actual payment has been completed.

### Wallet

| Method | Endpoint |
|---|---|
| GET | `/api/v1/wallet/balance` |
| POST | `/api/v1/wallet/top-up` |
| POST | `/api/v1/wallet/transfer` |
| GET | `/api/v1/wallet/transactions` |

**Wallet UI limitation:** Wallet balance, top-up, transfer, and transaction APIs are documented in the backend. The current production frontend does not yet provide a wallet top-up page.

### Webhooks

| Method | Endpoint |
|---|---|
| POST | `/api/v1/webhooks` |
| GET | `/api/v1/webhooks` |
| POST | `/api/v1/webhooks/{endpoint_id}/deactivate` |
| GET | `/api/v1/webhooks/deliveries` |
| GET | `/api/v1/webhooks/deliveries/{delivery_id}` |
| POST | `/api/v1/webhooks/deliveries/{delivery_id}/retry` |

### Role-Based Access Control (RBAC)

| Method | Endpoint |
|---|---|
| GET | `/api/v1/rbac/customer-test` |
| GET | `/api/v1/rbac/admin-test` |
| GET | `/api/v1/rbac/fraud-analyst-test` |

### Health Checks

| Method | Endpoint |
|---|---|
| GET | `/health` |
| GET | `/health/ready` |

### Development-Only Endpoints

| Method | Endpoint |
|---|---|
| POST | `/mock-gateway/payment` |
| GET | `/health/redis` |
| GET | `/health/db` |

The mock gateway and additional Redis/database health endpoints are registered only in development mode.

## 7. Installation and Setup

### Prerequisites

- Python 3.14 or compatible version.
- Node.js and npm.
- PostgreSQL.
- Redis.
- RabbitMQ.
- Docker Desktop.
- Git.

### Clone the Repository

```powershell
git clone https://github.com/ganjanaboinamounika-ship-it/smartpay.git
cd smartpay
```

### Backend Setup

Create a virtual environment:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

Install dependencies:

```powershell
pip install -r requirements.txt
```

### Frontend Setup

```powershell
cd frontend
npm install
cd ..
```

### Environment Configuration

Create a `.env` file using `.env.example` as a reference.

Configure the required:

- PostgreSQL database settings.
- Redis connection.
- RabbitMQ connection.
- JWT secret.
- Webhook encryption settings.
- Frontend URL.

Never commit `.env` or actual secret credentials to GitHub.

### Start Infrastructure

```powershell
docker compose up -d
```

### Database Migrations

```powershell
.\venv\Scripts\python.exe -m alembic upgrade head
```

SmartPay uses separate PostgreSQL roles for runtime operations, migrations, and isolated testing.

## 8. Running the Application

Run each service in a separate PowerShell terminal.

### Terminal 1 – FastAPI Backend

```powershell
.\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### Terminal 2 – Celery Worker

```powershell
.\venv\Scripts\celery.exe -A app.workers.celery_app:celery_app worker --loglevel=info --pool=solo
```

### Terminal 3 – Celery Beat

```powershell
.\venv\Scripts\celery.exe -A app.workers.celery_app:celery_app beat --loglevel=info
```

### Terminal 4 – React Frontend

```powershell
cd frontend
npm run dev
```

### API Documentation

Open:

http://127.0.0.1:8000/docs

API documentation is available in development mode. Production API documentation is disabled.

## 9. Testing

Run the complete backend test suite:

```powershell
.\venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
```

Run PostgreSQL concurrency testing:

```powershell
.\venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --run-postgres tests/test_payment_idempotency_concurrency.py
```

Run frontend lint:

```powershell
cd frontend
npm run lint
```

Build the frontend:

```powershell
npm run build
```

### Latest Verification Results

| Verification | Result |
|---|---|
| Backend automated tests | 255 passed, 5 skipped |
| PostgreSQL concurrency test | 1 passed |
| Frontend ESLint | Passed |
| Frontend production build | Passed |
| Production backend health | Healthy |
| Production frontend | HTTP 200 |
| User registration and login | Verified |
| Wallet balance and history | Verified |
| Payment record creation and history | Verified |
| Real payment gateway settlement | Not configured |
| Logout and login | Verified |

## 10. Webhook Integration

SmartPay supports asynchronous webhook notifications for payment events.

### Supported Events

| Event | Description |
|---|---|
| `payment.success` | Payment verification completed successfully. |
| `payment.failed` | Payment verification resulted in failure. |

### Webhook Request Headers

| Header | Description |
|---|---|
| `Content-Type` | `application/json` |
| `X-SmartPay-Event` | Event type |
| `X-SmartPay-Event-ID` | Unique event identifier |
| `X-SmartPay-Signature` | HMAC-SHA256 signature |

### Signature Verification

SmartPay signs webhook request bodies using HMAC-SHA256.

The signature format is:

```text
sha256=<hexadecimal_digest>
```

Receiving applications should verify the signature against the original request body using a constant-time comparison.

### Duplicate Event Handling

Webhook notifications may be delivered more than once because of retry and recovery mechanisms.

Receiving applications should maintain a record of processed event IDs and avoid processing the same event multiple times.

### Retry and Recovery

- Successful HTTP 2xx responses acknowledge delivery.
- Failed deliveries are retried automatically.
- Delivery attempts are limited by the configured maximum.
- Retry delays use exponential backoff.
- Expired processing leases are recovered.
- Manual retry is supported subject to retry limits.

## 11. Security Considerations

SmartPay implements:

- JWT-based authentication.
- Argon2 password hashing.
- Role-based authorization.
- Authentication rate limiting.
- Production secret validation.
- Payment idempotency.
- Webhook signature verification.
- Encrypted webhook secrets.
- Safe error handling.
- Database transaction management.
- Restricted production API documentation.

**Security Disclaimer:** SmartPay is an educational payment simulation. It is not a real payment processor and is not certified for PCI DSS compliance. Additional security audits, payment gateway integration, and operational controls would be required before any real-world financial use.

## 12. Live Deployment

SmartPay is deployed using Render.

| Component | Deployment |
|---|---|
| Frontend | [Open SmartPay](https://smartpay-frontend-06te.onrender.com) |
| Backend | [Backend Health](https://smartpay-api-pk8b.onrender.com/health) |
| Source Code | [GitHub Repository](https://github.com/ganjanaboinamounika-ship-it/smartpay) |

## 13. Project Status

**Core implementation, testing, and production verification completed.**

- Authentication and authorization – Completed.
- Payment processing simulation – Completed.
- Wallet management – Completed.
- Fraud detection – Implemented.
- Payment idempotency – Implemented.
- Redis and RabbitMQ integration – Verified.
- Celery background processing – Verified.
- Webhook delivery and recovery – Verified.
- Backend automated testing – Verified.
- Frontend validation – Verified.
- Production deployment – Verified.
- End-to-end application workflow – Verified.

## 14. Future Enhancements

- Integration with a real payment gateway.
- Advanced machine-learning-based fraud detection.
- Enhanced transaction analytics.
- Additional monitoring and alerting.
- Expanded automated security testing.

## 15. License

This project is developed for educational and academic purposes.

---

**Developed as a Smart Payment and Fraud Detection API project.**