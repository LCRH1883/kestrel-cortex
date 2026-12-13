"""Translations of chat messages, kept as their own layer beside the original (plan §8).

A ``TranslationLayer`` is one translation of one chat into one language, by one method (typed by hand, a local AI,
a hosted AI). A ``ChatTranslation`` is the translated text of one message in that layer. It points at the message
by its number in the export at the time and the sha256 of its original bytes, as ``ChatMention`` does, so it is
found again after a re-read. Nothing here ever changes a message or the original file.

AI output is only a ``candidate`` until someone approves, edits or rejects it. Every decision and edit is also
written to ``TranslationReview``, which is never edited. ``TranslationJob`` is the log of one batch run on this
machine: how far it got, what the AI left out, whether it was stopped.

A ``TranscriptTranslation`` is the same thing for a checked transcript of a voice note (``ChatTranscript``): its text
in the layer's language. It has its own table and its own log (``TranscriptTranslationReview``) because a message's
translation is found by the message's number and bytes, and a transcript has neither.

Imported by ``chats.models``.
"""

from django.conf import settings
from django.db import models


class TranslationLayer(models.Model):
    class Method(models.TextChoices):
        MANUAL = "manual", "Typed by hand"
        LOCAL_AI = "local_ai", "Local AI"
        HOSTED_AI = "hosted_ai", "Hosted AI"

    class Status(models.TextChoices):
        ACTIVE = "active", "In use"
        ARCHIVED = "archived", "Put away"

    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.CASCADE, related_name="chat_translation_layers")
    source = models.ForeignKey("chats.ChatSource", on_delete=models.PROTECT, related_name="translation_layers")
    target_language = models.CharField(max_length=35, help_text="BCP-47 tag of the language translated into")
    method = models.CharField(max_length=10, choices=Method.choices, default=Method.MANUAL)
    ai_profile = models.ForeignKey("ai.AiProfile", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    # An imported layer: the stored file it came from (an evidence item's version) and what of it was not matched.
    imported_version = models.ForeignKey("documents.DocumentVersion", null=True, blank=True, on_delete=models.PROTECT,
                                         related_name="+", help_text="The stored translation file, for an import")
    origin = models.JSONField(default=dict, blank=True,
                              help_text="For an import: file name, evidence label and version, sha256, unmatched ids")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["source", "target_language", "id"]

    def __str__(self):
        return f"{self.target_language} ({self.get_method_display()})"


class ChatTranslation(models.Model):
    class Status(models.TextChoices):
        CANDIDATE = "candidate", "To review"
        APPROVED = "approved", "Approved"
        EDITED = "edited", "Edited"
        REJECTED = "rejected", "Rejected"

    layer = models.ForeignKey(TranslationLayer, on_delete=models.CASCADE, related_name="translations")
    seq = models.PositiveIntegerField(help_text="The message's number in the export when it was translated")
    raw_sha256 = models.CharField(max_length=64, help_text="sha256 of the message's original bytes")
    text = models.TextField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.CANDIDATE)
    input_sha256 = models.CharField(max_length=64, blank=True, help_text="sha256 of the exact request sent to the AI")
    provider = models.CharField(max_length=120, blank=True, help_text="AI profile that wrote it; blank when typed")
    model_id = models.CharField(max_length=200, blank=True)
    job_id = models.CharField(max_length=36, blank=True, help_text="TranslationJob.job_id that produced it")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["layer", "seq", "id"]
        constraints = [models.UniqueConstraint(fields=["layer", "raw_sha256", "seq"], name="uniq_chat_translation")]
        indexes = [models.Index(fields=["layer", "status"], name="chat_tr_status")]

    def __str__(self):
        return f"Translation of message {self.seq}"


class TranslationReview(models.Model):
    """One decision or edit on a translation: who, when, the text and status before and after. Never edited."""

    translation = models.ForeignKey(ChatTranslation, on_delete=models.PROTECT, related_name="reviews")
    old_status = models.CharField(max_length=10, blank=True, help_text="Blank when the translation was first typed")
    status = models.CharField(max_length=10, choices=ChatTranslation.Status.choices)
    old_text = models.TextField(blank=True)
    new_text = models.TextField(blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["translation", "id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("TranslationReview rows are append-only; record a new decision instead")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("TranslationReview rows are append-only; record a new decision instead")


class TranscriptTranslation(models.Model):
    """A checked transcript's text in a layer's language. Reviewed like a message's translation."""

    layer = models.ForeignKey(TranslationLayer, on_delete=models.CASCADE, related_name="transcript_translations")
    transcript = models.ForeignKey("chats.ChatTranscript", on_delete=models.PROTECT, related_name="translations")
    source_sha256 = models.CharField(max_length=64, help_text="sha256 of the transcript text that was translated")
    text = models.TextField()
    status = models.CharField(max_length=10, choices=ChatTranslation.Status.choices,
                              default=ChatTranslation.Status.CANDIDATE)
    input_sha256 = models.CharField(max_length=64, blank=True, help_text="sha256 of the exact request sent to the AI")
    provider = models.CharField(max_length=120, blank=True, help_text="AI profile that wrote it; blank when typed")
    model_id = models.CharField(max_length=200, blank=True)
    job_id = models.CharField(max_length=36, blank=True, help_text="TranslationJob.job_id that produced it")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["layer", "transcript", "id"]
        constraints = [models.UniqueConstraint(fields=["layer", "transcript"], name="uniq_transcript_translation")]

    def __str__(self):
        return f"Translation of transcript {self.transcript_id}"


class TranscriptTranslationReview(models.Model):
    """One decision or edit on a transcript's translation: who, when, text and status before and after. Never
    edited."""

    translation = models.ForeignKey(TranscriptTranslation, on_delete=models.PROTECT, related_name="reviews")
    old_status = models.CharField(max_length=10, blank=True, help_text="Blank when the translation was first typed")
    status = models.CharField(max_length=10, choices=ChatTranslation.Status.choices)
    old_text = models.TextField(blank=True)
    new_text = models.TextField(blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["translation", "id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("TranscriptTranslationReview rows are append-only; record a new decision instead")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("TranscriptTranslationReview rows are append-only; record a new decision instead")


class TranslationJob(models.Model):
    """One batch run that asks an AI for the translations a layer does not have yet."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Stopped"

    job_id = models.CharField(max_length=36, unique=True)
    layer = models.ForeignKey(TranslationLayer, on_delete=models.CASCADE, related_name="jobs")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED)
    total = models.PositiveIntegerField(default=0, help_text="Messages of the chat that can be translated")
    done = models.PositiveIntegerField(default=0, help_text="Of those, how many have a translation in the layer")
    cancel_requested = models.BooleanField(default=False)
    provider_name = models.CharField(max_length=120, blank=True)
    model_id = models.CharField(max_length=200, blank=True)
    destination = models.CharField(max_length=15)
    problems = models.JSONField(default=list, blank=True, help_text="Message numbers the AI left out, added or doubled")
    skipped = models.JSONField(default=dict, blank=True,
                               help_text="Messages not sent at all, and why: {count, messages, reason}")
    same_language = models.PositiveIntegerField(
        default=0, db_default=0, help_text="Messages left out because they are already in the layer's language")
    error = models.TextField(blank=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True, help_text="When the worker last finished a chunk")
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
