"""Folders marked as sent mail.

The owner marks one or more of a mail account's selected folders (usually Outlook's
Sent Items) as sent mail. Every message archived from such a folder is recorded as sent
by the mailbox owner, whatever the addresses on it say. Unmarking a folder puts its
messages back to the direction worked out from their addresses.
"""

from __future__ import annotations

from collections.abc import Iterable

from ..connectors.sync import _state_folder
from ..models import Correspondence, MailAccount, MailArchivedMessage
from .ingest import direction_for

# Folder names mail programs use for sent mail. "sentitems" is Outlook's well-known name.
SENT_NAMES = frozenset({"sent", "sent items", "sent mail", "sent messages", "sentitems"})


def looks_sent(path: str, special: str = "") -> bool:
    """Whether a folder is probably the sent mail folder, so it can be ticked for the owner."""
    name = (path or "").replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].rsplit(".", 1)[-1]
    return special == "sent" or name.strip().casefold() in SENT_NAMES or (path or "").casefold() in SENT_NAMES


def _imap(account: MailAccount) -> bool:
    return account.kind != MailAccount.Kind.MICROSOFT_GRAPH


def _norm(account: MailAccount, value: str) -> str:
    return value.casefold() if _imap(account) else value


def is_sent_ref(account: MailAccount, ref: str) -> bool:
    """Whether a folder reference, as saved in allowed_folders, is marked as sent mail."""
    return _norm(account, ref) in {_norm(account, r) for r in account.sent_folders or []}


def sent_folder_keys(account: MailAccount) -> set[str]:
    """Archive folder keys (MailArchivedMessage.folder) of the folders marked as sent mail."""
    shared = account.shared_mailbox or ""
    keys: set[str] = set()
    for ref in account.sent_folders or []:
        if not _imap(account) and ref.startswith("id:"):
            keys.add(_state_folder(shared, ref[3:]))
            continue
        keys.add(_state_folder(shared, ref))
        if not _imap(account):
            keys |= {key for key, path in (account.folder_paths or {}).items() if path.casefold() == ref.casefold()}
    return {_norm(account, key) for key in keys}


def is_sent_key(account: MailAccount, key: str) -> bool:
    return bool(account.sent_folders) and _norm(account, key) in sent_folder_keys(account)


def _sent_labels() -> set[str]:
    labels: set[str] = set()
    for account in MailAccount.objects.all():
        if not account.sent_folders:
            continue
        keys = sent_folder_keys(account)
        rows = MailArchivedMessage.objects.filter(account=account).exclude(evidence_label="")
        labels |= {label for folder, label in rows.values_list("folder", "evidence_label")
                   if _norm(account, folder) in keys}
    return labels


def mark_sent(labels: Iterable[str]) -> int:
    """Record these messages as sent by the mailbox owner."""
    return (Correspondence.objects.filter(evidence_item__label__in=[label for label in labels if label])
            .exclude(direction=Correspondence.Direction.OUTGOING)
            .update(direction=Correspondence.Direction.OUTGOING))


def refresh_directions(account: MailAccount) -> int:
    """Re-apply the account's sent folders to everything already archived from it. Returns how many changed."""
    labels = set(MailArchivedMessage.objects.filter(account=account).exclude(evidence_label="")
                 .values_list("evidence_label", flat=True))
    if not labels:
        return 0
    sent = _sent_labels()
    changed = 0
    for corr in (Correspondence.objects.filter(evidence_item__label__in=labels)
                 .select_related("evidence_item").prefetch_related("participants")):
        want = (Correspondence.Direction.OUTGOING if corr.evidence_item.label in sent
                else direction_for([(p.role, p.address) for p in corr.participants.all()], corr.custodian))
        if corr.direction != want:
            corr.direction = want
            corr.save(update_fields=["direction"])
            changed += 1
    return changed
