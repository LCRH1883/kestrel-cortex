"""Read-only mail account connectors (IMAP + Microsoft Graph)."""

from .base import ConnectorError, FetchedMessage, MailFolder, MessagePreview, normalize_tags, resolve_secret
from .sync import (
    import_selected,
    list_account_folders,
    preview_account,
    sync_allowed_folders,
    test_account_connection,
)

__all__ = [
    "ConnectorError",
    "FetchedMessage",
    "MailFolder",
    "MessagePreview",
    "import_selected",
    "list_account_folders",
    "normalize_tags",
    "preview_account",
    "resolve_secret",
    "sync_allowed_folders",
    "test_account_connection",
]
