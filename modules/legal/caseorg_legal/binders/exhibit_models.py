"""The record of one exhibit copy of chat messages (plan C7c).

The copy itself is a PDF stored as an ordinary evidence item (write-once, like every file). This row says what it
was made from: the excerpt (or the run of messages of one chat), each source chat with its version, file sha256 and
reading, and the choices made (translations). It is never edited: making the exhibit again makes a new item and a
new row. Only the link to the excerpt is cleared if the excerpt is deleted later; ``facts`` keeps what it was.

Imported by ``binders.models``.
"""

from django.conf import settings
from django.db import models

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import DocumentVersion, EvidenceItem


class ChatExhibit(models.Model):
    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="chat_exhibits")
    excerpt = models.ForeignKey("chats.ChatExcerpt", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+", help_text="The excerpt it was made from; empty for one chat's run")
    evidence_item = models.ForeignKey(EvidenceItem, on_delete=models.PROTECT, related_name="chat_exhibit_records")
    version = models.OneToOneField(DocumentVersion, on_delete=models.PROTECT, related_name="chat_exhibit")
    title = models.CharField(max_length=300)
    pdf_sha256 = models.CharField(max_length=64)
    pages = models.PositiveIntegerField(default=0)
    sources = models.JSONField(default=list, help_text="Per chat: label, version, sha256, reading, messages, layer")
    facts = models.JSONField(default=dict, help_text="Excerpt title and bounds, options, media printed, counts")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return self.title

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("A chat exhibit record is never edited; make the exhibit again instead")
        super().save(*args, **kwargs)


class ChatExhibitSource(models.Model):
    """One chat an exhibit copy was made from, so the copies of a chat can be found from the chat."""

    exhibit = models.ForeignKey(ChatExhibit, on_delete=models.CASCADE, related_name="source_rows")
    source_version = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT, related_name="chat_exhibit_uses")
    generation = models.PositiveIntegerField()
    from_seq = models.PositiveIntegerField()
    to_seq = models.PositiveIntegerField()

    class Meta:
        ordering = ["exhibit", "id"]
