"""People of the case named in chat message text (plan §10.3 stage 2).

A ``ChatMention`` is one place in one message where a recorded name or alias of a party of the case appears. It
points at the message by its chat, its number in the export and the sha256 of its original bytes, so the same
mention is found again after a re-read, and at the characters of the name in the message text. Finding a name only
proposes it (``candidate``); you confirm or reject it. A rejected mention stays, so the next scan does not propose
it again. Every decision is also written to ``ChatMentionDecision``, which is never edited.

Imported by ``chats.models``.
"""

from django.conf import settings
from django.db import models


class ChatMention(models.Model):
    class Method(models.TextChoices):
        KNOWN_NAME = "known_name", "Recorded name or alias"
        AI = "ai", "AI suggestion"
        MANUAL = "manual", "Marked by hand"

    class Status(models.TextChoices):
        CANDIDATE = "candidate", "To review"
        CONFIRMED = "confirmed", "Confirmed"
        REJECTED = "rejected", "Not them"

    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.CASCADE, related_name="chat_mentions")
    source = models.ForeignKey("chats.ChatSource", on_delete=models.PROTECT, related_name="mentions")
    seq = models.PositiveIntegerField(help_text="The message's number in the export when it was found")
    raw_sha256 = models.CharField(max_length=64, help_text="sha256 of the message's original bytes")
    start = models.PositiveIntegerField(help_text="First character of the name in the message text")
    end = models.PositiveIntegerField(help_text="Character after the name (half-open)")
    raw_name = models.CharField(max_length=200, help_text="The name as written in the message")
    term = models.CharField(max_length=200, help_text="The recorded name it matched, compared form")
    party = models.ForeignKey("cases.Party", null=True, blank=True, on_delete=models.PROTECT,
                              related_name="chat_mentions", help_text="Empty while more than one person fits")
    possible = models.JSONField(default=list, blank=True, help_text="Party ids the name fits")
    method = models.CharField(max_length=10, choices=Method.choices, default=Method.KNOWN_NAME)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.CANDIDATE)
    note = models.CharField(max_length=300, blank=True, help_text="What an AI said about who this is")
    ai_run_id = models.CharField(max_length=36, blank=True, help_text="ChatAssistRun.run_id that proposed it")
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["source", "seq", "start"]
        constraints = [models.UniqueConstraint(fields=["proceeding", "source", "raw_sha256", "start", "term"],
                                               name="uniq_chat_mention")]
        indexes = [models.Index(fields=["proceeding", "status"])]

    def __str__(self):
        return f"{self.raw_name} in message {self.seq}"


class ChatMentionDecision(models.Model):
    """One decision on a mention: who, when, what status and which person. Never edited."""

    mention = models.ForeignKey(ChatMention, on_delete=models.CASCADE, related_name="decisions")
    status = models.CharField(max_length=10, choices=ChatMention.Status.choices)
    party = models.ForeignKey("cases.Party", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["mention", "id"]
