"""Which people a found name can still be, which earlier review applies to a mention row, and the row's status.

A row keeps the candidates matched when its batch ran. They are mapped here at read time through today's merges, to
current people of the case, without pairs a reviewer has since ruled out. Nothing here writes anything.

Matching a decision to a row mirrors ``document_reviews.reviewed_rows``. The same reading matches by occurrence
fingerprint. Another reading of the same version matches only when the stored source key and source hash are
identical, which means the same bytes and the same text at the same place. Earlier text is never substituted.
"""

import hashlib
from dataclasses import dataclass

from django.db.models import Exists, F, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from django.db.models.fields.json import KeyTextTransform

from caseorg_core.cases import case_people, name_rejections
from caseorg_core.cases.merge_models import active_merges
from caseorg_core.cases.models import Party

from ..mention_models import MentionDecision, MentionRow
from .decision_input import recorded_reviewer

Outcome = MentionDecision.Outcome
PENDING = ("pending", "excluded", "changed")  # what a reviewer still has to decide
STATUSES = ("pending", "excluded", "changed", "decided", "open", "unread")


@dataclass(frozen=True)
class People:
    """Today's view of the people of one case: members, merges and ruled-out (person, name) pairs."""

    members: frozenset
    merges: dict
    rejected: frozenset

    def resolve(self, party_id):
        return name_rejections.resolve(int(party_id), self.merges)


def people(proceeding) -> People:
    merges = dict(active_merges().values_list("merged_id", "kept_id"))
    return People(frozenset(case_people.party_ids(proceeding)), merges,
                  name_rejections.active_pairs(proceeding, merges))


def effective_candidates(row, now: People) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """(people offered now, people matched when found but not offered now), each in the order matched."""
    resolved = []
    for party_id in row.candidates if row.kind == MentionRow.Kind.NAME else ():
        kept = now.resolve(party_id)
        if kept not in resolved:
            resolved.append(kept)
    offered = tuple(p for p in resolved if p in now.members and (p, row.term) not in now.rejected)
    return offered, tuple(p for p in resolved if p not in offered)


def group_key(row, offered) -> str:
    """p<id> one person; s<hash> a name several people share; x no one left; d / da dates; u unread text."""
    if row.kind == MentionRow.Kind.UNREAD:
        return "u"
    if row.kind == MentionRow.Kind.DATE:
        return "da" if len(row.readings) > 1 else "d"
    if not offered:
        return "x"
    if len(offered) == 1:
        return f"p{offered[0]}"
    # The people offered, not the written name, key the group, so no name can be recovered from a URL.
    return "s" + hashlib.sha256(",".join(map(str, sorted(offered))).encode()).hexdigest()[:8]


def reviewed_mentions(query, proceeding):
    """Annotate rows with ``decision_id`` (final), ``open_id`` (wording kept) and ``seen_before``."""
    same_place = MentionDecision.objects.filter(
        proceeding=proceeding, locator=OuterRef("locator"), kind=OuterRef("kind"),
        anchor__version_id=OuterRef("item__version_id"),
    )
    exact = Q(fingerprint=OuterRef("fingerprint"), anchor__run_id=OuterRef("item__run_id"))
    earlier = (Q(key=OuterRef("source_key"), hash=OuterRef("item__source_hash"))
               & ~Q(key="") & ~Q(anchor__run_id=OuterRef("item__run_id")))
    keyed = same_place.annotate(key=KeyTextTransform("source_key", "provenance"),
                                hash=KeyTextTransform("source_hash", "provenance"))

    def first(outcomes):
        # A review of this very reading wins over one carried from another reading, and of those the
        # latest wins: a person may have been linked again after the first review was ruled out.
        here = keyed.filter(exact, outcomes).order_by("id").values("pk")[:1]
        there = keyed.filter(earlier, outcomes).order_by("-id").values("pk")[:1]
        return Coalesce(Subquery(here), Subquery(there))

    return query.annotate(decision_id=first(~Q(outcome=Outcome.KEEP_READINGS)),
                          open_id=first(Q(outcome=Outcome.KEEP_READINGS)), seen_before=Exists(same_place))


def job_rows(job):
    """Mention rows of a job's completed scans in their pinned readings, with their reviews."""
    return reviewed_mentions(MentionRow.objects.filter(
        item__job=job, item__state="completed", item__operation="mentions", block__run_id=F("item__run_id"),
    ), job.proceeding)


def status(row, decision, opened, offered, now: People) -> str:
    """One of STATUSES. ``decision`` and ``opened`` are the MentionDecisions the annotations point at, or None.

    The caller loads ``decision.anchor`` (its run) and ``row.item``. A link carried from another reading to someone
    this name no longer offers becomes "changed" and goes back to the reviewer. Nothing is decided automatically.
    """
    if row.kind == MentionRow.Kind.UNREAD:
        return "unread"
    if decision is not None:
        carried = decision.anchor.run_id != row.item.run_id
        if carried and decision.outcome == Outcome.LINKED and now.resolve(decision.party_id) not in offered:
            return "changed"
        return "decided"
    if opened is not None:
        return "open"
    if row.kind == MentionRow.Kind.NAME and not offered:
        return "excluded"
    return "pending"


@dataclass(frozen=True)
class Seen:
    """One row as a reviewer sees it now."""

    offered: tuple
    excluded: tuple
    decision: MentionDecision | None
    opened: MentionDecision | None
    status: str
    group: str


def decisions_for(rows) -> dict:
    """The decisions a page of annotated rows points at, with their anchors, in one query."""
    ids = {pk for r in rows for pk in (r.decision_id, r.open_id) if pk}
    return MentionDecision.objects.select_related("anchor").in_bulk(ids) if ids else {}


def seen(row, decisions, now: People) -> Seen:
    """``row`` comes from ``job_rows`` with ``item`` loaded; ``decisions`` from ``decisions_for``."""
    offered, excluded = effective_candidates(row, now)
    decision, opened = decisions.get(row.decision_id), decisions.get(row.open_id)
    return Seen(offered, excluded, decision, opened, status(row, decision, opened, offered, now),
                group_key(row, offered))


def walk(query, size=200):
    """Rows of ``query`` in id order, a page at a time, without holding a server-side cursor open."""
    after = 0
    while True:
        page = list(query.filter(pk__gt=after).order_by("pk")[:size])
        yield page
        if len(page) < size:
            return
        after = page[-1].pk


def next_pending(job, *, after=0, group=None, source=None, now: People | None = None):
    """First row after ``after`` still needing review, optionally limited to a group or source."""
    now = now or people(job.proceeding)
    query = job_rows(job).exclude(kind=MentionRow.Kind.UNREAD).filter(pk__gt=after).select_related("item")
    if source is not None:
        query = query.filter(item_id=source)
    for page in walk(query):
        decisions = decisions_for(page)
        for row in page:
            view = seen(row, decisions, now)
            if view.status in PENDING and (group is None or view.group == group):
                return row, view
    return None


def decision_json(decision, names=None):
    """A decision as the API shows it. ``names`` maps person ids to names; missing ones are read in one query."""
    if decision is None:
        return None
    person = None
    if decision.party_id:
        names = names if names is not None and decision.party_id in names else dict(
            Party.objects.filter(pk=decision.party_id).values_list("id", "name"))
        person = {"id": decision.party_id, "name": names.get(decision.party_id, "")}
    return {"id": decision.pk, "outcome": decision.outcome, "outcome_label": decision.get_outcome_display(),
            "person": person, "reading": decision.reading, "anchor": decision.anchor_id,
            "reviewer": recorded_reviewer(decision.provenance), "reviewed_at": decision.created_at}
