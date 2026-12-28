"""Descriptive details of an evidence item (CF3): date precision, type, author, recipients and so on.

One row per item at most, created the first time someone saves a detail. Editing details never touches the stored
file, its versions or its hash: these are the user's description of the document, kept beside it.

For emails and chats the sender, recipients, date and custodian are read from the correspondence and chat records
(``documents.details``), never copied here.
"""

from django.conf import settings
from django.db import models


class EvidenceDetails(models.Model):
    class Precision(models.TextChoices):
        DAY = "day", "Day"
        MONTH = "month", "Month"
        YEAR = "year", "Year"

    evidence_item = models.OneToOneField(
        "documents.EvidenceItem", on_delete=models.CASCADE, related_name="details"
    )
    # The date itself is EvidenceItem.document_date (one stored date); this says how precise it is, for display.
    date_precision = models.CharField(max_length=5, choices=Precision.choices, default=Precision.DAY)
    document_type = models.CharField(max_length=80, blank=True, default="")
    author = models.CharField(max_length=300, blank=True, default="")
    recipients = models.JSONField(default=list, blank=True, help_text="Names, in order")
    custodian = models.CharField(max_length=200, blank=True, default="")
    document_number = models.CharField(max_length=80, blank=True, default="")
    source_folder = models.CharField(
        max_length=1000, blank=True, default="", help_text="Folder inside the uploaded archive, e.g. Bundle/2025"
    )
    memo = models.TextField(blank=True, default="")
    # Suggestions the user dismissed (by their fingerprint), so the same one is not offered again.
    dismissed_suggestions = models.JSONField(default=list, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        verbose_name_plural = "evidence details"

    def __str__(self) -> str:
        return f"Details of {self.evidence_item_id}"
