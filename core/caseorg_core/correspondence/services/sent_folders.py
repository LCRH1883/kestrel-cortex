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
from . import ledger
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


def sent_items() -> set[int]:
    """The items archived from a folder marked as sent mail."""
    rows_sent: list[int] = []
    for account in MailAccount.objects.all():
        if not account.sent_folders:
            continue
        keys = sent_folder_keys(account)
        rows = MailArchivedMessage.objects.filter(account=account).exclude(evidence_label="")
        rows_sent += [pk for pk, folder in rows.values_list("pk", "folder") if _norm(account, folder) in keys]
    return set(ledger.item_ids(MailArchivedMessage.objects.filter(pk__in=rows_sent)))


def mark_sent(account: MailAccount, folder: str, remote_ids: Iterable[str]) -> int:
    """Record these messages of the account's folder as sent by the mailbox owner."""
    rows = MailArchivedMessage.objects.filter(account=account, folder=folder, remote_id__in=list(remote_ids))
    return (Correspondence.objects.filter(evidence_item__in=list(ledger.item_ids(rows)))
            .exclude(direction=Correspondence.Direction.OUTGOING)
            .update(direction=Correspondence.Direction.OUTGOING))


def refresh_directions(account: MailAccount) -> int:
    """Re-apply the account's sent folders to everything already archived from it. Returns how many changed."""
    items = set(ledger.item_ids(MailArchivedMessage.objects.filter(account=account).exclude(evidence_label="")))
    if not items:
        return 0
    sent = sent_items()
    changed = 0
    for corr in (Correspondence.objects.filter(evidence_item__in=items)
                 .select_related("evidence_item").prefetch_related("participants")):
        want = (Correspondence.Direction.OUTGOING if corr.evidence_item_id in sent
                else direction_for([(p.role, p.address) for p in corr.participants.all()], corr.custodian))
        if corr.direction != want:
            corr.direction = want
            corr.save(update_fields=["direction"])
            changed += 1
    return changed
