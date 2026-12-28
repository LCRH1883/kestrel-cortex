"""Case correspondence request tracking and its recorded activity."""

from django.conf import settings
from django.db import models

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import EvidenceItem

from .correspondence_models import CorrespondenceEntry, CorrespondenceEntryVersion


class CorrespondenceRequest(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Outstanding"
        PARTIAL = "partial", "Partial response"
        CLOSED = "closed", "Closed"

    class AskedBy(models.TextChoices):
        YOU = "you", "You"
        THEM = "them", "Them"

    origin = models.ForeignKey(CorrespondenceEntry, on_delete=models.PROTECT)
    subject = models.CharField(max_length=300)
    # Blank on rows older than this field: nobody recorded who asked, and the screens do not guess on a received letter.
    asked_by = models.CharField(max_length=8, choices=AskedBy.choices, blank=True, default="", db_default="")
    responsible_party = models.CharField(max_length=240)
    asked_on = models.DateField()
    deadline = models.DateField(null=True, blank=True)
    deadline_source = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)


class CorrespondenceRequestActivity(models.Model):
    class Kind(models.TextChoices):
        DRAFT = "draft", "Draft"
        DISPATCH = "dispatch", "Dispatched copy"
        ACKNOWLEDGMENT = "acknowledgment", "Acknowledgment"
        RESPONSE = "response", "Response"
        PARTIAL = "partial", "Partial response recorded"
        CLOSE = "close", "Closed"
        REOPEN = "reopen", "Reopened"
        NOT_REQUEST = "not_request", "Not a request"

    origin = models.ForeignKey(CorrespondenceEntry, on_delete=models.PROTECT)
    request = models.ForeignKey(CorrespondenceRequest, null=True, blank=True, on_delete=models.PROTECT)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    source_entry = models.ForeignKey(
        CorrespondenceEntry, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
    )
    source_version = models.ForeignKey(
        CorrespondenceEntryVersion, null=True, blank=True, on_delete=models.PROTECT,
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)


class NotARequest(models.Model):
    """A person's answer to "May ask for something" on one message of a case: it asks for nothing (``request_hints``).

    Undo sets ``dismissed`` back instead of deleting the row: dismissed again on another copy, a delete that arrives
    late would take the newer answer with it.
    """

    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="+")
    evidence_item = models.ForeignKey(EvidenceItem, on_delete=models.CASCADE, related_name="+")
    dismissed = models.BooleanField(default=True, db_default=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["proceeding", "evidence_item"], name="uniq_not_a_request")]
