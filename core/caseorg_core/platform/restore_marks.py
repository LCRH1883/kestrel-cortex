"""Which evidence lost its "not for court" mark or seal in a restore, for the person who sets them again.

The lists hold identities only (``restore_compare``). Each is looked up here through the usual access rules, every time:
what this person may not see in a case is only counted.
"""

from __future__ import annotations

from collections import Counter
from urllib.parse import quote

from caseorg_core.cases.models import Proceeding
from caseorg_core.chats.models import ChatSource
from caseorg_core.documents import scope
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.sync.models import SyncIdentity

from . import access, restore_compare

MESSAGES = "messages_not_for_court"


def _ids(model, uuids) -> dict[str, int]:
    return {str(uuid): int(pk) for uuid, pk in SyncIdentity.objects.filter(
        table_name=model._meta.db_table, uuid__in=uuids, deleted_at__isnull=True).values_list("uuid", "row_pk")}


def _items(marks) -> dict[tuple, int]:
    """{mark: the evidence item's number in this database}."""
    items = _ids(EvidenceItem, [uuid for kind, uuid in marks if kind != MESSAGES])
    chats = _ids(ChatSource, [uuid for kind, uuid in marks if kind == MESSAGES])
    of_chat = dict(ChatSource.objects.filter(pk__in=chats.values()).values_list("pk", "version__evidence_item_id"))
    return {(kind, uuid): of_chat.get(chats.get(uuid)) if kind == MESSAGES else items.get(uuid) for kind, uuid in marks}


def _seen(user, item_ids: set[int]) -> dict[int, dict]:
    found: dict[int, dict] = {}
    for case in Proceeding.objects.order_by("code"):
        if not access.can(user, access.READ_EVIDENCE, case):
            continue
        for item in scope.visible_items(case).filter(pk__in=item_ids - found.keys()):
            opens = scope.named_item(case, item.label) == item  # else the address would open another file
            found[item.pk] = {"label": item.label, "title": item.title, "case": case.code,
                              "url": f"/c/{case.code}/evidence/{quote(item.label, safe='')}" if opens else None}
    return found


def listing(marks: list[dict], user, *, restored: bool) -> dict:
    """{"counts": {kind: how many}, "named": [...], "hidden": how many are not named, "again": how many hold again}.
    Before the restore every mark still holds, so only afterwards does one that holds count as set again."""
    known = sorted({(m["kind"], m["uuid"]) for m in marks})
    holding = restore_compare.marks_now() if restored else set()
    left = [m for m in known if m not in holding]
    items = _items(left)
    seen = _seen(user, {pk for pk in items.values() if pk})
    named = [{"kind": m[0], **seen[items[m]]} for m in left if items[m] in seen]
    return {"counts": Counter(kind for kind, _ in known), "named": sorted(named, key=lambda n: (n["case"], n["label"], n["kind"])),
            "hidden": len(left) - len(named), "again": len(known) - len(left)}
