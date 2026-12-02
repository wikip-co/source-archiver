from __future__ import annotations

import socket
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.request import Request

import pytest

from source_archiver.errors import UnsafeURLError
from source_archiver.url_safety import (
    PublicRedirectHandler,
    make_playwright_route_guard,
    validate_public_url,
)


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.1",
        "172.16.0.5",
        "192.168.1.1",
        "169.254.169.254",
        "::1",
        "fc00::1",
        "0.0.0.0",
        "224.0.0.1",
    ],
)
def test_non_public_addresses_rejected(address: str) -> None:
    with (
        patch(
            "socket.getaddrinfo",
            return_value=[(socket.AF_INET, 1, 6, "", (address, 443))],
        ),
        pytest.raises(UnsafeURLError, match="non-public"),
    ):
        validate_public_url("https://example.org/article")


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.org/paper.pdf",
        "http://user:pass@example.org",
        "http://user@example.org",
        "http:///missing-host",
    ],
)
def test_bad_schemes_and_credentials_rejected_without_dns(url: str) -> None:
    with patch("socket.getaddrinfo") as dns, pytest.raises(UnsafeURLError):
        validate_public_url(url)
    dns.assert_not_called()


def test_mixed_public_and_private_dns_rejected() -> None:
    with (
        patch(
            "socket.getaddrinfo",
            return_value=[(2, 1, 6, "", (ip, 443)) for ip in ("93.184.216.34", "10.0.0.1")],
        ),
        pytest.raises(UnsafeURLError),
    ):
        validate_public_url("https://example.org")


def test_public_host_accepted() -> None:
    with patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443))]):
        assert validate_public_url("https://example.org/paper") == "https://example.org/paper"


def test_redirect_to_metadata_ip_blocked() -> None:
    with (
        patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("169.254.169.254", 80))]),
        pytest.raises(UnsafeURLError),
    ):
        PublicRedirectHandler().redirect_request(
            Request("https://example.org/a.pdf"),
            None,
            302,
            "",
            {},
            "http://169.254.169.254/latest/meta-data",
        )


def test_playwright_route_guard_allows_inline_and_public_blocks_private() -> None:
    guard = make_playwright_route_guard()

    # Inline data URI allowed without DNS
    inline_route = MagicMock(request=SimpleNamespace(url="data:image/png;base64,AAAA"))
    guard(inline_route)
    inline_route.continue_.assert_called_once()
    inline_route.abort.assert_not_called()

    # Public URL allowed
    pub_route = MagicMock(request=SimpleNamespace(url="https://example.org/style.css"))
    with patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443))]):
        guard(pub_route)
    pub_route.continue_.assert_called_once()
    pub_route.abort.assert_not_called()

    # Loopback URL aborted
    priv_route = MagicMock(request=SimpleNamespace(url="http://127.0.0.1:8080/secret"))
    with patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("127.0.0.1", 8080))]):
        guard(priv_route)
    priv_route.abort.assert_called_once_with("blockedbyclient")
    priv_route.continue_.assert_not_called()
