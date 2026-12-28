"""First-run owner setup endpoint (``GET/POST /api/setup``).

Available only on loopback (``127.0.0.1`` / ``::1``) unless ``CASEORG_SETUP_ALLOW_REMOTE=1``
is explicitly set. ``POST /api/setup`` succeeds only while zero users exist and creates the
initial staff/superuser owner account atomically.
"""

from __future__ import annotations

import os
import re

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.platform import version
from caseorg_core.platform.loopback import is_loopback_request
from caseorg_core.platform.network_share import is_shared

_USERNAME_RE = re.compile(r"^[\w.@+-]{1,150}$")
_SETUP_LOCK_KEY = 7_026_120_602


def is_setup_request_allowed(request: Request) -> bool:
    """Return True when the request comes from loopback or remote setup is explicitly enabled."""
    if is_shared():
        return False
    raw = (os.environ.get("CASEORG_SETUP_ALLOW_REMOTE") or "").strip().lower()
    if raw in ("1", "true", "yes"):
        return True
    return is_loopback_request(request)


@api_view(["GET", "POST"])
@permission_classes([AllowAny])
@ensure_csrf_cookie
def setup_view(request: Request) -> Response:
    if not is_setup_request_allowed(request):
        return Response(
            {"detail": "Initial setup is only available from this computer (loopback)."},
            status=403,
        )

    User = get_user_model()
    if request.method == "GET":
        return Response(
            {
                "needs_setup": not User.objects.exists(),
                "mode": getattr(settings, "CASEORG_MODE", version.EDITION),
                "version": version.APP_VERSION,
            }
        )

    if User.objects.exists():
        return Response(
            {"detail": "An owner account already exists. Sign in instead."},
            status=403,
        )

    username = str(request.data.get("username") or "").strip()
    password = str(request.data.get("password") or "")
    has_confirm = "confirm_password" in request.data and request.data.get("confirm_password") is not None
    confirm_password = str(request.data.get("confirm_password") or "") if has_confirm else None

    if not username:
        return Response({"detail": "Username is required."}, status=400)
    if not _USERNAME_RE.match(username):
        return Response(
            {
                "detail": (
                    "Username must be 1–150 characters using letters, digits, or @/./+/-/_ only."
                )
            },
            status=400,
        )
    if not password:
        return Response({"detail": "Password is required."}, status=400)
    if confirm_password is not None and password != confirm_password:
        return Response({"detail": "Passwords do not match."}, status=400)

    try:
        validate_password(password, user=User(username=username))
    except ValidationError as exc:
        return Response({"detail": " ".join(exc.messages)}, status=400)

    try:
        with transaction.atomic():
            if connection.vendor == "postgresql":
                with connection.cursor() as cur:
                    cur.execute("SELECT pg_advisory_xact_lock(%s)", [_SETUP_LOCK_KEY])
            if User.objects.exists():
                return Response(
                    {"detail": "An owner account already exists. Sign in instead."},
                    status=403,
                )
            user = User.objects.create_superuser(username=username, email="", password=password)
    except IntegrityError:
        return Response(
            {"detail": "An owner account already exists. Sign in instead."},
            status=403,
        )

    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    audit.record(user, actions.SETUP_OWNER, target=("user", user.id, user.get_username()))
    return Response(
        {
            "authenticated": True,
            "username": user.get_username(),
            "needs_setup": False,
        },
        status=201,
    )
