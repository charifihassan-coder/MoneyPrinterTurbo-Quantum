"""Outbound URL validation and SSRF protection utilities."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import requests
from loguru import logger

from app.config import config

_ALLOWED_SCHEMES = ("http", "https")

# Cloud instance metadata endpoints and well-known internal metadata hostnames
# are always blocked, even when allow_private=True (e.g., for local Ollama/Kokoro).
_ALWAYS_BLOCKED_HOSTNAMES = frozenset(
    {
        "metadata.google.internal",
        "metadata.goog",
        "metadata",
        "instance-data",
        "instance-data.ec2.internal",
    }
)

_CLOUD_METADATA_NETWORKS = (
    ipaddress.ip_network("169.254.0.0/16"),  # AWS/GCP/Azure IPv4 link-local & metadata
    ipaddress.ip_network("fe80::/10"),  # IPv6 link-local
    ipaddress.ip_network("fd00:ec2::/32"),  # AWS IPv6 IMDS
    ipaddress.ip_network("100.100.100.200/32"),  # Alibaba Cloud metadata
)

_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")


class SSRFError(ValueError):
    """Raised when an outbound URL violates SSRF or redirect policy."""


def _normalize_ip(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        return ip_obj.ipv4_mapped
    return ip_obj


def is_blocked_ip(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address,
    *,
    allow_private: bool = False,
) -> bool:
    """Return True if *ip_obj* should be blocked for outbound HTTP requests."""
    normalized = _normalize_ip(ip_obj)

    # Always block cloud metadata, link-local, unspecified, and multicast targets.
    if (
        normalized.is_link_local
        or normalized.is_multicast
        or normalized.is_unspecified
    ):
        return True

    for network in _CLOUD_METADATA_NETWORKS:
        if normalized.version == network.version and normalized in network:
            return True

    if allow_private:
        return False

    if (
        normalized.is_loopback
        or normalized.is_private
        or normalized.is_reserved
    ):
        return True

    if isinstance(normalized, ipaddress.IPv4Address) and normalized in _CGNAT_NETWORK:
        return True

    return False


def _resolve_allow_private(allow_private: bool | None) -> bool:
    if allow_private is not None:
        return bool(allow_private)
    return bool(config.app.get("allow_private_urls", False))


def validate_outbound_url(
    url: str,
    *,
    allow_private: bool | None = None,
    allowed_schemes: tuple[str, ...] = _ALLOWED_SCHEMES,
    resolve_dns: bool = True,
) -> str:
    """Validate an outbound URL against SSRF rules and return the normalized URL."""
    if not isinstance(url, str) or not url.strip():
        raise SSRFError("outbound URL must be a non-empty string")

    cleaned = url.strip()
    try:
        parsed = urlsplit(cleaned)
    except ValueError as exc:
        raise SSRFError(f"malformed outbound URL: {exc}") from exc

    scheme = (parsed.scheme or "").lower()
    if scheme not in allowed_schemes:
        raise SSRFError(f"disallowed URL scheme: {scheme or '<empty>'}")

    hostname = (parsed.hostname or "").strip().rstrip(".").lower()
    if not hostname:
        raise SSRFError("outbound URL is missing a hostname")

    if hostname in _ALWAYS_BLOCKED_HOSTNAMES:
        raise SSRFError(f"blocked metadata hostname: {hostname}")

    effective_allow_private = _resolve_allow_private(allow_private)

    if not effective_allow_private and hostname in ("localhost", "localhost.localdomain"):
        raise SSRFError(f"blocked loopback hostname: {hostname}")

    # Check literal IP address first (no DNS needed).
    try:
        literal_ip = ipaddress.ip_address(hostname)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if is_blocked_ip(literal_ip, allow_private=effective_allow_private):
            raise SSRFError(f"blocked outbound IP address: {literal_ip}")
        return cleaned

    if resolve_dns:
        try:
            addr_infos = socket.getaddrinfo(
                hostname,
                parsed.port or (443 if scheme == "https" else 80),
                type=socket.SOCK_STREAM,
            )
        except OSError:
            # Offline/mocked tests or transient DNS failures are handled by
            # the HTTP client rather than turning unreachable domains into SSRF.
            addr_infos = []

        for info in addr_infos:
            sockaddr = info[4]
            if not sockaddr:
                continue
            raw_ip = sockaddr[0].split("%", 1)[0]
            try:
                resolved_ip = ipaddress.ip_address(raw_ip)
            except ValueError:
                continue
            if is_blocked_ip(resolved_ip, allow_private=effective_allow_private):
                raise SSRFError(
                    f"hostname {hostname!r} resolved to blocked IP {resolved_ip}"
                )

    return cleaned


def safe_request_with_validated_redirects(
    method: str,
    url: str,
    *,
    allow_private: bool | None = None,
    max_redirects: int = 5,
    preserve_auth_on_cross_origin: bool = False,
    **kwargs,
) -> requests.Response:
    """Execute an HTTP request while validating every redirect hop against SSRF.

    Also strips ``Authorization`` / ``Cookie`` headers if a redirect crosses
    origins unless *preserve_auth_on_cross_origin* is True.
    """
    current_url = validate_outbound_url(url, allow_private=allow_private)
    request_kwargs = dict(kwargs)
    request_kwargs["allow_redirects"] = False
    headers = dict(request_kwargs.get("headers") or {})
    if headers:
        request_kwargs["headers"] = headers

    for _ in range(max_redirects + 1):
        response = requests.request(method, current_url, **request_kwargs)
        if response.status_code not in (301, 302, 303, 307, 308):
            return response

        location = response.headers.get("Location")
        if not location:
            return response

        next_url = validate_outbound_url(
            urljoin(current_url, location),
            allow_private=allow_private,
        )
        old_origin = urlsplit(current_url)
        new_origin = urlsplit(next_url)
        cross_origin = (
            old_origin.scheme.lower(),
            (old_origin.hostname or "").lower(),
            old_origin.port,
        ) != (
            new_origin.scheme.lower(),
            (new_origin.hostname or "").lower(),
            new_origin.port,
        )
        if cross_origin and not preserve_auth_on_cross_origin and headers:
            headers = {
                k: v
                for k, v in headers.items()
                if k.lower() not in ("authorization", "cookie", "x-api-key")
            }
            request_kwargs["headers"] = headers
            logger.debug(
                f"stripped sensitive headers across redirect: {old_origin.hostname} -> {new_origin.hostname}"
            )

        response.close()
        current_url = next_url

    raise SSRFError(f"exceeded maximum redirects ({max_redirects}) for outbound request")
