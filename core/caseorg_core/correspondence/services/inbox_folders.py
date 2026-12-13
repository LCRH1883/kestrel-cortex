"""Folder navigation for locally archived Outlook correspondence."""

from collections import defaultdict

from django.core.cache import cache
from django.db.models import Count

from caseorg_core.documents.models import Acquisition, UseGrant

from ..connectors import ConnectorError, graph, list_account_folders
from ..connectors.sync import _state_folder, selected_folders
from ..models import MailAccount, MailArchivedMessage


def _ledger(user):
    return MailArchivedMessage.objects.filter(
        account__created_by=user, account__kind=MailAccount.Kind.MICROSOFT_GRAPH,
    ).exclude(evidence_label="")


def folder_labels(user, account_id, folder):
    return _ledger(user).filter(account_id=account_id, folder=folder).values("evidence_label")


def inbox_folders(user, *, proceeding="", unassigned=False):
    copies = Acquisition.objects.filter(evidence_item__area="correspondence")
    if proceeding:
        copies = copies.filter(grants__proceeding__code=proceeding, grants__status=UseGrant.Status.APPROVED)
    if unassigned:
        copies = copies.exclude(grants__status=UseGrant.Status.APPROVED)
    counts = defaultdict(dict)
    for row in (
        _ledger(user).filter(evidence_label__in=copies.values("evidence_item__label")).order_by()
        .values("account_id", "folder").annotate(total=Count("evidence_label", distinct=True))
    ):
        counts[row["account_id"]][row["folder"]] = row["total"]

    results = []
    for account in MailAccount.objects.filter(created_by=user, kind=MailAccount.Kind.MICROSOFT_GRAPH):
        stored = counts[account.pk]
        selected = selected_folders(account)
        if not (stored or selected):
            continue
        if not account.folder_paths and account.enabled and cache.add(f"outlook-inbox-folder-paths:{account.pk}", True, 60):
            # Older imports have folder keys but no display paths. Discover the names once and keep them locally.
            try:
                list_account_folders(account)
            except ConnectorError:
                pass

        paths = account.folder_paths
        keys = dict.fromkeys(stored)
        for ref in selected:
            if ref.startswith("id:"):
                keys.setdefault(_state_folder(account.shared_mailbox, ref[3:]))
            elif not any(path.casefold() == ref.casefold() for path in paths.values()):
                keys.setdefault(_state_folder(account.shared_mailbox, ref),
                                ref if ref.casefold() in graph.WELL_KNOWN_FOLDERS else None)
            else:
                for key, path in paths.items():
                    if path.casefold() == ref.casefold():
                        keys.setdefault(key)
        folders = [
            {"key": key, "path": paths.get(key) or keys[key] or f"Outlook folder {index}",
             "count": stored.get(key, 0)}
            for index, key in enumerate(sorted(keys), 1)
        ]
        results.append({"account_id": account.pk, "name": account.name, "mailbox": account.shared_mailbox,
                        "folders": sorted(folders, key=lambda folder: folder["path"].casefold())})
    return results
