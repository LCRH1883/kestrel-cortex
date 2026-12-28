"""One person of a case with every record behind their numbers: what ``summary`` counted, written out."""

from __future__ import annotations

from urllib.parse import quote

from caseorg_core.cases import groups
from caseorg_core.cases.models import ClaimParty, PartyGroup
from caseorg_core.chats.models import ChatMention
from caseorg_core.chats.services import visible as chats_visible
from caseorg_core.documents import scope
from caseorg_core.documents.models import EvidenceItem

from ..analysis.document_models import DocumentJob
from ..analysis.mention_models import MentionRow
from ..analysis.services import mention_reviews
from ..register.correspondence_models import CorrespondenceEntry
from . import case_note, speaks_to
from .summary import LINKED, NAMED, SOURCE, TESTIMONY, CaseRecords

WHY = {TESTIMONY: "Their testimony", NAMED: "Names them", SOURCE: "Source of one of their events", LINKED: "You linked this file"}
SHOWN = 200  # emails and letters written out; the total is given beside them
JOBS = 5  # the newest scans looked at for names still to review


def for_person(proceeding, person: int, *, user, now=None) -> dict | None:
    records = CaseRecords(proceeding, now=now)
    if person not in records.people:
        return None
    return {
        **records.row(person),
        **{f"{key}_records": value for key, value in speaks_to.person_lines(records, person).items()},
        "files_records": _files(records, person),
        "messages_records": _messages(records, person)[:SHOWN],
        "why": case_note.payload(proceeding, person),
        "party_claims": _party_claims(proceeding, records, person),
        "to_review": {"files": _names_in_files(proceeding, records, person, user),
                      "chats": _names_in_chats(proceeding, records, person)},
    }


def _files(records, person) -> list[dict]:
    """The newest first, undated ones last. Items kept out of court carry their usual badge."""
    reasons = records.files[person]
    items = list(EvidenceItem.objects.filter(pk__in=reasons).select_related("details").order_by("label"))
    flags = scope.flags_for_items(records.proceeding, items)
    out = []
    for item in items:
        details = getattr(item, "details", None)
        out.append({"label": item.label, "title": item.title, "flags": flags.get(item.pk, []),
                    "date": item.document_date, "precision": details.date_precision if details else "day",
                    "url": f"{records.base}/evidence/{quote(item.label, safe='')}",
                    "reasons": [WHY[why] for why in WHY if why in reasons[item.pk]]})
    return sorted(out, key=lambda f: f["date"].isoformat() if f["date"] else "", reverse=True)


def _messages(records, person) -> list[dict]:
    """The emails and letters they sent, the newest first."""
    m = records.messages
    emails = [{"kind": "email", **{k: v for k, v in email.items() if k != "item"}}
              for email in m.emails_by_item(m.emails[person].values())]
    letters = [{"kind": "letter", "label": "", "title": e.subject, "date": e.sent_on or e.correspondence_date,
                "url": f"{records.base}/correspondence/letter-{e.pk}"}
               for e in CorrespondenceEntry.objects.filter(pk__in=m.letters[person]).only(
                   "id", "subject", "sent_on", "correspondence_date").order_by("id")]
    return sorted(emails + letters, key=lambda x: x["date"].isoformat() if x["date"] else "", reverse=True)


def _party_claims(proceeding, records, person) -> int:
    """Claims they bring or answer. Kept apart: being a party to a claim says nothing about what they can speak to."""
    links = ClaimParty.objects.filter(claim__proceeding=proceeding)
    claims = {claim for claim, party in links.filter(party__isnull=False).values_list("claim_id", "party__party_id")
              if records.person(party) == person}
    mine = [g.pk for g in PartyGroup.objects.filter(proceeding=proceeding)
            if any(records.person(member.party_id) == person for member in groups.group_members(g))]
    return len(claims | set(links.filter(group__in=mine).values_list("claim_id", flat=True)))


# ------------------------------------------------------------------ names still to review: never part of a count


def _names_in_chats(proceeding, records, person) -> int:
    ids = [pk for pk in records.recorded_ids if records.person(pk) == person]
    return ChatMention.objects.filter(proceeding=proceeding, source__in=[s.pk for s in chats_visible.sources(proceeding)],
                                      party_id__in=ids, status=ChatMention.Status.CANDIDATE).count()


def _names_in_files(proceeding, records, person, user) -> dict | None:
    """Possible names in the newest of this user's name scans that still has some, with the link that opens them.

    A scan opens only for whoever started it, and only while every file in it may be seen, so the rest are skipped.
    """
    ids = [pk for pk in records.recorded_ids if records.person(pk) == person]
    jobs = DocumentJob.objects.filter(proceeding=proceeding, actor=user, items__operation="mentions").distinct()
    now = None
    for job in jobs.order_by("-created_at")[:JOBS]:
        versions = list(job.items.values_list("version__evidence_item_id", "version__blob_id"))
        if any(pair not in records.view.sc.pairs for pair in versions):
            continue
        rows = [row for pk in ids for row in mention_reviews.job_rows(job).filter(
            kind=MentionRow.Kind.NAME, candidates__contains=[pk]).select_related("item")]
        if not rows:
            continue
        now = now or mention_reviews.people(proceeding)
        decisions = mention_reviews.decisions_for(rows)
        groups_of = {row.pk: seen.group for row in rows
                     if (seen := mention_reviews.seen(row, decisions, now)).status in mention_reviews.PENDING
                     and person in seen.offered}
        if groups_of:
            only = set(groups_of.values())
            group = f"&group={only.pop()}" if len(only) == 1 else ""
            return {"count": len(groups_of), "url": f"{records.base}/analysis/documents?view=names&job={job.pk}{group}"}
    return None
