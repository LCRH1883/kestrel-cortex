"""Which evidence of one case is also in another: the one answer the linked-case panel, sending and the link picker use.

Both sides are first cut down to what each case may see now, so a sealed, withdrawn or trashed item (or version) on
either side matches nothing. For each pair the first rule that fits gives the reason:

1. ``shared``: the same record, allowed in both cases (items shared before evidence was kept per case);
2. ``copy_sent`` / ``copy_received``: one is a recorded copy of the other;
3. ``same_file``: a version in each has the same fingerprint, the file is not empty and both are the same kind of item
   (evidence, court document or correspondence);
4. ``same_email``: both are the same email saved separately, so their files differ: the same message ID, sender address
   and sent time (``correspondence.services.same_email``), and the same kind of item.

Never by title, number, file name or date. A match only says the item is there: it gives no access to it.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from django.db.models import Q

from caseorg_core.cases.models import Proceeding
from caseorg_core.platform.access import READ_EVIDENCE, can

from . import scope
from .models import Acquisition, DocumentVersion, EvidenceItem, LabelAlias, UseGrant

SHARED, COPY_SENT, COPY_RECEIVED, SAME_FILE, SAME_EMAIL = (
    "shared", "copy_sent", "copy_received", "same_file", "same_email")
_ORDER = (SHARED, COPY_SENT, COPY_RECEIVED, SAME_FILE, SAME_EMAIL)


@dataclass(frozen=True)
class Match:
    item: EvidenceItem  # as it is in the other case
    basis: str
    has_newest: bool  # the other case has the newest file this case sees (true when there is no file to compare)
    other_version: bool  # the newest file each case sees is not the same one (never said of ``same_email``: see rule 4)


def basis_label(basis: str, other: Proceeding) -> str:
    return {
        SHARED: "Shared record",
        COPY_SENT: f"Copy sent to {other.code}",
        COPY_RECEIVED: f"Copy received from {other.code}",
        SAME_FILE: "Same file",
        SAME_EMAIL: "Same email, saved separately",
    }[basis]


class _Files:
    """The fingerprints each item has through the versions its case may see. One query."""

    def __init__(self, versions):
        self.all: dict[int, set[str]] = defaultdict(set)
        self.filled: dict[int, set[str]] = defaultdict(set)  # leaving out empty files
        self.newest: dict[int, str] = {}
        for item_id, sha, size in versions.order_by("evidence_item_id", "number").values_list(
                "evidence_item_id", "blob__sha256", "blob__size"):
            self.all[item_id].add(sha)
            self.newest[item_id] = sha
            if size:
                self.filled[item_id].add(sha)


def _by_name(case: Proceeding, items: Iterable[EvidenceItem]) -> dict[str, set[int]]:
    """Each number, current or earlier, by which ``case`` knows one of ``items``. A number that belongs to an item of
    the case's own never stands for one shared with it, even when its own item is hidden."""
    items = list(items)
    names: dict[str, set[int]] = defaultdict(set)
    for item in items:
        names[item.label].add(item.pk)
    for item_id, label in LabelAlias.objects.filter(evidence_item__in=[i.pk for i in items]).values_list(
            "evidence_item_id", "label"):
        names[label].add(item_id)
    foreign = {i.pk for i in items if i.proceeding_id != case.pk}
    if foreign:
        wanted = [label for label, pks in names.items() if pks & foreign]
        own = set(EvidenceItem.objects.filter(proceeding=case, label__in=wanted).values_list("label", flat=True))
        own |= set(LabelAlias.objects.filter(evidence_item__proceeding=case, label__in=wanted)
                   .values_list("label", flat=True))
        for label in own:
            names[label] -= foreign
    return names


