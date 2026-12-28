"""Slows down password guessing: after repeated failures the next attempt has to wait.

The wait grows with each failure but is always short (minutes, never a lockout), and refused attempts neither count
nor make it longer. Failures are counted in Django's database cache, which every server process shares.

What an attempt counts against:
- **This browser**, when it has signed in to this account before (a signed cookie, ``KNOWN_BROWSER_COOKIE``). Nothing
  else is looked at, so failures made elsewhere never slow down the owner's own computer. The cookie does not sign
  anyone in.
- Otherwise **the address**, and **the account name** from every address together. The account's wait is much
  shorter: one guessing computer spends most of its time in its own address's wait, leaving the owner a way in.

Account names are counted as typed, whether or not they exist, so the answer never tells which names are real.
Device tokens (sync, MCP) are long random secrets and are not counted or slowed down here.
"""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import math
import time
import unicodedata
import uuid
from dataclasses import dataclass, field

from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.db import DatabaseError, connection, transaction

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.audit.service import request_info

from .network_share import is_shared

log = logging.getLogger(__name__)

KNOWN_BROWSER_COOKIE = "cortex_known_browser"
KNOWN_BROWSER_AGE_S = 365 * 24 * 3600
_COOKIE_SALT = "caseorg.sign_in_wait.known_browser"
FORGET_AFTER_S = 3600  # failures are forgotten this long after the last one
_LOCK_KEY = 0x5349474E  # "SIGN": one short advisory lock around each read-and-count


@dataclass(frozen=True)
class Rule:
    free: int  # the wait starts with this many failures
    first_s: int
    cap_s: int
    clear_on_success: bool = False

    def wait_s(self, failures: int) -> int:
        if failures < self.free:
            return 0
        return min(self.cap_s, self.first_s * 2 ** min(failures - self.free, 10))


OWN = Rule(free=5, first_s=15, cap_s=300, clear_on_success=True)
ADDRESS = Rule(free=5, first_s=15, cap_s=300)  # a success does not clear it: one valid account must not reset guesses
ACCOUNT = Rule(free=10, first_s=5, cap_s=30)


@dataclass
class Attempt:
    """One attempt. ``wait_s`` > 0: refuse it without looking at the password. Otherwise it is already counted as a
    failure (so parallel guesses cannot slip through together); call ``succeeded`` to take that back."""

    wait_s: int = 0
    first_refusal: bool = False
    buckets: dict[str, Rule] = field(default_factory=dict)
    before: dict[str, dict | None] = field(default_factory=dict)
    counted: dict[str, dict] = field(default_factory=dict)

    def succeeded(self) -> None:
        try:
            with transaction.atomic():
                _lock()
                for key, counted in self.counted.items():
                    now, before = cache.get(key), self.before[key]
                    if self.buckets[key].clear_on_success or (now == counted and before is None):
                        cache.delete(key)
                    elif now == counted:
                        cache.set(key, before, FORGET_AFTER_S)
                    elif now:  # someone else failed meanwhile: keep their wait
                        cache.set(key, {**now, "n": max(0, now["n"] - 1)}, FORGET_AFTER_S)
        except DatabaseError:
            log.exception("could not clear the sign-in wait")


def _lock() -> None:
    if connection.vendor == "postgresql":
        with connection.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(%s)", [_LOCK_KEY])


def _begin(buckets: dict[str, Rule]) -> Attempt:
    now = time.time()
    attempt = Attempt(buckets=buckets)
    try:
        with transaction.atomic():
            _lock()
            waiting = {}
            for key, rule in buckets.items():
                state = cache.get(key)
                if state and state["at"] > now + 1:
                    state = None  # the clock was set back: never wait for it to catch up
                attempt.before[key] = state
                left = state["at"] + rule.wait_s(state["n"]) - now if state else 0
                if left > 0:
                    waiting[key] = left
            if waiting:
                attempt.wait_s = math.ceil(max(waiting.values()))
                for key in waiting:
                    state = attempt.before[key]
                    if not state.get("noted"):
                        attempt.first_refusal = True
                        cache.set(key, {**state, "noted": True}, FORGET_AFTER_S)
                return attempt
            for key in buckets:
                n = (attempt.before[key] or {"n": 0})["n"] + 1
                attempt.counted[key] = {"n": n, "at": now}
                cache.set(key, attempt.counted[key], FORGET_AFTER_S)
    except DatabaseError:
        # Never keep the owner out because the counter is broken; the password is still checked.
        log.exception("could not read the sign-in wait")
        return Attempt()
    return attempt


def _key(kind: str, value: str) -> str:
    return f"sign-in-wait:{kind}:{hashlib.sha256(value.encode('utf-8', 'surrogatepass')).hexdigest()[:40]}"


