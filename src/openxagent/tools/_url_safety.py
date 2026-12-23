"""SSRF egress URL validation and local reference-image path confinement helpers."""

from __future__ import annotations

import ipaddress
from pathlib import Path
import socket
from urllib.parse import urlparse

_BLOCKED_HOSTNAMES: frozenset[str] = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata",
        "metadata.google.internal",
        "metadata.goog",
        "instance-data",
    }
)
_BLOCKED_HOST_SUFFIXES: tuple[str, ...] = (
    ".localhost",
    ".local",
    ".internal",
)


def _is_public_ip(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True iff *addr* is globally routable (not loopback, private, link-local, etc.)."""
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return _is_public_ip(addr.ipv4_mapped)
    return bool(
        addr.is_global
        and not addr.is_private
        and not addr.is_loopback
        and not addr.is_link_local
        and not addr.is_multicast
        and not addr.is_reserved
        and not addr.is_unspecified
    )


def _parse_https_host_port(url: str) -> tuple[str, str, int]:
    """Validate URL syntax, HTTPS scheme, and absence of credentials; return (url, host, port)."""
    cleaned = url.strip()
    if not cleaned:
        msg = "Egress URL must not be empty"
        raise ValueError(msg)
    if any(ch in cleaned for ch in ("\r", "\n", "\x00", "\\")) or any(
        ch.isspace() for ch in cleaned
    ):
        msg = f"Egress URL contains disallowed whitespace or control characters: {cleaned!r}"
        raise ValueError(msg)

    parsed = urlparse(cleaned)
    if parsed.scheme.lower() != "https":
        msg = f"Egress URL must use https:// scheme (got {parsed.scheme!r})"
        raise ValueError(msg)
    if parsed.username is not None or parsed.password is not None:
        msg = "Egress URL must not contain embedded credentials"
        raise ValueError(msg)

    try:
        port = parsed.port or 443
    except ValueError as exc:
        msg = f"Egress URL contains an invalid port: {cleaned!r}"
        raise ValueError(msg) from exc

    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        msg = "Egress URL must specify a hostname"
        raise ValueError(msg)
    if host in _BLOCKED_HOSTNAMES or host.endswith(_BLOCKED_HOST_SUFFIXES):
        msg = f"Egress URL host '{host}' is blocked"
        raise ValueError(msg)
    return cleaned, host, port


def _validate_resolved_ips(host: str, port: int) -> None:
    """Resolve *host* via DNS and verify every returned IP address is globally routable."""
    try:
        addr_infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        msg = f"Egress URL host '{host}' failed DNS resolution: {exc}"
        raise ValueError(msg) from exc

    if not addr_infos:
        msg = f"Egress URL host '{host}' resolved to no addresses"
        raise ValueError(msg)

    for _family, _socktype, _proto, _canonname, sockaddr in addr_infos:
        ip_text = str(sockaddr[0]).split("%", 1)[0]
        try:
            resolved_ip = ipaddress.ip_address(ip_text)
        except ValueError as exc:
            msg = f"Egress URL host '{host}' returned unparseable IP {ip_text!r}"
            raise ValueError(msg) from exc
        if not _is_public_ip(resolved_ip):
            msg = f"Egress URL host '{host}' resolved to non-public IP {resolved_ip}"
            raise ValueError(msg)


def validate_egress_url(url: str) -> str:
    """Validate that *url* is a safe public ``https://`` egress target (SSRF defense).

    Enforces ``https://`` only, rejects empty/embedded-credential URLs and
    internal hostnames, resolves DNS via :func:`socket.getaddrinfo`, and
    verifies every resolved IP satisfies ``ip.is_global`` (blocking loopback,
    link-local/metadata, RFC1918, ULA, multicast, reserved, and unspecified
    ranges).

    Args:
        url: Remote media download URL to validate.

    Returns:
        The stripped, validated HTTPS URL.

    Raises:
        ValueError: If *url* is malformed, uses a disallowed scheme, contains
            credentials, cannot be resolved, or resolves to a non-public IP.
    """
    cleaned, host, port = _parse_https_host_port(url)

    try:
        literal_ip = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if not _is_public_ip(literal_ip):
            msg = f"Egress URL target IP {literal_ip} is not globally routable"
            raise ValueError(msg)
        return cleaned

    _validate_resolved_ips(host, port)
    return cleaned


def resolve_safe_local_reference(raw_uri: str, allowed_dir: Path) -> Path:
    """Confine a local reference-image URI/path strictly within *allowed_dir*.

    Resolves symlinks and ``..`` segments before checking containment so
    directory traversal and symlink escapes cannot read arbitrary files on disk.

    Args:
        raw_uri: Local file path or ``file://`` URI.
        allowed_dir: Directory to confine reads within (e.g., ``drafts_dir``).

    Returns:
        Resolved :class:`Path` confirmed to reside inside *allowed_dir*.

    Raises:
        ValueError: If *raw_uri* is empty, contains null bytes, or resolves
            outside *allowed_dir*.
    """
    cleaned = raw_uri.strip()
    if cleaned.startswith("file://"):
        cleaned = cleaned.removeprefix("file://")
    if not cleaned or "\x00" in cleaned:
        msg = f"Invalid local reference image path: {raw_uri!r}"
        raise ValueError(msg)

    allowed_root = allowed_dir.resolve()
    try:
        candidate = Path(cleaned).resolve()
    except OSError as exc:
        msg = f"Failed to resolve local reference image path: {raw_uri!r}"
        raise ValueError(msg) from exc

    if not candidate.is_relative_to(allowed_root) or candidate == allowed_root:
        msg = f"Local reference image path escapes allowed directory '{allowed_root}': {raw_uri!r}"
        raise ValueError(msg)

    return candidate
