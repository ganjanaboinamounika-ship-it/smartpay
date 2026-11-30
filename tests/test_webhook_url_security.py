import ipaddress
import socket

import httpcore
import pytest

from app.services.webhook_url_service import validate_webhook_url
from app.workers.tasks import PinnedNetworkBackend


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/webhook",
        "https://example.com:8443/webhook",
        "https://user:password@example.com/webhook",
        "https://example.com/webhook#fragment",
        "https://localhost/webhook",
        "https://service.localhost/webhook",
        "https://printer.local/webhook",
        "https://127.0.0.1/webhook",
        "https://10.0.0.1/webhook",
        "https://192.168.1.10/webhook",
        "https://[::1]/webhook",
    ],
)
def test_rejects_unsafe_webhook_urls(url):
    with pytest.raises(ValueError):
        validate_webhook_url(url)


def make_dns_result(address):
    ip = ipaddress.ip_address(address)

    if ip.version == 4:
        return (
            socket.AF_INET,
            socket.SOCK_STREAM,
            socket.IPPROTO_TCP,
            "",
            (str(ip), 443),
        )

    return (
        socket.AF_INET6,
        socket.SOCK_STREAM,
        socket.IPPROTO_TCP,
        "",
        (str(ip), 443, 0, 0),
    )


def test_accepts_public_dns_addresses(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            make_dns_result("1.1.1.1"),
            make_dns_result("8.8.8.8"),
            make_dns_result("1.1.1.1"),
        ],
    )

    addresses = validate_webhook_url("https://example.com/webhook")

    assert set(addresses) == {
        ipaddress.ip_address("1.1.1.1"),
        ipaddress.ip_address("8.8.8.8"),
    }


def test_rejects_dns_with_private_address(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            make_dns_result("1.1.1.1"),
            make_dns_result("192.168.1.10"),
        ],
    )

    with pytest.raises(ValueError, match="public IP"):
        validate_webhook_url("https://example.com/webhook")


def test_rejects_dns_resolution_failure(monkeypatch):
    def fail_dns(*args, **kwargs):
        raise socket.gaierror("simulated DNS failure")

    monkeypatch.setattr(socket, "getaddrinfo", fail_dns)

    with pytest.raises(ValueError, match="could not be resolved"):
        validate_webhook_url("https://example.com/webhook")


def test_pinned_backend_connects_to_approved_ip(monkeypatch):
    calls = []
    expected_connection = object()

    def fake_connect_tcp(
        self,
        host,
        port,
        timeout=None,
        local_address=None,
        socket_options=None,
    ):
        calls.append((host, port))
        return expected_connection

    monkeypatch.setattr(
        httpcore.SyncBackend,
        "connect_tcp",
        fake_connect_tcp,
    )

    backend = PinnedNetworkBackend(
        "example.com",
        [ipaddress.ip_address("93.184.216.34")],
    )

    result = backend.connect_tcp(
        host=b"example.com",
        port=443,
    )

    assert result is expected_connection
    assert calls == [("93.184.216.34", 443)]


def test_pinned_backend_rejects_unexpected_hostname():
    backend = PinnedNetworkBackend(
        "example.com",
        [ipaddress.ip_address("93.184.216.34")],
    )

    with pytest.raises(httpcore.ConnectError, match="Unexpected"):
        backend.connect_tcp(
            host=b"attacker.example",
            port=443,
        )


def test_pinned_backend_requires_approved_addresses():
    with pytest.raises(ValueError, match="No approved"):
        PinnedNetworkBackend("example.com", [])