def _name(username) -> str:
    return unicodedata.normalize("NFKC", str(username or "")).strip().casefold()


def client_address(request) -> str:
    """The caller's address, by the activity log's rule (Nginx sets X-Real-IP). The desktop app has no proxy in
    front, so there the header is ignored. An IPv6 caller counts by its /64 network, which is one home or office.
    Computers that reach the desktop app over the network count as one, apart from this computer."""
    if is_shared():
        return "network"
    meta = request.META
    if getattr(settings, "CASEORG_MODE", "server") == "desktop":
        raw = meta.get("REMOTE_ADDR") or ""
    else:
        raw = request_info(request).ip or ""
    try:
        ip = ipaddress.ip_address(raw.strip())
    except ValueError:
        return "unknown"
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network((ip, 64), strict=False))
    return str(ip)


# ------------------------------------------------------------------ the browser this account signed in from


def _known_browser(request, username, enrolment: str = "") -> str | None:
    """The browser's id. With ``enrolment``: only if it also passed a code of that authenticator setup."""
    try:
        data = signing.loads(request.COOKIES.get(KNOWN_BROWSER_COOKIE, ""), salt=_COOKIE_SALT,
                             max_age=KNOWN_BROWSER_AGE_S)
        if data["name"] != _key("name", _name(username)) or (enrolment and data.get("code") != enrolment):
            return None
        return str(data["id"])
    except (signing.BadSignature, KeyError, TypeError):
        return None


def remember_browser(request, response, user, enrolment: str = "") -> None:
    """Mark this browser as one where ``user`` signed in. Call only for a signed-in user, and pass ``enrolment``
    only when a code of that authenticator setup was just accepted here."""
    username = user.get_username()
    if _known_browser(request, username, enrolment):
        return
    data = {"name": _key("name", _name(username)), "id": uuid.uuid4().hex}
    if enrolment:
        data["code"] = enrolment
    value = signing.dumps(data, salt=_COOKIE_SALT)
    response.set_cookie(KNOWN_BROWSER_COOKIE, value, max_age=KNOWN_BROWSER_AGE_S, httponly=True, samesite="Lax",
                        secure=request.is_secure())


# ------------------------------------------------------------------ the places a password or code is accepted


def begin_sign_in(request, username) -> Attempt:
    browser = _known_browser(request, username)
    if browser:
        buckets = {_key("browser", browser): OWN}
    else:
        buckets = {_key("address", client_address(request)): ADDRESS, _key("account", _name(username)): ACCOUNT}
    attempt = _begin(buckets)
    name = str(username or "")[:150]
    _note(request, attempt, "sign-in", ("user", "", name), name)
    return attempt


def begin_password_check(request, user) -> Attempt:
    """The current password, asked again from someone already signed in (Settings → Account)."""
    attempt = _begin({_key("confirm", str(user.pk)): OWN})
    _note(request, attempt, "current password", ("user", user.pk, user.get_username()), user.get_username())
    return attempt


def begin_code(request, user, enrolment: str) -> Attempt:
    """A code from the authenticator app, or a recovery code. The password was already right, so whoever guesses here
    knows it: codes are counted for the whole account, from every address. Only a browser that passed a code before
    has its own count (one that merely knew the password does not, or each new browser would bring new guesses)."""
    browser = _known_browser(request, user.get_username(), enrolment)
    attempt = _begin({_key("code-browser", browser) if browser else _key("code", str(user.pk)): OWN})
    _note(request, attempt, "sign-in code", ("user", user.pk, user.get_username()), user.get_username())
    return attempt


def begin_pairing(request) -> Attempt:
    """A one-time pairing code. Counted apart from sign-in, so wrong passwords never stop a desktop from pairing."""
    attempt = _begin({_key("pairing", client_address(request)): OWN})
    _note(request, attempt, "pairing code", None, "")
    return attempt


def _note(request, attempt: Attempt, what: str, target, name: str) -> None:
    """One activity-log row per wait, not per refused request: those rows are kept forever."""
    if attempt.first_refusal:
        audit.record(None, actions.SIGN_IN_WAIT, target=target, actor_label=name, request=request,
                     detail={"for": what, "wait_seconds": attempt.wait_s})


def words(wait_s: int) -> str:
    if wait_s > 90:
        how_long = f"{math.ceil(wait_s / 60)} minutes"
    else:
        how_long = f"{wait_s} second{'' if wait_s == 1 else 's'}"
    return f"Too many failed attempts. Wait {how_long}, then try again."


def refusal(attempt: Attempt) -> dict:
    """The body of the 429 answer."""
    return {"detail": words(attempt.wait_s), "code": "too_many_attempts", "retry_after": attempt.wait_s}
