from django.conf import settings
from django.db import models


class Investigation(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CLOSED = "closed", "Closed"

    matter = models.OneToOneField("workspaces.Matter", on_delete=models.PROTECT, related_name="investigation")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    title = models.CharField(max_length=200)
    question = models.TextField(blank=True)
    scope = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    created_at = models.DateTimeField(auto_now_add=True)
    trashed_at = models.DateTimeField(null=True, editable=False)

    class Meta:
        ordering = ("-created_at", "-pk")


class InvestigationRecord(models.Model):
    investigation = models.ForeignKey(Investigation, on_delete=models.CASCADE)
    title = models.CharField(max_length=240)
    url = models.URLField(max_length=2048, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True, null=True)

    class Meta:
        abstract = True
        ordering = ("-created_at", "-pk")


class ResearchEntry(InvestigationRecord):
    """A source, query or observation in the analyst's research log."""

    class Outcome(models.TextChoices):
        UNRECORDED = "unrecorded", "Not recorded"
        POSITIVE = "positive", "Positive"
        NEGATIVE = "negative", "Negative"
        INCONCLUSIVE = "inconclusive", "Inconclusive"

    query = models.TextField(max_length=2000, blank=True)
    outcome = models.CharField(max_length=16, choices=Outcome, default=Outcome.UNRECORDED)
    next_step = models.TextField(max_length=1000, blank=True)
    revision = models.PositiveIntegerField(default=1)


class EvidenceReference(InvestigationRecord):
    """Analyst-entered metadata for a potential source. Stored bytes need a vault acquisition."""


from .original_models import Acquisition, SourceAnchor, SourcePage, VisualReading  # noqa: E402, F401
from .report_models import Finding, FindingCitation, ReportRevision  # noqa: E402, F401
from .assessment_models import SourceAssessment  # noqa: E402, F401
from .dataset_models import PublicDataset, PublicRecordRow  # noqa: E402, F401
from .relationship_models import Relationship, RelationshipCitation  # noqa: E402, F401
from .entity_models import Entity, EntityMatch  # noqa: E402, F401
from .timeline_models import TimelineEvent, TimelineEventCitation  # noqa: E402, F401
from .place_models import PlaceCitation, PlaceObservation  # noqa: E402, F401
from .review_models import EvidenceFlag, FindingReview, SavedSearch, SearchHit  # noqa: E402, F401
from .work_models import WorkItem, WorkItemCitation  # noqa: E402, F401
from .hypothesis_models import Hypothesis, HypothesisFinding, HypothesisSource  # noqa: E402, F401
from .profile_models import AttributeCitation, EntityAttribute  # noqa: E402, F401
from .journal_models import ResearchCitation  # noqa: E402, F401
from .recognition_models import TextRecognition  # noqa: E402, F401
from .transcription_models import TranscriptLine, Transcription, TranscriptionJob  # noqa: E402, F401
from .trash_models import PendingErasure  # noqa: E402, F401
from .analyst_models import AuditEntry, Checklist, LineReview, PageWatch  # noqa: E402, F401
from .workspace_models import DraftVersion, PendingChunk, ProcessingJob  # noqa: E402, F401
