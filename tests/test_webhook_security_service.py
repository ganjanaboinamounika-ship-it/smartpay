import pytest
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings
from app.services.webhook_security_service import (
    decrypt_webhook_secret,
    encrypt_webhook_secret,
    generate_webhook_secret,
    generate_webhook_signature,
    verify_webhook_signature,
)


@pytest.fixture
def valid_encryption_key(monkeypatch):
    key = Fernet.generate_key().decode("utf-8")
    monkeypatch.setattr(settings, "WEBHOOK_ENCRYPTION_KEY", key)
    return key


def test_generate_webhook_secret_returns_random_nonempty_values():
    first_secret = generate_webhook_secret()
    second_secret = generate_webhook_secret()

    assert first_secret
    assert second_secret
    assert first_secret != second_secret


def test_encrypt_and_decrypt_webhook_secret(valid_encryption_key):
    original_secret = generate_webhook_secret()

    encrypted_secret = encrypt_webhook_secret(original_secret)

    assert encrypted_secret != original_secret
    assert decrypt_webhook_secret(encrypted_secret) == original_secret


def test_encryption_uses_fernet_token(valid_encryption_key):
    original_secret = generate_webhook_secret()

    encrypted_secret = encrypt_webhook_secret(original_secret)

    decrypted = Fernet(valid_encryption_key.encode("utf-8")).decrypt(
        encrypted_secret.encode("utf-8")
    )

    assert decrypted.decode("utf-8") == original_secret


def test_decrypt_invalid_token_fails(valid_encryption_key):
    with pytest.raises(InvalidToken):
        decrypt_webhook_secret("not-a-valid-fernet-token")


def test_generate_webhook_signature_uses_sha256():
    payload = b'{"event":"payment.success","id":"evt_123"}'
    secret = "test-webhook-secret"

    signature = generate_webhook_signature(payload, secret)

    assert signature.startswith("sha256=")
    assert len(signature) == len("sha256=") + 64


def test_valid_webhook_signature_is_accepted():
    payload = b'{"event":"payment.success","id":"evt_123"}'
    secret = "test-webhook-secret"

    signature = generate_webhook_signature(payload, secret)

    assert verify_webhook_signature(payload, secret, signature) is True


def test_modified_payload_signature_is_rejected():
    original_payload = b'{"event":"payment.success","amount":100}'
    modified_payload = b'{"event":"payment.success","amount":999}'
    secret = "test-webhook-secret"

    signature = generate_webhook_signature(original_payload, secret)

    assert verify_webhook_signature(
        modified_payload,
        secret,
        signature,
    ) is False


def test_wrong_secret_signature_is_rejected():
    payload = b'{"event":"payment.success","id":"evt_123"}'

    signature = generate_webhook_signature(
        payload,
        "original-webhook-secret",
    )

    assert verify_webhook_signature(
        payload,
        "different-webhook-secret",
        signature,
    ) is False


@pytest.mark.parametrize(
    "invalid_signature",
    [
        "",
        "invalid-signature",
        "sha256=incorrect",
        "sha256=" + ("0" * 64),
    ],
)
def test_invalid_webhook_signatures_are_rejected(invalid_signature):
    payload = b'{"event":"payment.success","id":"evt_123"}'

    assert verify_webhook_signature(
        payload,
        "test-webhook-secret",
        invalid_signature,
    ) is False


def test_decrypt_secret_with_wrong_key_fails(valid_encryption_key, monkeypatch):
    original_secret = generate_webhook_secret()
    encrypted_secret = encrypt_webhook_secret(original_secret)

    wrong_key = Fernet.generate_key().decode("utf-8")
    monkeypatch.setattr(settings, "WEBHOOK_ENCRYPTION_KEY", wrong_key)

    with pytest.raises(InvalidToken):
        decrypt_webhook_secret(encrypted_secret)


def test_encrypt_with_invalid_fernet_key_fails(monkeypatch):
    monkeypatch.setattr(
        settings,
        "WEBHOOK_ENCRYPTION_KEY",
        "invalid-fernet-key",
    )

    with pytest.raises(ValueError):
        encrypt_webhook_secret("test-webhook-secret")
