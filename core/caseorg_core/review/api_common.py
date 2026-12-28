"""Small request helpers shared by the inbox, processing and review views."""

from __future__ import annotations

from rest_framework.request import Request

TRUE = {"1", "true", "yes", "on"}


def _flag(request: Request, name: str) -> bool:
    return request.query_params.get(name, "").lower() in TRUE


def _user(u) -> str | None:
    return u.get_username() if u else None
