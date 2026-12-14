"""Shared types and secret resolution for read-only mail connectors."""

from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass, field

ENV_VAR_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class ConnectorError(Exception):
    """Safe, user-facing error from a mail connector. Must never include secret values."""

    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


@dataclass
class MailFolder:
    id: str
    name: str
    path: str
    shared: bool = False
    total_count: int | None = None
    special: str = ""  # "sent" when the server flags it as the sent mail folder (IMAP \\Sent)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class MessagePreview:
    remote_id: str
    uid: int | None
    folder: str
    subject: str
    sender: str
    recipients: list[str] = field(default_factory=list)
    sent_at: str | None = None
    size: int | None = None
    has_attachments: bool = False
    message_id_header: str = ""
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class FetchedMessage:
    preview: MessagePreview
    raw_rfc822: bytes


def normalize_tags(tags: list[str] | tuple[str, ...] | None) -> list[str]:
    """Strip, deduplicate (case-insensitively), and preserve order for tag lists."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in tags or []:
        clean = str(raw or "").strip()
        if not clean:
            continue
        key = clean.casefold()
        if key not in seen:
            seen.add(key)
            out.append(clean)
    return out


def matches_tags(message_tags: list[str], required_tags: list[str], mode: str = "any") -> bool:
    """Return True if message_tags satisfy required_tags under 'any' or 'all' (case-insensitive)."""
    req = [t.casefold() for t in normalize_tags(required_tags)]
    if not req:
        return True
    have = {t.casefold() for t in normalize_tags(message_tags)}
    if mode == "all":
        return all(t in have for t in req)
    return any(t in have for t in req)


def resolve_secret(account) -> str:
    """Look up the account's secret from its configured environment variable.

    Never returns or logs the secret in error messages.
    """
    var_name = (account.secret_env_var or "").strip()
    if not var_name or not ENV_VAR_RE.match(var_name):
        raise ConnectorError("Account secret_env_var is not a valid environment variable name.", status_code=400)
    value = os.environ.get(var_name, "")
    if not value:
        raise ConnectorError(
            f"Secret environment variable '{var_name}' is not set or empty on the server.",
            status_code=400,
        )
    return value
