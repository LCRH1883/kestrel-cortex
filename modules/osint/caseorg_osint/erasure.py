"""Permanent deletion of originals and investigations that are already in the Trash.

This is the only code that removes preserved evidence. The database refuses it for anything outside the
Trash and for every original that a saved report cites, whatever the caller does.
"""

from contextlib import contextmanager
from pathlib import Path
import shutil

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q

from .assessment_models import SourceAssessment
from .dataset_models import PublicDataset, PublicRecordRow
from .documents.scope import original_path
from .entity_models import Entity, EntityMatch
from .hypothesis_models import Hypothesis, HypothesisFinding, HypothesisSource
from .journal_models import ResearchCitation
from .models import EvidenceReference, Investigation, ResearchEntry
from .original_models import Acquisition, ReadingFingerprint, SourceAnchor, SourcePage, VisualReading
from .place_models import PlaceCitation, PlaceObservation
from .profile_models import AttributeCitation, EntityAttribute
from .recognition_models import TextRecognition
from .transcription_models import TranscriptLine, Transcription
from .relationship_models import Relationship, RelationshipCitation
from .report_models import Finding, FindingCitation, ReportRevision
from .review_models import EvidenceFlag, SavedSearch, SearchHit
from .timeline_models import TimelineEvent, TimelineEventCitation
from .trash_models import PendingErasure
from .work_models import WorkItem, WorkItemCitation

# These records mean nothing without evidence, so they go with their last citation.
NEEDS_EVIDENCE = {
    "relationships": (Relationship, RelationshipCitation, "relationship"),
    "attributes": (EntityAttribute, AttributeCitation, "attribute"),
    "timeline": (TimelineEvent, TimelineEventCitation, "event"),
    "places": (PlaceObservation, PlaceCitation, "place"),
}
# The analyst's own writing stays and only loses the citation.
KEEPS_WRITING = {
    "findings": (Finding, FindingCitation, "finding"),
    "research": (ResearchEntry, ResearchCitation, "entry"),
    "work": (WorkItem, WorkItemCitation, "item"),
}


def citing_reports(source):
    return ReportRevision.objects.filter(
        investigation_id=source.investigation_id, manifest__sources__contains=[{"original_id": source.pk}],
    )


@contextmanager
def _erasing():
    """The database guards check for this setting as well as for the Trash itself."""
    def switch(value):
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('osint.erasing', %s, true)", [value])

    switch("on")
    yield
    # A failure rolls the setting back with its transaction.
    switch("off")


class OriginalErasure:
    """Everything that depends on one original, resolved once for both the preview and the deletion."""

    def __init__(self, source):
        self.source = source
        self.anchors = set(SourceAnchor.objects.filter(acquisition=source).values_list("pk", flat=True))
        inv = source.investigation_id
        entities = Entity.objects.filter(investigation_id=inv)
        self.entities = set(entities.filter(anchor__in=self.anchors).values_list("pk", flat=True)) | set(
            entities.filter(identifier_anchor__in=self.anchors).values_list("pk", flat=True))
        self.removed, self.uncited = {}, {}
        for name, (_, citation, parent) in {**NEEDS_EVIDENCE, **KEEPS_WRITING}.items():
            field = parent + "_id"
            cited = set(citation.objects.filter(anchor__in=self.anchors).values_list(field, flat=True))
            others = set(citation.objects.filter(**{field + "__in": cited}).exclude(anchor__in=self.anchors)
                         .values_list(field, flat=True))
            self.removed[name] = cited - others if name in NEEDS_EVIDENCE else set()
            self.uncited[name] = cited - self.removed[name]
            if name == "findings":
                self.unsupported_findings = cited - others
        self.removed["relationships"] |= self._linked(Relationship, "source") | self._linked(Relationship, "target")
        self.removed["attributes"] |= self._linked(EntityAttribute, "entity")
        for name in ("relationships", "attributes"):
            self.uncited[name] -= self.removed[name]

    def _linked(self, model, field):
        return set(model.objects.filter(**{field + "__in": self.entities}).values_list("pk", flat=True))

    def summary(self):
        def counts(groups):
            result = {}
            for name, ids in groups.items():
                model = {**NEEDS_EVIDENCE, **KEEPS_WRITING}[name][0]
                rows = model.objects.filter(pk__in=ids)
                if name in NEEDS_EVIDENCE:
                    rows = rows.filter(retracted_at__isnull=True)
                if total := rows.count():
                    result[name] = total
            return result

        removed = counts(self.removed)
        if readings := Transcription.objects.filter(acquisition=self.source).count():
            removed["transcripts"] = readings
        if self.entities:
            removed = {"entities": len(self.entities), **removed}
        weighed = Hypothesis.objects.filter(
            Q(links__sources__anchor__in=self.anchors) | Q(links__finding__in=self.unsupported_findings),
            investigation_id=self.source.investigation_id, retracted_at__isnull=True,
        ).distinct().count()
        return {"removed": removed, "uncited": {**counts(self.uncited), **({"hypotheses": weighed} if weighed else {})}}

    def delete(self):
        """Caller holds the investigation lock, inside `_erasing`."""
        source, gone = self.source, self.removed
        for model in (SearchHit, EvidenceFlag, TextRecognition, SourceAssessment, ReadingFingerprint):
            model.objects.filter(acquisition=source).delete()
        HypothesisSource.objects.filter(anchor__in=self.anchors).delete()
        # A hypothesis can only weigh a finding that still has evidence.
        HypothesisFinding.objects.filter(finding__in=self.unsupported_findings).delete()
        for _, citation, _ in (*NEEDS_EVIDENCE.values(), *KEEPS_WRITING.values()):
            citation.objects.filter(anchor__in=self.anchors).delete()
        PlaceObservation.objects.filter(entity__in=self.entities).update(entity=None)
        PlaceObservation.objects.filter(event__in=gone["timeline"]).update(event=None)
        TimelineEvent.objects.filter(relationship__in=gone["relationships"]).update(relationship=None)
        for name in ("places", "timeline", "relationships", "attributes"):
            NEEDS_EVIDENCE[name][0].objects.filter(pk__in=gone[name]).delete()
        EntityMatch.objects.filter(left__in=self.entities).delete()
        EntityMatch.objects.filter(right__in=self.entities).delete()
        Entity.objects.filter(pk__in=self.entities).delete()
        _delete_reading([source.pk])
        Acquisition.objects.filter(previous=source).update(previous=source.previous_id)
        Acquisition.objects.filter(attached_to=source).update(attached_to=None)
        Acquisition.objects.filter(pk=source.pk).delete()


