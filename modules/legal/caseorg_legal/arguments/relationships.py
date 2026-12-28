"""Read existing associations in either direction. Resolve destinations through Catalog again."""

from collections import defaultdict

from django.db.models import F, Q

from caseorg_core.cases.links import linked_cases
from caseorg_core.cases.merge_models import merges, resolve, with_merged
from caseorg_core.cases.models import Position
from caseorg_core.cases.party_models import ClaimParty, PartyLink
from caseorg_core.chats.models import ChatReviewPerson
from caseorg_core.chats.services import appearances
from caseorg_core.chronology.models import ClaimEvent, EventAccount, EventRole
from caseorg_core.chronology.services import View
from caseorg_core.documents import scope
from caseorg_core.drafts.models import DocumentSourceLink, NoteBlockLink
from caseorg_legal.analysis.models import IncidentEvent
from caseorg_legal.applications.models import ApplicationMaterial
from caseorg_legal.authorities.models import PinpointUse
from caseorg_legal.binders.models import BinderLeaf, BinderPlacement
from caseorg_legal.legislation.models import SectionUse
from caseorg_legal.register.correspondence_models import CorrespondenceEntryVersion
from caseorg_legal.register.visibility import visible_family_versions

from .chat_records import printed_senders, sections, sender_copies
from .record_sources import destinations
from .models import ArgumentEvidence
from .records import KINDS, field, valid_key
from .services import visible_uses


