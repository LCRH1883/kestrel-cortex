"""The share process: a second server of the desktop app that answers another computer on the network.

It listens on 127.0.0.1 like the main one; the desktop shell brings the other computer's requests to it. So an address
says nothing here, and every request counts as coming from another computer (``is_shared``).

Whoever signs in works with the cases as the owner does. What belongs to this computer itself is refused by
``NetworkShareMiddleware``: whole prefixes are closed and only listed exceptions are open, so an endpoint added later
under one of them is closed without anyone remembering to.
"""

from __future__ import annotations

from django.conf import settings
from django.http import HttpRequest, JsonResponse

from .headers import HEADERS
from .loopback import is_shared

HOST_ONLY = {"detail": "Do this on the computer that shares its app.", "code": "host_only"}

_READ = frozenset({"GET", "HEAD"})
_ANY = _READ | {"POST", "PUT", "PATCH", "DELETE", "OPTIONS"}

CLOSED = (
    ("mcp",),
    ("api", "setup"),
    ("api", "sync"),
    ("api", "settings"),
    ("api", "ai"),
    # Mail and calendar connections hold passwords and sign-ins of this computer.
    ("api", "correspondence", "accounts"),
    ("api", "correspondence", "receipt-settings"),
    ("api", "calendar", "accounts"),
    # These read files and folders of this computer by their path.
    ("api", "chats", "import-path"),
    ("api", "chats", "import-folder"),
    ("api", "chats", "import-purview"),
)
# Exact paths, never prefixes; "*" is any one part.
OPEN = {
    ("api", "settings", "list-preferences"): _ANY,
    ("api", "settings", "date-format"): _ANY,
    ("api", "settings", "backups"): _READ,
    ("api", "settings", "updates"): _READ,
    ("api", "settings", "ai-agents"): _READ,
    # The question and agent forms of a case choose from these.
    ("api", "ai", "profiles"): _READ,
    ("api", "ai", "agents", "registry"): _READ,
    ("api", "ai", "mcp-tokens"): _READ,
    # Reading and syncing mail and calendars that are already set up.
    ("api", "calendar", "accounts"): _READ,
    ("api", "calendar", "accounts", "*", "calendars"): _READ,
    ("api", "calendar", "accounts", "*", "test"): _ANY,
    ("api", "calendar", "accounts", "*", "sync-all"): _ANY,
    ("api", "correspondence", "receipt-settings"): _READ,
    ("api", "correspondence", "accounts"): _READ,
    ("api", "correspondence", "accounts", "*", "archived"): _READ,
    ("api", "correspondence", "accounts", "*", "folders"): _READ,
    ("api", "correspondence", "accounts", "*", "test"): _ANY,
    ("api", "correspondence", "accounts", "*", "preview"): _ANY,
    ("api", "correspondence", "accounts", "*", "import"): _ANY,
    ("api", "correspondence", "accounts", "*", "sync"): _ANY,
    ("api", "correspondence", "accounts", "*", "sync-all"): _ANY,
}

# Nothing in front of this process sets these, so they would be the other computer's own words.
_UNTRUSTED = ("HTTP_X_REAL_IP", "HTTP_X_FORWARDED_FOR", "HTTP_X_FORWARDED_HOST", "HTTP_X_FORWARDED_PROTO",
              "HTTP_X_FORWARDED_PORT", "HTTP_FORWARDED")


def server_sign_in_rules() -> bool:
    """Session limits and two-step sign-in: the server edition, and the desktop app when reached over the network."""
    return is_shared() or getattr(settings, "CASEORG_MODE", "server") != "desktop"


def is_host_only(path_info: str, method: str) -> bool:
    """``path_info`` is what Django matches its routes against (already decoded once). Empty parts are dropped, so
    doubled and trailing slashes never make a closed path look like another one."""
    parts = tuple(part for part in path_info.split("/") if part)
    if not any(parts[:len(prefix)] == prefix for prefix in CLOSED):
        return False
    return not any(
        method in methods and len(path) == len(parts) and all(a in ("*", b) for a, b in zip(path, parts))
        for path, methods in OPEN.items()
    )


class NetworkShareMiddleware:
    """Outermost, and only in the share process (config/settings.py)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest):
        for name in _UNTRUSTED:
            request.META.pop(name, None)
        request.META["REMOTE_ADDR"] = ""  # always this computer's own end of the tunnel, which would mislead
        if is_host_only(request.path_info, request.method):
            return JsonResponse(HOST_ONLY, status=403, headers=HEADERS)
        return self.get_response(request)