def _delete_reading(sources):
    TranscriptLine.objects.filter(transcription__acquisition__in=sources).delete()
    Transcription.objects.filter(acquisition__in=sources).delete()
    PublicRecordRow.objects.filter(dataset__in=sources).delete()
    PublicDataset.objects.filter(acquisition__in=sources).delete()
    for model in (VisualReading, SourceAnchor, SourcePage):
        model.objects.filter(acquisition__in=sources).delete()


def shares_bytes(source):
    return Acquisition.objects.filter(investigation_id=source.investigation_id, sha256=source.sha256
                                      ).exclude(pk=source.pk).exists()


def erase_original(source):
    with _erasing():
        if not shares_bytes(source):
            PendingErasure.objects.get_or_create(matter=source.investigation.matter_id, sha256=source.sha256)
        OriginalErasure(source).delete()


def erase_investigation(inv):
    with _erasing():
        rows = Acquisition.objects.filter(investigation=inv)
        sources = list(rows.values_list("pk", flat=True))
        PendingErasure.objects.bulk_create(
            [PendingErasure(matter=inv.matter_id, sha256=digest)
             for digest in rows.order_by().values_list("sha256", flat=True).distinct()], ignore_conflicts=True)
        SavedSearch.objects.filter(investigation=inv).delete()
        for model in (EvidenceFlag, TextRecognition, SourceAssessment, ReadingFingerprint):
            model.objects.filter(acquisition__in=sources).delete()
        # Children first: each of these is protected by the ones before it.
        for model in (Hypothesis, WorkItem, ResearchEntry, PlaceObservation, TimelineEvent, Relationship,
                      EntityAttribute, EntityMatch, Entity, Finding):
            model.objects.filter(investigation=inv).delete()
        _delete_reading(sources)
        rows.exclude(previous=None).update(previous=None)
        rows.exclude(attached_to=None).update(attached_to=None)
        rows.delete()
        EvidenceReference.objects.filter(investigation=inv).delete()
        matter = inv.matter
        inv.delete()
        matter.delete()


def remove_files():
    """Remove the bytes of committed deletions. Return how many files could not be removed this time."""
    left = 0
    for pending in PendingErasure.objects.order_by("pk"):
        try:
            with transaction.atomic():
                # An upload of the same bytes publishes and records them under this lock.
                inv = Investigation.objects.select_for_update().filter(matter_id=pending.matter).first()
                if inv is None or not Acquisition.objects.filter(investigation=inv, sha256=pending.sha256).exists():
                    stored = original_path(pending.matter, pending.sha256)
                    # A restore can have set a damaged copy aside next to it.
                    for path in (*stored.parent.glob(stored.name + ".damaged-*"), stored):
                        path.unlink(missing_ok=True)
                pending.delete()
            if inv is None and not PendingErasure.objects.filter(matter=pending.matter).exists():
                shutil.rmtree(Path(settings.OSINT_VAULT_DIR) / str(pending.matter), ignore_errors=True)
        except OSError:
            left += 1
    return left