def matches(case: Proceeding, items: Iterable[EvidenceItem], other: Proceeding) -> dict[int, list[Match]]:
    """{item id: its matches in ``other``, best reason first}, for the ``items`` that ``case`` sees and that have any.

    The number of queries does not depend on how many items are asked about."""
    from caseorg_core.correspondence.services import same_email

    if case.pk == other.pk:
        return {}
    here = {i.pk: i for i in scope.visible_items(case).filter(pk__in=[i.pk for i in items])}
    if not here:
        return {}
    files = _Files(scope.all_visible_versions(case).filter(evidence_item__in=here))
    names = _by_name(case, here.values())
    received = {i.origin_item_label for i in here.values() if i.origin_proceeding_id == other.pk} - {""}
    prints = set().union(*files.filled.values())

    visible = scope.visible_items(other)
    versions = scope.all_visible_versions(other)
    same = set(versions.filter(blob__sha256__in=prints).values_list("evidence_item_id", flat=True)) if prints else set()
    emails = same_email.of_items(case, here)
    other_emails = same_email.with_ids(other, {email.message_id for email in emails.values()})
    there = {i.pk: i for i in visible.filter(
        Q(pk__in=here) | Q(pk__in=same) | Q(pk__in=other_emails)
        | Q(origin_proceeding=case, origin_item_label__in=names)
        | Q(label__in=received) | Q(label_aliases__label__in=received)
    ).distinct()}
    if not there:
        return {}
    other_files = _Files(versions.filter(evidence_item__in=there))
    other_names = _by_name(other, there.values()) if received else {}

    # The first rule to claim a pair keeps it.
    pairs: dict[tuple[int, int], str] = {(pk, pk): SHARED for pk in here.keys() & there.keys()}
    for copy in there.values():
        if copy.origin_proceeding_id == case.pk and copy.origin_item_label:
            for pk in names.get(copy.origin_item_label, ()):
                pairs.setdefault((pk, copy.pk), COPY_SENT)
    for item in here.values():
        if item.origin_proceeding_id == other.pk and item.origin_item_label:
            for pk in other_names.get(item.origin_item_label, ()):
                pairs.setdefault((item.pk, pk), COPY_RECEIVED)
    holders: dict[tuple[str, str], list[int]] = defaultdict(list)
    for pk, item in there.items():
        for sha in other_files.filled.get(pk, ()):
            holders[item.area, sha].append(pk)
    for pk, item in here.items():
        for sha in files.filled.get(pk, ()):
            for match in holders.get((item.area, sha), ()):
                pairs.setdefault((pk, match), SAME_FILE)
    senders: dict[tuple, list[int]] = defaultdict(list)
    for pk, email in other_emails.items():
        if pk in there:
            senders[there[pk].area, email].append(pk)
    for pk, email in emails.items():
        for match in senders.get((here[pk].area, email), ()):
            pairs.setdefault((pk, match), SAME_EMAIL)

    out: dict[int, list[Match]] = defaultdict(list)
    for (pk, match), basis in sorted(pairs.items(), key=lambda p: (_ORDER.index(p[1]), p[0][1])):
        newest, newest_there = files.newest.get(pk), other_files.newest.get(match)
        out[pk].append(Match(
            item=there[match], basis=basis,
            has_newest=newest is None or newest in other_files.all.get(match, ()),
            other_version=bool(basis != SAME_EMAIL and newest and newest_there and newest != newest_there),
        ))
    return dict(out)


def in_case(case: Proceeding, item: EvidenceItem, other: Proceeding) -> list[Match]:
    """``item``, which ``case`` sees, as it is in ``other``."""
    return matches(case, [item], other).get(item.pk, [])


def held_elsewhere(user, sha256: str, *, besides: Iterable[EvidenceItem] = ()) -> bool:
    """Does a case, or the Inbox, hold this very file as an item other than ``besides``, where it may be seen now?

    A sealed, withdrawn or trashed one does not count: saying "held elsewhere" would tell of it."""
    from . import file_problems

    held = Acquisition.objects.filter(blob__sha256=sha256).exclude(evidence_item__in=[i.pk for i in besides])
    cases = Proceeding.objects.filter(grants__acquisition__in=held, grants__status=UseGrant.Status.APPROVED).distinct()
    if any(can(user, READ_EVIDENCE, case) and scope.visible_acquisitions(case).filter(pk__in=held).exists()
           for case in cases):
        return True
    return bool(file_problems.in_inbox(
        DocumentVersion.objects.filter(blob__sha256=sha256, evidence_item__acquisitions__in=held)
        .values_list("pk", flat=True)))
