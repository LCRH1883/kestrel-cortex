"""Record a reviewer's decision about one name or date a document scan found, cited by an anchor on its exact text.

Every decision is checked against the reading the scan used, under a lock on the version: the reviewer must still be
allowed to see it, the reading must still be current, and the text at the row's offsets must still be exactly what
was found. A decision never merges or edits a person. The only people records written here are the ones a reviewer
asks for: "A new person" (``case_people.create_mentioned_person``) and names ruled out for someone
(``name_rejections.reject``). Activity entries hold ids and counts only, never a name or the text.

Callers run each request in one transaction: an exception raised here rolls back the anchor, the decision, any person
created and any rejection made with it.
"""

from dataclasses import dataclass

from django.db import IntegrityError, transaction

from caseorg_core.cases import case_people, name_rejections
from caseorg_core.cases.models import NameRejection, Party
from caseorg_core.cases.name_forms import folded
from caseorg_core.citations.services import AnchorError, Segment, create_text_anchor, current_run
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.sync.identity import uuid_for, uuids_for

from ..mention_models import MentionDecision, MentionRow
from . import document_jobs as jobs
from . import mention_reviews as reviews
from .mention_scan import ENGINE

Outcome = MentionDecision.Outcome
NAME_ACTIONS = {"link": Outcome.LINKED, "none_of_them": Outcome.NONE_OF_THEM, "not_person": Outcome.NOT_PERSON,
                "create": Outcome.CREATED}
DATE_ACTIONS = {"date_reading": Outcome.DATE_READING, "keep_readings": Outcome.KEEP_READINGS,
                "not_date": Outcome.NOT_DATE}
ACTIONS = {**NAME_ACTIONS, **DATE_ACTIONS}
NEVER_MATCH = ("link", "none_of_them")  # the only actions that may rule names out
BULK_ACTIONS = ("link", "none_of_them")
DONE = ("decided", "open")  # bulk skips rows a reviewer has already dealt with
CREATED_NOTE = "Named in a document"


class Invalid(ValueError):
    """The request cannot be carried out as asked. The message is plain language and holds no names or text."""


class Conflict(Exception):
    """The source, the reading or an earlier review changed since the row was shown. Nothing was saved."""


class LogUnavailable(RuntimeError):
    """The activity entry could not be written, so the whole request must roll back."""


@dataclass(frozen=True)
class Choice:
    action: str
    party: int | None = None
    reading: str = ""
    never_match: tuple = ()


def rows(job):
    """The job's mention rows in their pinned readings, annotated with their reviews, ready for checking."""
    return reviews.job_rows(job).select_related("item__run", "block")


def lock(job, item):
    """Lock the item's version and confirm the item can still be reviewed, like ``api_documents.review_row``.

    The lock serializes decisions made at the same time from two jobs over the same version.
    """
    version = DocumentVersion.objects.select_for_update(of=("self",)).select_related(
        "blob", "evidence_item").get(pk=item.version_id)
    if (not jobs.allowed(job, version) or current_run(version) != item.run or item.rule != jobs.rule_for(item)
            or version.blob.sha256 != item.source_hash):
        raise Conflict()
    return version


def _lock_all(job, items):
    """Lock every version once, in id order so two bulk requests never wait on each other in a cycle."""
    by_version = {}
    for item in sorted(items, key=lambda i: i.version_id):
        if item.version_id not in by_version:
            by_version[item.version_id] = lock(job, item)
        elif current_run(by_version[item.version_id]) != item.run or item.rule != jobs.rule_for(item):
            raise Conflict()
    return by_version


def _check_text(row):
    """The row must still point at exactly the text that was found, in the reading the scan pinned."""
    block = row.block
    if block.run_id != row.item.run_id or block.text[row.start:row.end] != row.written or not row.written:
        raise Conflict()


def _check_kind(row, action):
    if row.kind == MentionRow.Kind.UNREAD:
        raise Invalid("This text could not be read, so there is nothing to decide here.")
    if row.kind == MentionRow.Kind.NAME and action not in NAME_ACTIONS:
        raise Invalid("This is a name. Choose what the name is.")
    if row.kind == MentionRow.Kind.DATE and action not in DATE_ACTIONS:
        raise Invalid("This is a date. Choose how to read the date.")


