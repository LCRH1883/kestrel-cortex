"""Sign-in, sign-out and failed sign-in, from Django's own auth signals (every login path sends them)."""

from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed

from caseorg_core.platform.network_share import is_shared

from . import actions
from .service import record


def _where() -> dict | None:
    """Marks what came through the desktop app's share on the network."""
    return {"shared": True} if is_shared() else None


def _signed_in(sender, request, user, **kwargs):
    record(user, actions.SIGN_IN, target=("user", user.pk, user.get_username()), detail=_where(), request=request)


def _signed_out(sender, request, user, **kwargs):
    if user is not None:
        record(user, actions.SIGN_OUT, target=("user", user.pk, user.get_username()), detail=_where(), request=request)


def _failed(sender, credentials, request=None, **kwargs):
    # Only the name that was typed: never the password (Django already masks it in ``credentials``).
    name = str((credentials or {}).get("username", ""))[:150]
    record(None, actions.SIGN_IN_FAILED, target=("user", "", name), actor_label=name, detail=_where(),
           request=request)


def connect() -> None:
    user_logged_in.connect(_signed_in, dispatch_uid="audit_signed_in")
    user_logged_out.connect(_signed_out, dispatch_uid="audit_signed_out")
    user_login_failed.connect(_failed, dispatch_uid="audit_sign_in_failed")
