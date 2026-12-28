"""Settings → Account: two-step sign-in and automatic sign-out (server edition). Every change needs the password."""

from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core import audit
from caseorg_core.audit import actions

from . import session_limits, two_step
from .models import SignInTimes
from .views import _wrong_current_password

DESKTOP = "The desktop app has no two-step sign-in or automatic sign-out. Lock the computer instead."


@api_view(["POST"])
def activity(request: Request) -> Response:
    """Someone is typing or clicking. The middleware has already noted it; the answer keeps the warning on time."""
    return Response({"limits": session_limits.state(request)})


def _state(user) -> dict:
    row = SignInTimes.objects.filter(user=user).first() or SignInTimes(user=user)
    return {
        "available": two_step.available(),
        "two_step": two_step.state(user),
        "times": {"idle_minutes": row.idle_minutes, "session_hours": row.session_hours,
                  "idle_choices": SignInTimes.IDLE_CHOICES, "length_choices": SignInTimes.LENGTH_CHOICES},
    }


@api_view(["GET"])
def overview(request: Request) -> Response:
    return Response(_state(request.user))


def _refuse(request: Request) -> Response | None:
    if not two_step.available():
        return Response({"detail": DESKTOP}, status=409)
    return _wrong_current_password(request, request.data.get("current_password") or "")


@api_view(["PUT"])
def times(request: Request) -> Response:
    idle, hours = request.data.get("idle_minutes"), request.data.get("session_hours")
    if type(idle) is not int or type(hours) is not int or idle not in SignInTimes.IDLE_CHOICES \
            or hours not in SignInTimes.LENGTH_CHOICES:
        return Response({"detail": "Choose one of the times in the list."}, status=400)
    refused = _refuse(request)
    if refused is not None:
        return refused
    SignInTimes.objects.update_or_create(
        user=request.user, defaults={"idle_minutes": idle, "session_hours": hours, "changed_at": timezone.now()})
    # The password was just typed here, so this session starts afresh; a shorter length must not end it at once.
    session_limits.stamp(request)
    audit.record(request.user, actions.SESSION_TIMES, detail={"idle_minutes": idle, "session_hours": hours},
                 target=("user", request.user.pk, request.user.get_username()))
    return Response({**_state(request.user), "limits": session_limits.state(request)})


@api_view(["POST"])
def two_step_change(request: Request, step: str) -> Response:
    """start (password) → confirm (code); then turn-off and recovery-codes (password and code).

    Each change that is made signs the person out of their other browsers."""
    if step == "confirm":  # the password was typed to start this setup, which ends after a few minutes
        if not two_step.available():
            return Response({"detail": DESKTOP}, status=409)
        refused, codes = two_step.confirm(request, request.data.get("code"))
        if refused is None:
            session_limits.end_others(request.user, keep=request.session.session_key)
        return refused if refused is not None else _once({"recovery_codes": codes, **_state(request.user)})
    if step not in ("start", "turn-off", "recovery-codes"):
        return Response({"detail": "Not found."}, status=404)
    refused = _refuse(request)
    if refused is not None:
        return refused
    if step == "start":
        setup = two_step.start(request.user)
        if setup is None:
            return Response({"detail": "Two-step sign-in is already on. Turn it off first."}, status=409)
        return _once(setup)
    refused = two_step.check_code(request, request.data.get("code"))
    if refused is not None:
        return refused
    if step == "turn-off":
        two_step.turn_off(request.user, actor=request.user)
        session_limits.end_others(request.user, keep=request.session.session_key)
        return Response(_state(request.user))
    codes = two_step.replace_recovery_codes(request.user)
    session_limits.end_others(request.user, keep=request.session.session_key)
    return _once({"recovery_codes": codes, **_state(request.user)})


def _once(body: dict) -> Response:
    """An answer holding a secret that is shown once: nothing may keep a copy."""
    return Response(body, headers={"Cache-Control": "no-store"})
