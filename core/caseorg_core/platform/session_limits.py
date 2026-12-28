"""Automatic sign-out: after a chosen idle time, and after a maximum length (Settings → Account).

Which sessions count:
- Only browser sessions of the server edition that started since this existed: signing in stamps the session. One
  without a stamp (signed in before the update) keeps working until its cookie ends, at most two weeks.
- Requests with a bearer token (sync, MCP) carry no session, so there is nothing here to end. The desktop app is left
  out by ``applies``, except when it is reached from another computer (network_share.py).

What counts as activity: a request that changes something, or the web app saying that someone typed or clicked
(``POST auth/activity``). Reading does not count, because open screens refresh by themselves.

The web app covers the screen on time and warns first (shared/ui/src/session). This is the check that cannot be
skipped, a little later (``GRACE_S``) so that the two never disagree while someone is working.
"""

from __future__ import annotations

import time

from django.conf import settings
from django.contrib.auth import SESSION_KEY, logout
from django.contrib.auth.signals import user_logged_in
from django.contrib.sessions.models import Session
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.audit import actions

from . import network_share

KEY = "sign_in_times"
NOTE_EVERY_S = 30  # the web app reports at most once a minute
GRACE_S = 120


def applies() -> bool:
    return network_share.server_sign_in_rules()


def stamp(request) -> None:
    """Start counting for this session, from now."""
    now = int(time.time())
    request.session[KEY] = {"started": now, "active": now}


def _signed_in(sender, request, user, **kwargs) -> None:
    if applies() and hasattr(request, "session"):
        stamp(request)


def connect() -> None:
    user_logged_in.connect(_signed_in, dispatch_uid="session_limits_signed_in")


def _limits(user):
    """(idle seconds or None, longest seconds, when they were last changed)"""
    from .models import SignInTimes

    row = SignInTimes.objects.filter(user=user).first()
    if row is None:
        return None, SignInTimes._meta.get_field("session_hours").default * 3600, 0
    return row.idle_minutes * 60 or None, row.session_hours * 3600, row.changed_at.timestamp()


# Below both of these nothing can have ended, whatever was chosen, so most requests need no look-up.
def _surely_fine(times: dict, now: float) -> bool:
    from .models import SignInTimes

    return (now - times["active"] < min(m for m in SignInTimes.IDLE_CHOICES if m) * 60
            and now - times["started"] < min(SignInTimes.LENGTH_CHOICES) * 3600)


def _check(request) -> None:
    times = request.session.get(KEY)
    if not times or not request.user.is_authenticated:
        return
    now = time.time()
    writes = request.method not in ("GET", "HEAD", "OPTIONS")
    note = writes and now - times["active"] >= NOTE_EVERY_S
    if not note and _surely_fine(times, now):
        return
    idle, longest, changed = _limits(request.user)
    # A choice made in another browser starts counting there and then, not from before it was made.
    quiet = now - max(times["active"], changed)
    if now - times["started"] >= longest + GRACE_S:
        _end(request, "longest")
    elif idle and quiet >= idle + GRACE_S:
        _end(request, "idle")
    elif note:
        request.session[KEY] = {**times, "active": int(now)}


def end_others(user, keep: str | None = None) -> int:
    """Sign ``user`` out everywhere but in the session ``keep``, after a change to how they sign in.

    Sessions are rows of the database, without a column for whose they are, so each one still in force is read. Paired
    desktops and AI agents have tokens of their own and are not touched.
    """
    mine = str(user._meta.pk.value_to_string(user))
    ended = [row.pk for row in Session.objects.filter(expire_date__gt=timezone.now()).iterator()
             if row.pk != keep and row.get_decoded().get(SESSION_KEY) == mine]
    return Session.objects.filter(pk__in=ended).delete()[0]


def _end(request, why: str) -> None:
    user = request.user
    audit.record(user, actions.SESSION_ENDED, target=("user", user.pk, user.get_username()), detail={"why": why},
                 request=request)
    logout(request)


class SessionLimitsMiddleware:
    """Signs out a session that ran out, before the request is answered; the request then goes on as anyone's."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if applies() and settings.SESSION_COOKIE_NAME in request.COOKIES:
            _check(request)
        return self.get_response(request)


def state(request) -> dict | None:
    """What the web app needs to warn in time; None when this session is never ended automatically."""
    times = request.session.get(KEY) if applies() else None
    if not times:
        return None
    idle, longest, _ = _limits(request.user)
    return {"idle_seconds": idle, "ends_in": max(0, int(times["started"] + longest - time.time()))}
