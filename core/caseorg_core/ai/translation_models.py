"""A translation of a document, or of one of its pages, that an AI agent suggested.

The text lives here, tied to the document version, and never in the suggestion itself: whatever withholds, holds back
from sync or erases the document then does the same to its translation. The original is never changed.

Rows are never edited. When a person changes the wording as they accept, their wording is a second row. The one in use
is the row the accepted ``Proposal`` names; every other row was only suggested.

Imported by ``ai.models``.
"""

from django.conf import settings
from django.db import models


class DocumentTranslation(models.Model):
    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.PROTECT, related_name="document_translations")
    version = models.ForeignKey("documents.DocumentVersion", on_delete=models.PROTECT, related_name="ai_translations")
    proposal = models.ForeignKey("ai.Proposal", on_delete=models.PROTECT, related_name="translations")
    page = models.PositiveIntegerField(null=True, blank=True, help_text="Blank when it is of the whole document")
    language = models.CharField(max_length=35, help_text="BCP-47 tag of the language translated into")
    text = models.TextField()
    edited = models.BooleanField(default=False, help_text="A person changed the AI's wording when accepting it")
    made_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    made_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-made_at", "-id"]
        indexes = [models.Index(fields=["proceeding", "version"], name="ai_doctranslation_ver_idx")]

    def __str__(self) -> str:
        return f"DocumentTranslation {self.id} ({self.version_id}, {self.language})"
