"""Two-step sign-in with an authenticator app (TOTP, RFC 6238). Optional; off until someone sets it up.

- Only the password sign-in of the server edition asks for a code. Sync devices and MCP clients use their own bearer
  tokens and never come here; the desktop app has its own local sign-in and asks only when it is reached from
  another computer (``available``).
- The secret is stored encrypted with a key derived from ``DJANGO_SECRET_KEY``, as the mail connector does on a desktop.
  If that key changes the secret is unreadable: recovery codes still work, and so does ``manage.py turn_off_two_step``.
- A code is accepted for its own 30 seconds and the step before or after, and never twice.
- Wrong codes wait like wrong passwords (``sign_in_wait.begin_code``).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import secrets
import struct
import time
import uuid
from datetime import timedelta
from urllib.parse import quote, urlencode

from cryptography.fernet import Fernet, InvalidToken
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework.response import Response

from caseorg_core import audit
from caseorg_core.audit import actions

from . import network_share, sign_in_wait
from .models import TwoStepRecoveryCode, TwoStepSignIn

log = logging.getLogger(__name__)

STEP_S = 30
DIGITS = 6
DRIFT = 1  # steps either side, for a phone whose clock is a little off
SETUP_MINUTES = 15
RECOVERY_CODES = 10
ISSUER = "Cortex Case"
WRONG_CODE = "That code isn't right. Use the newest code in your authenticator app; each code works once."


def available() -> bool:
    return network_share.server_sign_in_rules()


# ------------------------------------------------------------------ the code itself (RFC 4226 and RFC 6238)


def code_at(secret: bytes, step: int, digits: int = DIGITS) -> str:
    digest = hmac.new(secret, struct.pack(">Q", step), hashlib.sha1).digest()
    at = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[at:at + 4])[0] & 0x7FFFFFFF
    return str(number % 10**digits).zfill(digits)


def _matching_step(secret: bytes, code: str, after: int) -> int | None:
    """The step ``code`` belongs to, if it is a current one later than ``after`` (the last accepted)."""
    now = int(time.time()) // STEP_S
    found = None
    for step in range(now - DRIFT, now + DRIFT + 1):
        if hmac.compare_digest(code_at(secret, step).encode(), code.encode()) and step > after:
            found = step
    return found


# ------------------------------------------------------------------ keeping it


def _cipher() -> Fernet:
    digest = salted_hmac("caseorg.platform.two_step", "", algorithm="sha256").digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _unseal(sealed: str) -> bytes | None:
    try:
        return _cipher().decrypt(sealed.encode())
    except InvalidToken:
        log.error("The saved authenticator key cannot be read; DJANGO_SECRET_KEY has changed since it was set up.")
        return None


def _recovery_digest(row: TwoStepSignIn, code: str) -> str:
    # 80 random bits, so a fast hash is enough; the setup's id keeps equal codes from giving equal hashes. Not keyed
    # with DJANGO_SECRET_KEY: these must still work when that key has changed.
    return hashlib.sha256(f"{row.enrolment.hex}:{code}".encode()).hexdigest()


def _plain(code) -> str:
    return "".join(ch for ch in str(code or "")[:100].upper() if ch.isascii() and ch.isalnum())


def _new_recovery_codes(row: TwoStepSignIn) -> list[str]:
    plain = [base64.b32encode(secrets.token_bytes(10)).decode() for _ in range(RECOVERY_CODES)]
    row.recovery_codes.all().delete()
    TwoStepRecoveryCode.objects.bulk_create(
        TwoStepRecoveryCode(two_step=row, digest=_recovery_digest(row, code)) for code in plain
    )
    return ["-".join(code[i:i + 4] for i in range(0, 16, 4)) for code in plain]


def _row(user) -> TwoStepSignIn | None:
    return TwoStepSignIn.objects.filter(user=user, enabled_at__isnull=False).first()


def enrolment(user) -> str:
    """Which authenticator setup is in force; "" when two-step sign-in is off."""
    row = _row(user) if available() else None
    return row.enrolment.hex if row else ""


def state(user) -> dict:
    row = _row(user)
    if row is None:
        return {"on": False, "since": None, "recovery_left": 0, "readable": True}
    return {"on": True, "since": row.enabled_at, "readable": _unseal(row.secret) is not None,
            "recovery_left": row.recovery_codes.filter(used_at__isnull=True).count()}


# ------------------------------------------------------------------ checking a code


def _accept(row_id: int, typed) -> str | None:
    """Use up ``typed``: "app", "recovery", or None when it is wrong or already used. The row lock makes two
    requests with the same code take turns, so only the first is accepted."""
    code = _plain(typed)
    with transaction.atomic():
        row = TwoStepSignIn.objects.select_for_update().filter(pk=row_id).first()
        if row is None or not code:
            return None
        if len(code) == DIGITS and code.isdigit():
            secret = _unseal(row.secret)
            step = _matching_step(secret, code, row.last_step) if secret else None
            if step is None:
                return None
            row.last_step = step
            row.save(update_fields=["last_step"])
            return "app"
        if row.enabled_at is None:
            return None
        used = row.recovery_codes.filter(digest=_recovery_digest(row, code), used_at__isnull=True).update(
            used_at=timezone.now())
        return "recovery" if used else None


def _check(request, user, row: TwoStepSignIn, typed) -> Response | None:
    """The refusal for a wrong code or one that must wait; None when it was right (and is now used up)."""
    attempt = sign_in_wait.begin_code(request, user, row.enrolment.hex)
    if attempt.wait_s:
        return Response(sign_in_wait.refusal(attempt), status=429, headers={"Retry-After": str(attempt.wait_s)})
    how = _accept(row.pk, typed)
    who = ("user", user.pk, user.get_username())
    if how is None:
        audit.record(None, actions.SIGN_IN_CODE_FAILED, target=who, actor_label=user.get_username(), request=request)
        return Response({"detail": WRONG_CODE, "code": "wrong_code"}, status=400)
    attempt.succeeded()
    if how == "recovery":
        left = row.recovery_codes.filter(used_at__isnull=True).count()
        audit.record(user, actions.TWO_STEP_RECOVERY, target=who, detail={"left": left}, request=request)
    return None


def refuse_sign_in(request, user) -> Response | None:
    """Called once the password is right and before anyone is signed in. None: go ahead."""
    row = _row(user) if available() else None
    if row is None:
        return None
    typed = request.data.get("code")
    if not _plain(typed):
        return Response({"detail": "Enter the code from your authenticator app.", "code": "code_required"}, status=400)
    return _check(request, user, row, typed)


def check_code(request, typed) -> Response | None:
    """The same for someone signed in who changes these settings (their password was checked first)."""
    row = _row(request.user)
    if row is None:
        return Response({"detail": "Two-step sign-in is off."}, status=409)
    return _check(request, request.user, row, typed)


# ------------------------------------------------------------------ turning it on and off


def start(user) -> dict | None:
    """A new key to scan. Nothing changes at sign-in until ``confirm``. None when two-step sign-in is already on."""
    secret = secrets.token_bytes(20)
    values = {"secret": _cipher().encrypt(secret).decode(), "enrolment": uuid.uuid4(), "started_at": timezone.now(),
              "last_step": 0}
    with transaction.atomic():
        row, created = TwoStepSignIn.objects.select_for_update().get_or_create(user=user, defaults=values)
        if not created:
            if row.enabled_at is not None:
                return None
            for name, value in values.items():
                setattr(row, name, value)
            row.save()
    key = base64.b32encode(secret).decode()
    label = quote(f"{ISSUER}:{user.get_username()}", safe="")
    query = urlencode({"secret": key, "issuer": ISSUER, "algorithm": "SHA1", "digits": DIGITS, "period": STEP_S},
                      quote_via=quote)
    return {"key": " ".join(key[i:i + 4] for i in range(0, len(key), 4)), "uri": f"otpauth://totp/{label}?{query}",
            "minutes": SETUP_MINUTES}


def confirm(request, typed) -> tuple[Response | None, list[str]]:
    """Turn it on with one correct code: (refusal, []) or (None, the recovery codes, shown this once)."""
    since = timezone.now() - timedelta(minutes=SETUP_MINUTES)
    row = TwoStepSignIn.objects.filter(user=request.user, enabled_at__isnull=True, started_at__gte=since).first()
    if row is None:
        return Response({"detail": "This setup has ended. Start again.", "code": "setup_ended"}, status=409), []
    refused = _check(request, request.user, row, typed)
    if refused is not None:
        return refused, []
    with transaction.atomic():
        # Only the setup whose code was checked: another tab may have started a new one meanwhile.
        done = TwoStepSignIn.objects.filter(pk=row.pk, enrolment=row.enrolment, enabled_at__isnull=True).update(
            enabled_at=timezone.now())
        if not done:
            return Response({"detail": "This setup has ended. Start again.", "code": "setup_ended"}, status=409), []
        codes = _new_recovery_codes(row)
    audit.record(request.user, actions.TWO_STEP_ON, target=("user", request.user.pk, request.user.get_username()))
    return None, codes


def replace_recovery_codes(user) -> list[str]:
    with transaction.atomic():
        row = TwoStepSignIn.objects.select_for_update().get(user=user, enabled_at__isnull=False)
        codes = _new_recovery_codes(row)
    audit.record(user, actions.TWO_STEP_CODES, target=("user", user.pk, user.get_username()))
    return codes


def turn_off(user, *, actor=None, by: str = "settings") -> bool:
    deleted, _ = TwoStepSignIn.objects.filter(user=user, enabled_at__isnull=False).delete()
    if deleted:
        audit.record(actor, actions.TWO_STEP_OFF, target=("user", user.pk, user.get_username()), detail={"by": by})
    return bool(deleted)
