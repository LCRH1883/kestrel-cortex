"""Peer address checks shared by local-only HTTP endpoints."""

import ipaddress

from django.conf import settings
from django.http import HttpRequest


def is_shared() -> bool:
    return bool(getattr(settings, "CASEORG_NETWORK_SHARE", False))


def _is_loopback_ip(raw_addr: str) -> bool:
    addr = (raw_addr or "").strip()
    if not addr:
        return False
    # Strip optional IPv6 brackets or port
    if addr.startswith("[") and "]" in addr:
        addr = addr[1 : addr.index("]")]
    elif addr.count(":") == 1 and "." in addr:
        addr = addr.split(":", 1)[0]
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return addr.lower() == "localhost"
    return ip.is_loopback


def is_loopback_request(request: HttpRequest) -> bool:
    """Return True only when the peer (and any forwarded client IP) is loopback.

    Never in the share process, where every request comes from another computer."""
    if is_shared():
        return False
    remote = request.META.get("REMOTE_ADDR", "")
    if not _is_loopback_ip(remote):
        return False
    forwarded = (request.META.get("HTTP_X_FORWARDED_FOR") or "").strip()
    if forwarded:
        first_hop = forwarded.split(",", 1)[0].strip()
        if not _is_loopback_ip(first_hop):
            return False
    return True