def _check_choice(row, view, choice):
    """Validate the choice against what the reviewer is shown now, then against earlier reviews."""
    if choice.action == "link" and choice.party not in view.offered:
        raise Invalid("Choose one of the people offered for this name.")
    if choice.action != "link" and choice.party is not None:
        raise Invalid("A person can only be chosen with \"This is the person\".")
    if choice.action == "date_reading" and choice.reading not in row.readings:
        raise Invalid("Choose one of the readings offered for this date.")
    if choice.action != "date_reading" and choice.reading:
        raise Invalid("A reading can only be chosen for a date.")
    if choice.never_match:
        if choice.action not in NEVER_MATCH:
            raise Invalid("Names can only be ruled out when you link a name or say it is none of these people.")
        allowed = set(view.offered) - ({choice.party} if choice.action == "link" else set())
        if not set(choice.never_match) <= allowed:
            raise Invalid("Only the other people offered for this name can be ruled out.")
    if choice.action == "keep_readings":
        if view.decision is not None or view.opened is not None:
            raise Conflict()
    elif view.status == "decided":
        raise Conflict()


def _anchor(version, row, user):
    block = row.block
    if block.page is not None:
        segment = Segment(page=block.page, start=row.start, end=row.end)
    else:
        segment = Segment(block=block.block_key, start=row.start, end=row.end)
    try:
        anchor = create_text_anchor(version=version, segments=[segment], user=user, run=row.item.run)
    except AnchorError as exc:
        raise Conflict() from exc
    if anchor.quote != row.written:
        raise Conflict()  # trimming or a changed block would make the citation say something else
    return anchor


def _party_uuids(ids):
    """Sync UUID strings for these people, in the given order, skipping any without one. Never local ids."""
    ids = [int(pid) for pid in ids]
    found = uuids_for(Party.objects.filter(pk__in=ids))
    return [str(found[pid]) for pid in ids if found.get(pid)]


def _reject(job, row, party_ids, user):
    """Rule out this name for each person. Returns the rejections newly created by this request."""
    active = name_rejections.active(job.proceeding).filter(term=folded(row.term))
    existing = set(active.values_list("pk", flat=True))
    made = []
    for party_id in party_ids:
        try:
            rejection = name_rejections.reject(proceeding=job.proceeding, party_id=party_id, value=row.term,
                                               origin=NameRejection.Origin.DOCUMENT, user=user)
        except name_rejections.RejectionError as exc:
            raise Invalid(str(exc)) from exc
        except name_rejections.ActivityLogUnavailable as exc:
            raise LogUnavailable() from exc
        if rejection.pk not in existing:
            existing.add(rejection.pk)
            made.append(rejection)
    return made


def _create_person(job, row, user):
    name = " ".join(row.written.split())
    try:
        person, _ = case_people.create_mentioned_person(proceeding=job.proceeding, name=name, user=user,
                                                         note=CREATED_NOTE)
    except case_people.CannotAdd as exc:
        raise Invalid(str(exc)) from exc
    except ValueError as exc:
        raise Invalid("This name is empty, so no person can be recorded for it.") from exc
    return person


def provenance(row, view, user, rejections):
    """What the decision rests on: the reading, the source, the rule and engine, the text, and who was shown."""
    item = row.item
    return {
        "reading": str(uuid_for(item.run)), "source_hash": item.source_hash, "source_key": row.source_key,
        "rule": item.rule, "engine": ENGINE, "written": row.written, "term": row.term,
        "start": row.start, "end": row.end,
        "candidates": _party_uuids(row.candidates if row.kind == MentionRow.Kind.NAME else ()),
        "offered": _party_uuids(view.offered),
        "readings": list(row.readings), "precision": row.precision, "segment": row.segment,
        "reviewer": user.get_username()[:150],
        "rejections": [str(u) for u in (uuid_for(r) for r in rejections) if u],
    }


