"""``record``: write one activity-log row. It never raises into the caller.

The insert runs in its own savepoint, so a failure (say, the table is missing mid-upgrade) neither breaks the caller's
transaction nor its request; it is logged and dropped. Inside a caller's transaction the row commits or rolls back with
the action it describes, so the log never claims something that did not happen.

The request's IP address and browser (user agent) come from ``AuditContextMiddleware`` when there is a request;
jobs and management commands record without them.
"""

from __future__ import annotations

import contextvars
import ipaddress
import logging
from dataclasses import dataclass

from django.db import transaction

log = logging.getLogger(__name__)

MAX_DETAIL_STRING = 300


@dataclass(frozen=True)
class RequestInfo:
    ip: str | None
    user_agent: str


_request_info: contextvars.ContextVar[RequestInfo | None] = contextvars.ContextVar("audit_request", default=None)


def request_info(request) -> RequestInfo:
    meta = getattr(request, "META", {}) or {}
    # The proxy in front (Nginx) sets X-Real-IP; without one (desktop app) REMOTE_ADDR is the client.
    ip = (meta.get("HTTP_X_REAL_IP") or meta.get("REMOTE_ADDR") or "").strip()
    try:
        ip = str(ipaddress.ip_address(ip))
    except ValueError:
        ip = None
    return RequestInfo(ip=ip, user_agent=(meta.get("HTTP_USER_AGENT") or "")[:255])


def bind_request(request):
    """Remember this request's IP and browser for records written while it runs. Returns a token for ``unbind``."""
    return _request_info.set(request_info(request))


def unbind(token) -> None:
    _request_info.reset(token)


def _clean(value, depth: int = 0):
    """Keep detail small and JSON-safe: labels and ids, short strings, no nested blobs."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value[:MAX_DETAIL_STRING]
    if depth >= 3:
        return str(value)[:MAX_DETAIL_STRING]
    if isinstance(value, dict):
        return {str(k)[:60]: _clean(v, depth + 1) for k, v in list(value.items())[:50]}
    if isinstance(value, (list, tuple, set)):
        return [_clean(v, depth + 1) for v in list(value)[:50]]
    return str(value)[:MAX_DETAIL_STRING]


def _target(target) -> tuple[str, str, str]:
    """A model instance, a (type, id, label) tuple, or None."""
    if target is None:
        return "", "", ""
    if isinstance(target, tuple):
        kind, ident, name = (list(target) + ["", "", ""])[:3]
        return str(kind or "")[:60], str(ident or "")[:64], str(name or "")[:255]
    kind = getattr(target, "_meta", None)
    kind = kind.label_lower if kind is not None else type(target).__name__.lower()
    name = getattr(target, "label", None) or getattr(target, "code", None) or str(target)
    return kind[:60], str(getattr(target, "pk", "") or "")[:64], str(name)[:255]


def _actor(actor) -> tuple[object | None, str]:
    if actor is None or not getattr(actor, "is_authenticated", False):
        return None, ""
    return actor, actor.get_username()[:150]


def record(actor, action: str, *, target=None, proceeding=None, detail: dict | None = None, request=None,
           actor_label: str = ""):
    """Write one event. Returns the row, or None when it could not be written (never raises)."""
    try:
        from .models import AuditEvent

        user, name = _actor(actor)
        info = request_info(request) if request is not None else _request_info.get()
        kind, ident, name_of_target = _target(target)
        with transaction.atomic():
            return AuditEvent.objects.create(
                actor=user,
                actor_label=(name or actor_label)[:150],
                action=action[:60],
                target_type=kind,
                target_id=ident,
                target_label=name_of_target,
                proceeding=proceeding if getattr(proceeding, "pk", None) else None,
                proceeding_code=(getattr(proceeding, "code", "") or "")[:64],
                detail=_clean(detail or {}),
                ip=info.ip if info else None,
                user_agent=info.user_agent if info else "",
            )
    except Exception:  # noqa: BLE001 - the log must never break what it records
        log.exception("could not record activity %s", action)
        return None
