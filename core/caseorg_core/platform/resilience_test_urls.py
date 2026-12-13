"""URLs for test_resilience only: views that fail the ways a running app can fail."""

from django.db.utils import OperationalError
from django.http import JsonResponse
from django.urls import include, path

CALLS = {"flaky": 0}


def boom(request):
    raise RuntimeError("synthetic bug with private words in it")


def flaky(request):
    """Fails like a restarting database the first time, answers the second time."""
    CALLS["flaky"] += 1
    if CALLS["flaky"] == 1:
        raise OperationalError('connection failed: connection to server at "127.0.0.1" failed: Connection refused')
    return JsonResponse({"ok": True, "calls": CALLS["flaky"]})


def down(request):
    raise OperationalError("connection failed: Connection refused")


urlpatterns = [
    path("api/test/boom", boom),
    path("api/test/flaky", flaky),
    path("api/test/down", down),
    path("page/boom", boom),
    path("", include("config.urls")),
]
handler500 = "caseorg_core.platform.resilience.server_error"
