"""Is a stored email the same message as one stored elsewhere? For ``documents.shared_items``, rule 4.

A message ID can be forged or repeated, so three values must agree: the ID, the sender's address and the sent time. A
missing one means no answer. Each case is asked only through the stored email it may see: an evidence copy has no
message record of its own, so it uses its original's, and only while that original is visible in the same case.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from django.db.models import F

from caseorg_core.documents import scope
from caseorg_core.documents.models import EvidenceItem

from ..models import Correspondence, CorrespondenceParticipant, EmailMessage

# A time known only to the day would make different messages look alike.
EXACT = (Correspondence.Precision.SECOND, Correspondence.Precision.MINUTE)


@dataclass(frozen=True)
class Email:
    message_id: str
    sender: str
    sent_at: datetime


def of_items(case, item_ids: Iterable[int]) -> dict[int, Email]:
    """{item id: the email it is}, for the items of ``case`` that are one."""
    wanted = set(item_ids)
    originals = set(EvidenceItem.objects.filter(pk__in=wanted, copied_from__isnull=False)
                    .values_list("copied_from_id", flat=True))
    found = _emails(case, correspondence__evidence_item__in=wanted | originals)
    return {pk: email for pk, email in found.items() if pk in wanted}


def with_ids(case, message_ids: set[str]) -> dict[int, Email]:
    """{item id: the email it is}, for every item of ``case`` that is an email with one of these message IDs."""
    return _emails(case, message_id__in=message_ids) if message_ids else {}


def _emails(case, **which) -> dict[int, Email]:
    visible = scope.all_visible_versions(case)
    messages = list(
        EmailMessage.objects.filter(
            native_version__in=visible, native_version__evidence_item_id=F("correspondence__evidence_item_id"),
            correspondence__sent_at__isnull=False, correspondence__date_precision__in=EXACT, **which,
        ).exclude(message_id="").values_list(
            "correspondence_id", "correspondence__evidence_item_id", "native_version__blob_id",
            "native_version__number", "message_id", "correspondence__sent_at")
    )
    if not messages:
        return {}
    senders: dict[int, set[str]] = defaultdict(set)
    for pk, address in CorrespondenceParticipant.objects.filter(
            correspondence__in=[m[0] for m in messages], role=CorrespondenceParticipant.Role.FROM,
            ).values_list("correspondence_id", "address"):
        senders[pk].add(address.strip().lower())
    out: dict[int, Email] = {}
    files = {}
    for pk, item_id, blob_id, number, message_id, sent_at in messages:
        if len(senders[pk]) != 1 or "" in senders[pk]:
            continue
        out[item_id] = Email(message_id, next(iter(senders[pk])), sent_at)
        files[item_id] = (blob_id, number)
    for copy_id, original, version, blob_id in visible.filter(evidence_item__copied_from__in=list(files)).values_list(
            "evidence_item_id", "evidence_item__copied_from_id", "evidence_item__copied_from_version", "blob_id"):
        if blob_id == files[original][0] and version in (None, files[original][1]):
            out.setdefault(copy_id, out[original])
    return out
