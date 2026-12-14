"""Files inside a chat export (photos, voice notes, videos, documents) and the messages that sent them.

The files stay part of the chat's evidence: the stored zip (or, for an export folder, the files stored beside the
chat). ``ChatMediaFile`` is an index entry, never a copy: it records where the file sits in the original, its size,
what it is (from its content) and its sha256. ``added_item`` is empty until the user adds the file as evidence of its
own. ``ChatMediaLink`` ties a file to a message, identified as everywhere else by its number in the export and the
sha256 of its original bytes, so the link is found again after a re-read.

Imported by ``chats.models``.
"""

from django.conf import settings
from django.db import models


class ChatMediaIndex(models.Model):
    """The state of one chat's media index on this machine: a run log, not case work."""

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting to be listed"
        RUNNING = "running", "Listing the files"
        DONE = "done", "Listed"
        REFUSED = "refused", "Refused"
        FAILED = "failed", "Failed"

    source = models.OneToOneField("chats.ChatSource", on_delete=models.CASCADE, related_name="media_index")
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.PENDING)
    detail = models.CharField(max_length=300, blank=True, help_text="Why it was refused or failed, in words")
    entries = models.PositiveIntegerField(default=0, help_text="Files in the export besides the chat text")
    skipped = models.JSONField(default=list, blank=True, help_text="[{path, reason}] files left out, and why")
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class ChatMediaFile(models.Model):
    class Kind(models.TextChoices):
        PHOTO = "photo", "Photo"
        AUDIO = "audio", "Audio"
        VIDEO = "video", "Video"
        OTHER = "other", "File"

    source = models.ForeignKey("chats.ChatSource", on_delete=models.PROTECT, related_name="media_files",
                               help_text="The chat (one stored version of the export) the file is part of")
    path = models.TextField(help_text="Member path inside the zip, or the file's name in an export folder")
    path_sha256 = models.CharField(max_length=64, help_text="sha256 of path (paths can be long)")
    name = models.CharField(max_length=255, help_text="The file's own name, without folders")
    size = models.BigIntegerField()
    kind = models.CharField(max_length=5, choices=Kind.choices, default=Kind.OTHER)
    media_type = models.CharField(max_length=120, help_text="From the file's content, not its name")
    sha256 = models.CharField(max_length=64, help_text="Of the file's bytes, computed while reading the export")
    added_item = models.ForeignKey("documents.EvidenceItem", null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+", help_text="Its own evidence item, once added")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["source", "name", "id"]
        constraints = [models.UniqueConstraint(fields=["source", "path_sha256"], name="uniq_chat_media_path")]
        indexes = [models.Index(fields=["source", "sha256"], name="chat_media_sha")]

    def __str__(self):
        return self.name


class ChatMediaLink(models.Model):
    class Match(models.TextChoices):
        EXACT_NAME = "exact_name", "The message names the file"
        NUMBERING = "numbering", "By the app's file numbering and the date"

    class Status(models.TextChoices):
        SUGGESTED = "suggested", "Suggested"
        CONFIRMED = "confirmed", "Confirmed"
        REJECTED = "rejected", "Not this message"

    source = models.ForeignKey("chats.ChatSource", on_delete=models.PROTECT, related_name="media_links")
    media = models.ForeignKey(ChatMediaFile, on_delete=models.CASCADE, related_name="links")
    seq = models.PositiveIntegerField(help_text="The message's number in the export when it was linked")
    raw_sha256 = models.CharField(max_length=64, help_text="sha256 of the message's original bytes")
    match = models.CharField(max_length=10, choices=Match.choices)
    status = models.CharField(max_length=9, choices=Status.choices, default=Status.CONFIRMED)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["source", "seq", "id"]
        constraints = [models.UniqueConstraint(fields=["media", "raw_sha256", "seq"], name="uniq_chat_media_link")]
        indexes = [models.Index(fields=["source", "raw_sha256"], name="chat_media_link_msg")]
