"""Public acquisition URL validation (SSRF defense in depth)."""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .errors import UnsafeURLError

SAFE_INLINE_SCHEMES = frozenset({"data", "blob", "about"})


def validate_public_url(url: str) -> str:
    """Validate that a URL is HTTP(S) without embedded credentials and resolves only to public IPs."""
    parsed = urlsplit(url)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise UnsafeURLError(
            "Acquisition requires an HTTP(S) URL without embedded credentials"
        )

    try:
        addresses = socket.getaddrinfo(
            parsed.hostname,
            parsed.port or (443 if parsed.scheme == "https" else 80),
            type=socket.SOCK_STREAM,
        )
    except OSError as exc:
        raise UnsafeURLError(
            f"Acquisition hostname could not be resolved: {parsed.hostname}"
        ) from exc

    ips = [ipaddress.ip_address(address[4][0]) for address in addresses]
    if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
        raise UnsafeURLError(
            f"Acquisition URL resolves to a non-public address: {parsed.hostname}"
        )
    return url


class PublicRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def public_urlopen(request: Request, *, timeout: float = 30.0):
    """Open a urllib Request after validating the URL and every redirect target."""
    validate_public_url(request.full_url)
    return build_opener(PublicRedirectHandler()).open(request, timeout=timeout)


def make_playwright_route_guard(
    validator: Callable[[str], str] = validate_public_url,
) -> Callable[[Any], None]:
    """Return a Playwright route callback that aborts requests targeting non-public endpoints."""

    def _guard(route: Any) -> None:
        url = str(getattr(route.request, "url", "") or "")
        scheme = urlsplit(url).scheme.lower()
        if scheme in SAFE_INLINE_SCHEMES:
            route.continue_()
            return
        try:
            validator(url)
        except UnsafeURLError:
            route.abort("blockedbyclient")
            return
        route.continue_()

    return _guard
