"""Read-only mail account connectors (IMAP + Microsoft Graph)."""

from .base import ConnectorError, FetchedMessage, MessagePreview, resolve_secret
from .sync import import_selected, preview_account

__all__ = [
    "ConnectorError",
    "FetchedMessage",
    "MessagePreview",
    "import_selected",
    "preview_account",
    "resolve_secret",
]
