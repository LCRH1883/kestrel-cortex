"""Keep one immutable mention review per occurrence, including reviews made on disconnected copies.

A review arrives with its anchor and its provenance. The receiving copy re-derives the occurrence from its own stored
text: the anchor must quote exactly what the scan found, at the place the locator names, in the reading the
provenance records, and the fingerprint and source key must follow from that text. The fingerprint names the matcher
engine, so the review must come from this copy's engine, and the candidate itself is found again: a date's readings
and precision, and a name's matched form. A review that cannot be checked is never stored; one whose source is not
available in its case on this copy waits.
"""

import re
from uuid import UUID

from django.db.models import Q

from caseorg_core.ai.services import mention_candidates
from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.sync import applier
from caseorg_core.sync.identity import uuid_for

from ..mention_models import MentionDecision
from .decision_anchors import mention_block
from .decision_input import recorded_reviewer
from .mention_scan import mention_keys

Outcome = MentionDecision.Outcome
KEYS = frozenset({"reading", "source_hash", "source_key", "rule", "engine", "written", "term", "start", "end",
                  "candidates", "offered", "readings", "precision", "segment", "reviewer", "rejections"})
TEXTS = ("reading", "source_hash", "source_key", "rule", "engine", "written", "term", "precision", "segment")
PEOPLE = ("candidates", "offered", "rejections")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}|\d{4}-\d{2}|--\d{2}-\d{2}")
OUTCOMES = {MentionDecision.Kind.NAME: MentionDecision.NAME_OUTCOMES,
            MentionDecision.Kind.DATE: MentionDecision.DATE_OUTCOMES}


def requires_snapshot(fields):
    # No child collection travels with the decision. Scan rows and jobs are local to each copy.
    return False


def prepare(decision, event, policy, uuids, change):
    # The general export policy checks whether an item belongs to *any* eligible case.
    # A decision is usable only in the specific case in which the review took place.
    anchor = decision.anchor
    return (scope.all_visible_versions(decision.proceeding).filter(pk=anchor.version_id).exists()
            and mention_block(anchor) is not None)


def _uuid_list(value) -> bool:
    """People and rejections are named by sync UUID only, never by a local id that means someone else elsewhere."""
    if not isinstance(value, list):
        return False
    try:
        return all(isinstance(item, str) and str(UUID(item)) == item for item in value)
    except ValueError:
        return False


def _check_provenance(provenance):
    if not isinstance(provenance, dict) or not KEYS <= provenance.keys():
        raise applier.Alarm(["provenance"])
    if (any(not isinstance(provenance[k], str) for k in TEXTS)
            or any(type(provenance[k]) is not int for k in ("start", "end"))
            or not all(_uuid_list(provenance[k]) for k in PEOPLE)
            or not isinstance(provenance["readings"], list)
            or any(not isinstance(r, str) or not DATE.fullmatch(r) for r in provenance["readings"])
            or recorded_reviewer(provenance) is None):
        raise applier.Alarm(["provenance"])


def _check_outcome(values, provenance, party):
    """The model's check constraints, before the insert, so a bad review raises an alarm rather than an error.

    ``party`` is the person's sync UUID as sent. A link must name one of the people the reviewer was shown.
    """
    kind, outcome, reading = values.get("kind"), values.get("outcome"), values.get("reading")
    if outcome not in OUTCOMES.get(kind, ()):
        raise applier.Alarm(["outcome"])
    if (values.get("party_id") is not None) != (outcome in MentionDecision.WITH_PERSON):
        raise applier.Alarm(["party"])
    if outcome == Outcome.LINKED and str(party) not in provenance["offered"]:
        raise applier.Alarm(["party"])
    if kind == MentionDecision.Kind.DATE and any(provenance[k] for k in PEOPLE):
        raise applier.Alarm(["provenance"])
    if outcome == Outcome.DATE_READING:
        if not isinstance(reading, str) or not DATE.fullmatch(reading) or reading not in provenance["readings"]:
            raise applier.Alarm(["reading"])
    elif reading != "":
        raise applier.Alarm(["reading"])