def record(job, version, row, view, choice, user):
    """Write one decision with its own anchor and activity entry. Returns (decision, people ruled out)."""
    item = row.item
    outcome = ACTIONS[choice.action]
    rejections = _reject(job, row, choice.never_match, user) if choice.never_match else []
    anchor = _anchor(version, row, user)
    party = choice.party if outcome == Outcome.LINKED else None
    if outcome == Outcome.CREATED:
        party = _create_person(job, row, user).pk
    decision = MentionDecision(
        proceeding=job.proceeding, anchor=anchor, actor=user, fingerprint=row.fingerprint, locator=row.locator,
        kind=row.kind, outcome=outcome, party_id=party,
        reading=choice.reading if outcome == Outcome.DATE_READING else "",
        provenance=provenance(row, view, user, rejections))
    try:
        with transaction.atomic():
            decision.save()
    except IntegrityError as exc:
        raise Conflict() from exc  # another reviewer decided the same occurrence first
    event = jobs.log(job, outcome, "mentions", decision=decision.pk, version=item.version_id, reading=item.run_id,
                     generation=item.run.generation, rule=item.rule, rejections=len(rejections))
    if event is None:
        raise LogUnavailable()
    return decision, list(choice.never_match)


def _view(job, row):
    return reviews.seen(row, reviews.decisions_for([row]), reviews.people(job.proceeding))


def decide(job, mid, choice: Choice, user) -> dict:
    """Decide one row. Raises MentionRow.DoesNotExist, Invalid, Conflict or LogUnavailable."""
    row = rows(job).get(pk=mid)
    _check_kind(row, choice.action)
    version = lock(job, row.item)
    row = rows(job).get(pk=mid)  # earlier reviews are read again under the lock
    _check_text(row)
    view = _view(job, row)
    _check_choice(row, view, choice)
    _, rejected = record(job, version, row, view, choice, user)
    after = _view(job, rows(job).get(pk=mid))
    return {"id": row.pk, "status": after.status, "decision": reviews.decision_json(after.decision),
            "open": reviews.decision_json(after.opened), "rejected": rejected}


def bulk(job, ids, action, party, user) -> dict:
    """Decide many names that each offer only ``party``. Any other row in ``ids`` refuses the whole request."""
    if action not in BULK_ACTIONS:
        raise Invalid("Choose \"This is the person\" or \"None of these people\".")
    ids = sorted(set(ids))
    found = list(rows(job).filter(pk__in=ids))
    if len(found) != len(ids) or any(r.kind != MentionRow.Kind.NAME for r in found):
        raise Invalid("Some of these are not names found by this scan.")
    versions = _lock_all(job, {r.item_id: r.item for r in found}.values())
    found = list(rows(job).filter(pk__in=ids).order_by("pk"))  # earlier reviews are read again under the locks
    now = reviews.people(job.proceeding)
    decisions = reviews.decisions_for(found)
    views = [(row, reviews.seen(row, decisions, now)) for row in found]
    if len(found) != len(ids) or any(view.offered != (party,) for _, view in views):
        raise Invalid("Each of these names must offer only the person you chose. Decide the others one at a time.")
    choice = Choice(action=action, party=party if action == "link" else None)
    decided = 0
    for row, view in views:
        if view.status in DONE:
            continue
        _check_text(row)
        record(job, versions[row.item.version_id], row, view, choice, user)
        decided += 1
    following = reviews.next_pending(job, after=ids[-1])
    return {"decided": decided, "next": following[0].pk if following else None}


def withdraw(job, row_id, party, user) -> dict:
    """Allow the name of this row for this person again. The name is read from the row, never from the request."""
    row = rows(job).filter(kind=MentionRow.Kind.NAME, pk=row_id).first()
    if row is None:
        raise Invalid("Choose a name found by this scan.")
    version = DocumentVersion.objects.select_for_update(of=("self",)).select_related("evidence_item").get(
        pk=row.item.version_id)
    if not jobs.allowed(job, version):
        raise Conflict()
    try:
        count = name_rejections.withdraw_pair(proceeding=job.proceeding, party_id=party, value=row.term, user=user)
    except name_rejections.ActivityLogUnavailable as exc:
        raise LogUnavailable() from exc
    return {"person": party, "rejected": False, "withdrawn": count}
