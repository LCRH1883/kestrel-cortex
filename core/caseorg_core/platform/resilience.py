"""No raw error pages: a database that is briefly away is retried, everything else answers a plain JSON message.

- ``server_error`` is Django's ``handler500``. It never touches the database. When the cause is the database being
  unreachable (it is restarting) it answers 503 ``{"code": "database_unavailable"}`` with ``Retry-After``; any other
  unexpected error answers 500 ``{"code": "server_error", "reference": "E-…"}`` and is saved to the local error log
  (``errors.jsonl``) under that reference.
- ``ResilienceMiddleware`` (outermost) tries a read (GET/HEAD) once more, after a short pause, when the database
  was unreachable, so a restart in the background is not even noticed.
- ``ready`` (``/api/health/ready``) answers 200 when the database answers, else 503. The screens poll it while they
  show "Reconnecting…".

The error log holds when, where (method, path, the app's code location) and the kind of error: never the error's
message, which can quote case data.
"""

from __future__ import annotations

import json
import logging
import secrets
import sys
import threading
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from django.db import connections
from django.http import HttpResponse, JsonResponse

log = logging.getLogger(__name__)

RETRY_PAUSE_S = 1.5
READY_PATH = "/api/health/ready"
MAX_LOG_BYTES = 1_000_000
_lock = threading.Lock()

DB_UNAVAILABLE = {
    "code": "database_unavailable",
    "detail": "Cortex Case is reconnecting to your data. It will be back in a moment.",
}
SERVER_ERROR = "Something went wrong on our side. Nothing you saved was lost."


def is_database_unavailable(exc: BaseException | None) -> bool:
    """Is ``exc`` (or what caused it) a failure to reach the database, rather than a bug?"""
    from django.db.utils import InterfaceError, OperationalError

    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, (OperationalError, InterfaceError)):
            return True
        if type(exc).__module__.startswith("psycopg") and type(exc).__name__ in {"OperationalError", "InterfaceError"}:
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def error_log_path() -> Path | None:
    configured = getattr(settings, "ERROR_LOG_PATH", None)
    if configured:
        return Path(configured)
    data_dir = getattr(settings, "DATA_DIR", None)
    if data_dir:
        return Path(data_dir) / "logs" / "errors.jsonl"
    agent = getattr(settings, "AGENT_DATA_DIR", None)
    return Path(agent) / "logs" / "errors.jsonl" if agent else None


def _where(exc: BaseException) -> str:
    """The innermost frame in the app's own code (core/, modules/), e.g. caseorg_core/documents/api.py:117."""
    for frame in reversed(traceback.extract_tb(exc.__traceback__)):
        for marker in ("caseorg_core/", "caseorg_legal/"):
            if marker in frame.filename:
                return f"{marker}{frame.filename.split(marker, 1)[1]}:{frame.lineno}"
    return ""


def record(kind: str, request, exc: BaseException | None) -> str:
    """Save one error to the local error log. Returns its reference (E-20261209-ab12cd)."""
    ref = f"E-{datetime.now(timezone.utc):%Y%m%d}-{secrets.token_hex(3)}"
    entry = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "reference": ref,
        "kind": kind,
        "method": getattr(request, "method", ""),
        "path": getattr(request, "path", "")[:300],
        "error": type(exc).__name__ if exc else "",
        "where": _where(exc) if exc else "",
    }
    path = error_log_path()
    if path is None:
        return ref
    try:
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size > MAX_LOG_BYTES:
                lines = path.read_text(encoding="utf-8").splitlines()[-500:]
                path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry) + "\n")
    except OSError:
        log.warning("Could not write the error log at %s", path)
    return ref


def recent(limit: int = 50) -> list[dict]:
    """The newest entries of the error log, newest first."""
    path = error_log_path()
    if path is None or not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()[-limit:]
    except OSError:
        return []
    out = []
    for line in reversed(lines):
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def _wants_json(request) -> bool:
    return request.path.startswith("/api/") or request.path.startswith("/mcp") or "json" in request.headers.get(
        "Accept", ""
    )


PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="refresh" content="3">
<title>Cortex Case</title><style>body{{font:14px/20px Inter,system-ui,sans-serif;margin:15vh auto;max-width:28rem;
padding:0 16px;color:#222;background:#fff}}@media(prefers-color-scheme:dark){{body{{color:#ddd;background:#1b1b1b}}}}
</style></head><body><h1 style="font-size:18px">{title}</h1><p>{detail}</p><p style="opacity:.7">{more}</p></body></html>"""


_last_outage_record = [0.0]
OUTAGE_RECORD_EVERY_S = 60


def database_unavailable_response(request, exc: BaseException | None = None):
    """503 "reconnecting" (JSON for the API, a self-reloading page otherwise). An outage is written to the error
    log once a minute, not once per request."""
    now = time.monotonic()
    if now - _last_outage_record[0] >= OUTAGE_RECORD_EVERY_S:
        _last_outage_record[0] = now
        record("database_unavailable", request, exc)
    if _wants_json(request):
        response = JsonResponse(DB_UNAVAILABLE, status=503)
    else:
        response = HttpResponse(
            PAGE.format(title="Reconnecting…", detail=DB_UNAVAILABLE["detail"], more="This page reloads by itself."),
            status=503,
        )
    response["Retry-After"] = "2"
    response.caseorg_database_unavailable = True
    return response


def server_error(request, *args, **kwargs):
    """handler500: a plain answer, never Django's error page. Must not use the database."""
    exc = sys.exc_info()[1]
    if is_database_unavailable(exc):
        return database_unavailable_response(request, exc)
    ref = record("server_error", request, exc)
    if _wants_json(request):
        return JsonResponse({"code": "server_error", "detail": SERVER_ERROR, "reference": ref}, status=500)
    return HttpResponse(
        PAGE.format(title="Something went wrong", detail=SERVER_ERROR, more=f"Reference {ref}. This page reloads by itself."),
        status=500,
    )


def _remember_exception(sender, request=None, **kwargs):
    """got_request_exception: keep the exception on the request, so the middleware knows a 500 came from the
    database being away even when DEBUG shows Django's own error page."""
    if request is not None:
        request.caseorg_exception = sys.exc_info()[1]


class ResilienceMiddleware:
    """Outermost: a read that failed because the database was away is tried once more after a short pause."""

    def __init__(self, get_response):
        from django.core.signals import got_request_exception

        got_request_exception.connect(_remember_exception, dispatch_uid="caseorg-resilience")
        self.get_response = get_response

    def _call(self, request):
        request.caseorg_exception = None
        response = self.get_response(request)
        if (
            response.status_code >= 500
            and not getattr(response, "caseorg_database_unavailable", False)
            and is_database_unavailable(getattr(request, "caseorg_exception", None))
        ):
            response = database_unavailable_response(request, request.caseorg_exception)
        return response

    def __call__(self, request):
        if request.path == READY_PATH:
            return ready(request)  # answered here: no session or sign-in lookup while the database is away
        response = self._call(request)
        if getattr(response, "caseorg_database_unavailable", False) and request.method in {"GET", "HEAD"}:
            for conn in connections.all(initialized_only=True):
                conn.close_if_unusable_or_obsolete()
                try:
                    conn.close()
                except Exception:  # noqa: BLE001 - a dead connection may fail to close; it is dropped either way
                    pass
            time.sleep(RETRY_PAUSE_S)
            response = self._call(request)
        return response


def ready(request):
    """GET /api/health/ready: 200 when the database answers, 503 while it does not. No sign-in."""
    try:
        with connections["default"].cursor() as cur:
            cur.execute("SELECT 1")
        return JsonResponse({"ok": True})
    except Exception as exc:  # noqa: BLE001
        if not is_database_unavailable(exc):
            raise
        try:
            connections["default"].close()
        except Exception:  # noqa: BLE001
            pass
        response = JsonResponse({"ok": False, **DB_UNAVAILABLE}, status=503)
        response["Retry-After"] = "2"
        return response  # not written to the error log: the screens poll this while reconnecting