def related(catalog, kind, obj):
    case = catalog.case
    ids = defaultdict(set)
    extras = []
    query = catalog.query

    own = with_merged([obj.pk]) if kind == "person" else {obj.pk}

    def join(left, right, rows, a, b):
        if kind == left:
            ids[right].update(rows.filter(**{a + "__in": own}).order_by().values_list(b, flat=True))
        if kind == right:
            ids[left].update(rows.filter(**{b + "__in": own}).order_by().values_list(a, flat=True))

    def reference(left, right, rows, column, foreign="pk"):
        if kind == left:
            refs = rows.filter(**{foreign: obj.pk}).values_list(column, flat=True)
            keys = [str(r) for r in refs if r and valid_key(right, str(r))]
            ids[right].update(query(right).filter(**{KINDS[right].key + "__in": keys}).values_list("pk", flat=True))
        elif kind == right:
            key = field(obj, KINDS[right].key)
            ids[left].update(rows.filter(**{column: key}).values_list(foreign, flat=True))

    if kind == "case":
        for _, other in linked_cases(case):
            yield {"group": "Other cases", "title": other.label or other.title or "Linked case",
                   "reference": other.code, "url": f"/c/{other.code}/case"}
        return
    if kind == "review":
        # Automatic links are already present in the owner's open review.
        return
    if kind in {"person", "claim", "argument", "event", "application", "document", "mail"}:
        join("person", "person", PartyLink.objects.all(), "from_party_id", "to_party_id")
        join("claim", "person", query("claim"), "pk", "advanced_by__party_id")
        join("claim", "person", Position.objects.filter(claim__proceeding=case), "claim_id", "party__party_id")
        sides = ClaimParty.objects.filter(claim__proceeding=case)
        join("claim", "person", sides, "claim_id", "party__party_id")
        join("claim", "person", sides, "claim_id", "group__members__party__party_id")
        join("argument", "person", query("argument"), "pk", "party__party_id")
        join("document", "person", query("document"), "pk", "party__party_id")
        join("document", "person", query("document"), "pk", "filer_links__party__party_id")
        join("application", "person", query("application"), "pk", "applicant__party_id")
        join("application", "person", query("application"), "pk", "respondents__party_id")
        join("event", "person", EventRole.objects.all(), "event_id", "party_id")
        if kind in {"mail", "person"}:
            if kind == "mail":
                ids["person"].update(obj.correspondence.participants.filter(
                    party_verified=True).values_list("party_id", flat=True))
            else:
                ids["mail"].update(query("mail").filter(
                    correspondence__participants__party_verified=True,
                    correspondence__participants__party=obj).values_list("pk", flat=True))
    if kind in {"chat", "evidence", "file", "mail"}:
        yield from destinations(catalog, kind, obj, ids)
    if kind == "person":
        ids["evidence"].update(sender_copies(catalog, obj))
        labels = [chat["label"] for chat in appearances.for_case(obj.pk, case)
                  if chat["messages"] or chat["mentions"]["confirmed"]]
        chats = catalog.permitted_rows("chat", query("chat").filter(label__in=labels))
        ids["chat"].update(chat.pk for chat in chats)
        rows = sections(catalog).filter(source_version__evidence_item_id__in=ids["chat"])
        ids["evidence"].update(item for item, party in printed_senders(catalog, rows) if party == obj.pk)
        for row in ChatReviewPerson.objects.filter(
            party=obj, review__owner=catalog.user, review__proceeding=case,
        ).select_related("review").only("review__name", "sender_seq"):
            extras.append({"group": "Chats", "title": row.review.name, "reference": "Private import",
                           "url": f"/c/{case.code}/chats?review={row.review_id}&msg={row.sender_seq}"})

    join("claim", "event", ClaimEvent.objects.all(), "claim_id", "event_id")
    join("incident", "event", IncidentEvent.objects.all(), "incident_id", "event_id")
    join("proposition", "event", query("proposition"), "pk", "event_id")
    join("argument", "claim", query("argument"), "pk", "claim_id")
    for target in ("claim", "argument"):
        join(target, "section", SectionUse.objects.filter(proceeding=case), target + "_id", "section_id")
        pins = PinpointUse.objects.filter(proceeding=case).filter(
            Q(pinpoint__anchor=None) | Q(pinpoint__anchor__version__in=catalog.versions))
        join(target, "authority", pins, target + "_id", "pinpoint__authority_id")

    if kind in {"event", "person"}:
        view = View(case)
        accounts = EventAccount.objects.filter(event__in=query("event")).filter(
            **{"event" if kind == "event" else "party": obj}
        ).select_related("anchor__version", "evidence_use__anchor__version")
        for account in accounts:
            if view.account_visible(account):
                if kind == "person":
                    ids["event"].add(account.event_id)
                else:
                    ids["person"].add(account.party_id)
                    anchor = account.evidence_use.anchor if account.evidence_use_id else account.anchor
                    if anchor:
                        ids["evidence"].add(anchor.version.evidence_item_id)

    if kind in {"claim", "argument", "proposition"}:
        filters = {kind: obj} if kind != "argument" else {
            "pk__in": ArgumentEvidence.objects.filter(argument=obj).values("evidence_use_id")}
        uses = visible_uses(case, **filters)
        for use in uses:
            ids["evidence"].add(use.evidence_item_id)
            ids["claim"].add(use.claim_id)
            ids["proposition"].add(use.proposition_id)
        if kind == "proposition":
            ids["argument"].update(ArgumentEvidence.objects.filter(
                argument__proceeding=case, evidence_use_id__in=[use.pk for use in uses],
            ).values_list("argument_id", flat=True))
    join("authority", "evidence", query("authority"), "pk", "evidence_item_id")
    if kind in {"document", "application", "mail", "letter", "binder"}:
        versions = visible_family_versions(case)
        register = versions.filter(Q(acquisition=None) | Q(
            acquisition__in=scope.visible_acquisitions(case),
            acquisition__evidence_item_id=F("document_version__evidence_item_id"),
            acquisition__blob_id=F("document_version__blob_id")))
        join("document", "document", query("document"), "pk", "related_family_id")
        join("document", "evidence", register, "family_id", "document_version__evidence_item_id")
        join("document", "mail", register, "family_id", "source_correspondence__correspondence__email__pk")
        join("application", "document", query("application"), "pk", "notice_family_id")
        materials = ApplicationMaterial.objects.filter(Q(version=None) | Q(version__in=versions))
        join("application", "document", materials, "application_id", "family_id")
        letters = CorrespondenceEntryVersion.objects.filter(document_version__in=catalog.versions)
        join("letter", "evidence", letters, "entry_id", "document_version__evidence_item_id")
        join("letter", "evidence", query("letter"), "pk", "promoted_evidence_id")
        for model in (BinderPlacement, BinderLeaf):
            join("binder", "evidence", model.objects.filter(version__in=catalog.versions),
                 "edition_id", "version__evidence_item_id")

    if kind in {"draft", "task", "claim", "mail", "evidence", "event", "authority"}:
        tasks = query("task")
        join("task", "draft", tasks, "pk", "draft_id")
        reference("task", "claim", tasks, "claim_local_id")
        reference("task", "mail", tasks, "correspondence_label")
        reference("task", "evidence", tasks, "evidence_label")
        sources = DocumentSourceLink.objects.filter(
            revision_id=F("revision__document__head_id"), version__in=catalog.versions)
        join("draft", "evidence", sources, "revision__document_id", "version__evidence_item_id")
        for target, name in (("claim", "claim"), ("mail", "correspondence"), ("event", "chronology"),
                             ("authority", "authority"), ("evidence", "evidence")):
            blocks = NoteBlockLink.objects.filter(target_kind=name, document__proceeding=case)
            reference("draft", target, blocks, "target_ref", "document_id")

    if ids["person"]:
        into = merges()
        ids["person"] = {resolve(pk, into) for pk in ids["person"] if pk}
    ids[kind].discard(obj.pk)
    for other, keys in ids.items():
        keys.discard(None)
        if keys:
            for record in catalog.permitted_rows(other, query(other).filter(pk__in=keys).order_by("pk")):
                yield catalog.destination(other, record)
    yield from extras