def _check_text(anchor, block, values, provenance):
    """The anchor quotes the text the scan found, and the fingerprint follows from it in this reading."""
    segment = anchor.segments[0]
    start, end, written = segment["start"], segment["end"], provenance["written"]
    if (provenance["start"] != start or provenance["end"] != end
            or not written or written != block.text[start:end] or written != anchor.quote):
        raise applier.Alarm(["provenance"])
    locator = f"page:{block.page}" if block.page is not None else f"key:{block.block_key}"
    if values.get("locator") != locator:
        raise applier.Alarm(["locator"])
    fingerprint, source_key = mention_keys(provenance["reading"], provenance["source_hash"], locator,
                                           values["kind"], start, end, written, block.text)
    if values.get("fingerprint") != fingerprint:
        raise applier.Alarm(["fingerprint"])
    if provenance["source_key"] != source_key:
        raise applier.Alarm(["provenance"])


def _check_engine(block, values, provenance):
    """Find the candidate again in this block, as the scan found it.

    The fingerprint already names this copy's engine (``mention_keys``), so a review made by another engine never
    passes the fingerprint check here, and a review naming another engine with this copy's fingerprint is forged:
    accepting it would let a forger skip the checks below by renaming the engine. A genuine review always finds its
    candidate again: its text was checked against the anchor and the fingerprint, the scan matched this exact block
    text, and the scan refuses text that is too long or not NFC before finding anything, as ``scan`` does here.
    """
    if provenance["engine"] != mention_candidates.ENGINE:
        raise applier.Alarm(["engine"])
    start, end, written = provenance["start"], provenance["end"], provenance["written"]
    name = values["kind"] == MentionDecision.Kind.NAME
    # The matcher keeps a name only when this folded form is the recorded term, so it needs no case dictionary.
    if provenance["term"] != (" ".join(written.casefold().split()) if name else ""):
        raise applier.Alarm(["term"])
    if name:
        return
    found = mention_candidates.scan(block.text, {})  # no names: dates only, behind the scan's own refusals
    if not any((m.start, m.end, m.written) == (start, end, written) and list(m.readings) == provenance["readings"]
               and m.precision == provenance["precision"] for m in found.mentions):
        raise applier.Alarm(["reading"])


def _duplicate(proceeding, anchor, values, provenance) -> bool:
    """A second UUID for the same occurrence is an independent review, even when it chose the same outcome."""
    open_row = values["outcome"] == Outcome.KEEP_READINGS
    if open_row:
        same = Q(fingerprint=values["fingerprint"], outcome=Outcome.KEEP_READINGS)
    else:
        # A final review made on another reading of the same bytes covers the same text at the same place.
        same = (Q(fingerprint=values["fingerprint"])
                | Q(anchor__version_id=anchor.version_id, locator=values["locator"],
                    provenance__source_key=provenance["source_key"]) & ~Q(anchor__run_id=anchor.run_id))
        same &= ~Q(outcome=Outcome.KEEP_READINGS)
    return MentionDecision.objects.filter(same, proceeding=proceeding).exists()


def receive(pk, uid, values, change, users, policy):
    """Validate inside the sync savepoint, then let the immutable applier insert or compare."""
    if change.get("natural_key"):
        # Do not silently reassign an earlier review's UUID to an independently made decision.
        raise applier.Alarm(["natural_key"])
    if pk is not None:
        return False
    if (change.get("fields") or {}).get("party") is not None and values.get("party_id") is None:
        raise applier.Skip("The person this review names is unavailable on this computer.")
    proceeding = Proceeding.objects.filter(pk=values.get("proceeding_id")).first()
    anchor = Anchor.objects.select_related("run", "version__blob").filter(pk=values.get("anchor_id")).first()
    if not proceeding or not anchor or not anchor.run_id:
        raise applier.Skip("The review's source is unavailable.")
    # Use the same lock as a local review.
    if (not DocumentVersion.objects.select_for_update().filter(pk=anchor.version_id).exists()
            or not scope.all_visible_versions(proceeding).filter(pk=anchor.version_id).exists()):
        raise applier.Skip("The review's source is unavailable in this case.")
    provenance = values.get("provenance")
    _check_provenance(provenance)
    reading = uuid_for(anchor.run)
    if not reading or provenance["reading"] != str(reading) or provenance["source_hash"] != anchor.version.blob.sha256:
        raise applier.Alarm(["provenance"])
    block = mention_block(anchor)
    if block is None:
        raise applier.Alarm(["anchor"])
    _check_outcome(values, provenance, (change.get("fields") or {}).get("party"))
    _check_text(anchor, block, values, provenance)
    _check_engine(block, values, provenance)
    if _duplicate(proceeding, anchor, values, provenance):
        raise applier.Alarm(["uuid"])
    return False
