"""Whether the case that owns an item can let it go, so another case may take it over (``ownership.take_over``).

An item filed by mistake and taken out again is back on "To file", but its first case still owns it. Nothing is
changed at that moment: whether it can go is worked out from the records when it is filed again, so an undo that came
from a paired copy, was made before this rule existed, or was only half done gives the same answer. It may go only
when no case has permission to use it, no record of any case refers to it, no safeguard is tied to one case, and the
email and all its attachments go together. What cannot be checked counts as in use.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass

from django.apps import apps
from django.db import transaction
from django.db.models import OuterRef, Q, Subquery

from caseorg_core.cases.models import Proceeding

from . import kept_uses, purge
from .models import Acquisition, CaseEvidence, DocumentVersion, EvidenceItem, FamilyLink, UseGrant, UseGrantChange
from .shared_split import CARRIED

log = logging.getLogger(__name__)

# Facts about the file itself, not about a case: they go wherever the item goes. What refers to them is still checked.
FILE_FACTS = CARRIED | {
    "chats.ChatSource", "correspondence.SourceMessageOccurrence", "documents.EvidenceDetails",
    "documents.MediaTranscript",
}
# Checked on their own below, or history that stays on the item and says what was decided in which case.
CHECKED_OR_HISTORY = {
    "documents.CaseEvidence", "documents.UseGrant", "documents.UseGrantChange", "documents.EvidenceItem",
    "review.InboxEntry", "review.Restriction", "review.RestrictionChange", "review.PrivilegeAssessment",
    "review.ReviewDecision", "review.PageView", "review.ReaderBookmark",
}
# Rows with an optional case: without one they apply everywhere, so they go with the item.
EVERYWHERE_WITHOUT_CASE = {"review.ItemTag"}


@dataclass(frozen=True)
class Hold:
    """One reason an item stays with its case. ``case_id`` is the case it comes from (None: no single case)."""

    case_id: int | None
    text: str


def _permissions(items, codes) -> list[Hold]:
    live = (UseGrant.objects.filter(acquisition__evidence_item__in=items).exclude(status=UseGrant.Status.REVOKED)
            .order_by("proceeding_id").values_list("proceeding_id", flat=True).distinct())
    found = [Hold(pk, f"{codes[pk]} still uses it or one of its attachments.") for pk in live]
    # Sync never makes a withdrawn permission usable again (sync.safety_merge), but the log of the change arrives: a
    # permission last approved, yet withdrawn here, was given back on a paired copy, so that case uses the item.
    last = UseGrantChange.objects.filter(grant=OuterRef("pk")).order_by("-changed_at", "-id").values("to_status")[:1]
    back = (UseGrant.objects.filter(acquisition__evidence_item__in=items, status=UseGrant.Status.REVOKED)
            .annotate(last=Subquery(last)).filter(last=UseGrant.Status.APPROVED)
            .order_by("proceeding_id").values_list("proceeding_id", flat=True).distinct())
    return found + [Hold(pk, f"It was filed in {codes[pk]} again on another computer.") for pk in back
                    if pk not in set(live)]


def _safeguards(items, codes) -> list[Hold]:
    """A tag or restriction made for one case would stop protecting the item in the next one."""
    from caseorg_core.review.models import PrivilegeAssessment, Restriction

    tagged = PrivilegeAssessment.objects.filter(
        item__in=items, superseded_by__isnull=True, proceeding__isnull=False,
    ).exclude(state=PrivilegeAssessment.State.NOT_ASSESSED).values_list("proceeding_id", flat=True)
    limited = Restriction.objects.filter(
        Q(item__in=items) | Q(acquisition__evidence_item__in=items), active=True, proceedings__isnull=False,
    ).values_list("proceedings", flat=True)
    return [Hold(pk, f"It has a privilege review made for {codes[pk]} only.") for pk in sorted(set(tagged))] + [
        Hold(pk, f"It has a restriction made for {codes[pk]} only.") for pk in sorted(set(limited))]


def _family(items) -> list[Hold]:
    """An email and its attachments go together. A message taken out of a mailbox file is its own item."""
    links = FamilyLink.objects.exclude(role=FamilyLink.Role.ARCHIVE_MEMBER)
    inside = Q(parent_version__evidence_item__in=items)
    if (links.filter(inside).exclude(child_item__in=items).exists()
            or links.filter(child_item__in=items).exclude(inside).exists()):
        return [Hold(None, "It belongs with an email or attachment that would stay behind.")]
    # A redacted or converted copy may be read only where its source may (``requires_parent_access``).
    made = Q(parent__evidence_item__in=items)
    versions = DocumentVersion.objects.filter(parent__isnull=False)
    if (versions.filter(made).exclude(evidence_item__in=items).exists()
            or versions.filter(evidence_item__in=items).exclude(made).exists()):
        return [Hold(None, "Another file was made from it, or it was made from another file.")]
    if EvidenceItem.objects.filter(copied_from__in=items).exclude(pk__in=[i.pk for i in items]).exists():
        return [Hold(None, "An evidence copy was made from it.")]
    return []


def _record_links(items) -> set[int]:
    """Cases with a hand-made link to one of these. Such links hold sync ids, not foreign keys."""
    from caseorg_core.correspondence.models import Correspondence
    from caseorg_core.sync.identity import uuids_for

    try:  # by name: core never imports a product module
        link = apps.get_model("arguments", "RecordLink")
    except LookupError:
        return set()
    ids = [*uuids_for(EvidenceItem.objects.filter(pk__in=[i.pk for i in items])).values(),
           *uuids_for(Correspondence.objects.filter(evidence_item__in=items)).values()]
    return set(link.objects.filter(Q(first_uuid__in=ids) | Q(second_uuid__in=ids))
               .values_list("proceeding_id", flat=True))


def _records(items, owner_id: int, codes) -> list[Hold]:
    """Every other record that refers to the items, their files or their text."""
    from caseorg_core.sync import registry

    found: dict[int | None, set[str]] = defaultdict(set)
    for pk in _record_links(items):
        found[pk].add("links between records")
    seen: dict = defaultdict(set)

    def walk(model, pks: set) -> None:
        pks = pks - seen[model]
        if not pks:
            return
        seen[model] |= pks
        for related, fk in purge._relations(model):
            name, kind = related._meta.label, registry.classify(related)
            # LOCAL and REBUILT rows are this machine's work lists and indexes, never case records.
            if name in CHECKED_OR_HISTORY or kind in (registry.LOCAL, registry.REBUILT):
                continue
            rows = related._base_manager.filter(**{f"{fk.name}__in": pks})
            if name in FILE_FACTS or kind == registry.DERIVED_KEPT:
                walk(related, set(rows.values_list("pk", flat=True)))
                continue
            if any(f.name == "proceeding" for f in related._meta.concrete_fields):
                cases = set(rows.order_by().values_list("proceeding_id", flat=True).distinct())
                if name in EVERYWHERE_WITHOUT_CASE:
                    cases.discard(None)
            else:
                cases = {None} if rows.exists() else set()
            for pk in cases:
                found[pk].add(str(related._meta.verbose_name_plural))

    walk(EvidenceItem, {i.pk for i in items})
    # A record that names no case belongs to the owner when no other case ever had the item.
    others = (UseGrant.objects.filter(acquisition__evidence_item__in=items).exclude(proceeding=owner_id).exists()
              or CaseEvidence.objects.filter(evidence_item__in=items).exclude(proceeding=owner_id).exists())
    if None in found and not others:
        found[owner_id] |= found.pop(None)
    return [
        Hold(pk, f"{codes[pk]} has records of it: {', '.join(sorted(kinds))}." if pk else "There are records of it.")
        for pk, kinds in sorted(found.items(), key=lambda kv: kv[0] or 0)
    ]


def _court_records(items, by_code) -> list[Hold]:
    """Filed, frozen and exhibited uses, in the words of the app that keeps them."""
    out = []
    for item in items:
        try:
            with transaction.atomic():
                kept = kept_uses.everywhere(item)
        except Exception:  # noqa: BLE001 - not knowing counts as in use
            log.exception("Could not check the kept uses of item %s", item.pk)
            return [Hold(None, "Whether a court record uses it could not be checked. Try again.")]
        out += [Hold(by_code.get(k["proceeding"]), k["detail"]) for k in kept]
    return out


def holds(items: list[EvidenceItem]) -> list[Hold]:
    """Why these items (an email with all its attachments, or one file) must stay with the case that owns them.
    Empty: nothing needs them there. Reads only."""
    owners = {i.proceeding_id for i in items}
    if len(owners) != 1 or None in owners:
        return [Hold(None, "It and its attachments do not belong to the same case.")]
    if any(i.trashed_at is not None for i in items):
        return [Hold(None, "It or one of its attachments is in the Trash.")]
    owner_id = owners.pop()
    codes = dict(Proceeding.all_objects.values_list("pk", "code"))
    if found := _permissions(items, codes):
        return found
    court = _court_records(items, {code: pk for pk, code in codes.items()})
    return list(dict.fromkeys(
        [*court, *_safeguards(items, codes), *_family(items), *_records(items, owner_id, codes)]))


def told_in(case: Proceeding, found: list[Hold]) -> list[str]:
    """The reasons as they may be read inside ``case``: what another case holds is never named there."""
    return list(dict.fromkeys(
        h.text if h.case_id in (None, case.pk) else "It is still used outside this case." for h in found))


def lock(items) -> list[EvidenceItem]:
    """The items, held with their permissions until the transaction ends, so none is approved again meanwhile."""
    locked = list(EvidenceItem.objects.select_for_update(of=("self",)).filter(pk__in={i.pk for i in items})
                  .order_by("pk"))
    list(Acquisition.objects.select_for_update(of=("self",)).filter(evidence_item__in=locked).order_by("pk"))
    list(UseGrant.objects.select_for_update(of=("self",)).filter(acquisition__evidence_item__in=locked)
         .order_by("pk"))
    return locked
