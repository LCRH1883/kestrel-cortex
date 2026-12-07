"""The A2AJ client: one HTTPS GET per user action, logged, guarded, never prefetching.

- The host is fixed (BASE_URL); only the path and query parameters vary, and the
  parameters are only what the user typed or chose (a search, a citation, filters).
- Generic User-Agent; no cookies, no credentials, no personal details.
- Every request that is attempted writes a ResearchRequestLog row, success or not.
- Disabled → ResearchDisabled before anything else; over the app's own hourly or
  daily budget (counted from the log) → RateLimited without a network call.
- Requests made for an AI assistant run inside `ai_actor(...)`: they also need
  ResearchSettings.ai_research_enabled, and their log rows say actor "ai" with the
  run, provider and model.
- Standard library only (urllib); tests replace `_urlopen`.
"""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, time as dtime, timedelta
from urllib.parse import urlencode

from django.utils import timezone

from .models import ResearchRequestLog, ResearchSettings

BASE_URL = "https://api.a2aj.ca"
PROVIDER = "a2aj"
TIMEOUT_S = 20
MAX_BYTES = 8 * 1024 * 1024
USER_AGENT = "CaseOrganizer/1.0"
HOURLY_BUDGET = 900  # A2AJ allows 1,000/hour per IP
DAILY_BUDGET = 4500  # A2AJ allows 5,000/day per IP
PATHS = {"search": "/search", "fetch": "/fetch", "coverage": "/coverage"}

_urlopen = urllib.request.urlopen  # replaced in tests

# Set while an AI tool call is running: {"run_id", "provider_name", "model_id"}.
_ai_run: ContextVar[dict | None] = ContextVar("research_ai_run", default=None)


@contextmanager
def ai_actor(*, run_id: str = "", provider_name: str = "", model_id: str = ""):
    """Requests made inside this block are an AI assistant's: gated by the AI setting and logged as such."""
    token = _ai_run.set({"run_id": (run_id or "")[:64], "provider_name": (provider_name or "")[:120],
                         "model_id": (model_id or "")[:120]})
    try:
        yield
    finally:
        _ai_run.reset(token)


def _actor_fields() -> dict:
    run = _ai_run.get()
    if run is None:
        return {"actor": ResearchRequestLog.Actor.USER}
    return {"actor": ResearchRequestLog.Actor.AI, **run}


class ResearchError(Exception):
    status = 502
    code = "upstream_error"

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail

    def payload(self) -> dict:
        body = {"detail": self.detail}
        if self.code:
            body["code"] = self.code
        return body


class ResearchDisabled(ResearchError):
    status = 403
    code = "research_disabled"


class RateLimited(ResearchError):
    status = 429
    code = "rate_limited"


class UpstreamError(ResearchError):
    status = 502
    code = "upstream_error"


class NotFound(ResearchError):
    status = 404
    code = ""


DISABLED_DETAIL = "Case-law search is turned off. Turn on A2AJ research in Settings to use it."
AI_DISABLED_DETAIL = ("Case-law search by AI assistants is turned off. The user can turn on A2AJ research and "
                      "AI case-law search in Settings.")


def require_enabled() -> None:
    s = ResearchSettings.load()
    if not s.a2aj_enabled:
        raise ResearchDisabled(DISABLED_DETAIL)
    if _ai_run.get() is not None and not s.ai_research_enabled:
        raise ResearchDisabled(AI_DISABLED_DETAIL)


def ai_enabled() -> bool:
    s = ResearchSettings.load()
    return s.a2aj_enabled and s.ai_research_enabled


def log_refused(action: str, query: str, reason: str, *, user=None, proceeding=None) -> None:
    """Record an outbound request that was refused before reaching the network (it never counts as sent)."""
    ResearchRequestLog.objects.create(
        user=user if getattr(user, "pk", None) else None, proceeding=proceeding, provider=PROVIDER,
        action=action, query=(query or "")[:500], params={"refused": reason[:200]}, ok=False,
        **_actor_fields(),
    )


def _check_budget() -> None:
    now = timezone.now()
    logs = ResearchRequestLog.objects.filter(provider=PROVIDER).exclude(params__has_key="refused")
    if logs.filter(at__gte=now - timedelta(hours=1)).count() >= HOURLY_BUDGET:
        raise RateLimited("Too many case-law requests this hour. Try again later.")
    start_of_day = timezone.make_aware(datetime.combine(timezone.localdate(now), dtime.min))
    if logs.filter(at__gte=start_of_day).count() >= DAILY_BUDGET:
        raise RateLimited("Too many case-law requests today. Try again tomorrow.")


def get(action: str, params: dict, *, user=None, proceeding=None, query: str = "") -> dict:
    """GET BASE_URL + PATHS[action] with params; returns the parsed JSON object.

    `query` is what is logged as the user's text (the search or the citation);
    every other parameter is logged under `params`.
    """
    require_enabled()
    _check_budget()
    params = {k: v for k, v in params.items() if v is not None and v != ""}
    url = f"{BASE_URL}{PATHS[action]}?{urlencode(params)}"
    log = ResearchRequestLog(
        user=user if getattr(user, "pk", None) else None,
        proceeding=proceeding,
        provider=PROVIDER,
        action=action,
        query=(query or "")[:500],
        params={k: v for k, v in params.items() if k not in ("query", "citation")},
        **_actor_fields(),
    )
    try:
        data = _request(url, log)
        results = data.get("results") if isinstance(data, dict) else None
        log.result_count = len(results) if isinstance(results, list) else 0
        log.ok = True
        return data
    finally:
        log.save()


def _request(url: str, log: ResearchRequestLog) -> dict:
    req = urllib.request.Request(url, method="GET", headers={
        "User-Agent": USER_AGENT, "Accept": "application/json",
    })
    started = time.monotonic()
    try:
        with _urlopen(req, timeout=TIMEOUT_S) as resp:
            log.status_code = getattr(resp, "status", None) or resp.getcode()
            body = resp.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        log.status_code = exc.code
        if exc.code == 429:
            raise RateLimited("A2AJ is limiting requests right now. Try again later.") from exc
        if exc.code == 404:
            raise NotFound("A2AJ has no document with that citation.") from exc
        raise UpstreamError(f"A2AJ answered with an error ({exc.code}). Try again later.") from exc
    except (TimeoutError, socket.timeout) as exc:
        raise UpstreamError("A2AJ didn't answer in time. Try again later.") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        if time.monotonic() - started >= TIMEOUT_S:
            raise UpstreamError("A2AJ didn't answer in time. Try again later.") from exc
        raise UpstreamError("Couldn't reach A2AJ. Check the internet connection and try again.") from exc
    if not (200 <= (log.status_code or 200) < 300):
        raise UpstreamError(f"A2AJ answered with an error ({log.status_code}). Try again later.")
    if len(body) > MAX_BYTES:
        raise UpstreamError("A2AJ sent more data than the app accepts.")
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UpstreamError("A2AJ sent a reply the app couldn't read.") from exc
    if not isinstance(data, dict):
        raise UpstreamError("A2AJ sent a reply the app couldn't read.")
    return data
