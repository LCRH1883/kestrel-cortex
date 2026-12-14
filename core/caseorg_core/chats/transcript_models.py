"""Transcripts of the voice notes (and, when asked, the sound of the videos) in a chat export (plan C7f).

A ``ChatTranscript`` is what a speech-to-text model on this machine heard in one ``ChatMediaFile``: the text, its
timed segments, the language, and exactly what made it (engine, model name, the model's sha256, the sha256 of the
sound it read). It is a proposal like an AI translation: a ``candidate`` until someone checks or rejects it. A
correction is kept in ``text`` beside ``machine_text``, which never changes. Every decision and correction is also
written to ``TranscriptReview``, which is never edited. The sound stays the evidence; nothing here changes a message
or the original file.

``TranscriptJob`` is the log of one run on this machine. ``SpeechModel`` records a speech model downloaded to this
machine on request, with the sha256 of each of its files. Sound is never sent anywhere: there is no hosted engine.

Imported by ``chats.models``.
"""

from django.conf import settings
from django.db import models


class SpeechModel(models.Model):
    """A speech-to-text model in this machine's models folder: how its download went and what its files are."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Waiting to download"
        DOWNLOADING = "downloading", "Downloading"
        INSTALLED = "installed", "Installed"
        FAILED = "failed", "Download failed"
        CANCELLED = "cancelled", "Download stopped"
        REMOVED = "removed", "Removed"

    name = models.CharField(max_length=40, unique=True, help_text="The model's name, such as large-v3-turbo")
    engine = models.CharField(max_length=40, default="faster-whisper")
    repo = models.CharField(max_length=200, blank=True, help_text="Where it was downloaded from; blank when copied in")
    revision = models.CharField(max_length=64, blank=True, help_text="The exact revision that was downloaded")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.QUEUED)
    files = models.JSONField(default=list, blank=True, help_text="[{name, size, sha256}] once installed")
    sha256 = models.CharField(max_length=64, blank=True, help_text="Of the list of file names and their sha256")
    size = models.BigIntegerField(default=0, help_text="Bytes of all its files")
    done_bytes = models.BigIntegerField(default=0, help_text="Bytes downloaded so far")
    cancel_requested = models.BooleanField(default=False)
    error = models.TextField(blank=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")
    heartbeat_at = models.DateTimeField(null=True, blank=True, help_text="When the download last made progress")
    installed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.get_status_display()})"


class ChatTranscript(models.Model):
    class Status(models.TextChoices):
        CANDIDATE = "candidate", "Not checked"
        CHECKED = "checked", "Checked"
        REJECTED = "rejected", "Rejected"

    media = models.ForeignKey("chats.ChatMediaFile", on_delete=models.PROTECT, related_name="transcripts",
                              help_text="The voice note or video in the chat export")
    audio_sha256 = models.CharField(max_length=64, help_text="sha256 of the file's bytes as they were read")
    asked_language = models.CharField(max_length=35, blank=True,
                                      help_text="The language the user set; blank = the model detected it")
    language = models.CharField(max_length=35, blank=True, help_text="The language of the speech (set or detected)")
    language_probability = models.FloatField(null=True, blank=True, help_text="The model's own figure, when detected")
    text = models.TextField(blank=True, help_text="The transcript shown: the machine's text, or your correction")
    machine_text = models.TextField(blank=True, help_text="What the model wrote; never changed")
    segments = models.JSONField(default=list, blank=True, help_text="[[start s, end s, text]] as the model wrote them")
    duration_s = models.FloatField(null=True, blank=True)
    engine = models.CharField(max_length=40)
    model_name = models.CharField(max_length=40)
    model_sha256 = models.CharField(max_length=64)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.CANDIDATE)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+", help_text="Who last checked or rejected it")
    decided_at = models.DateTimeField(null=True, blank=True)
    job_id = models.CharField(max_length=36, blank=True, help_text="TranscriptJob.job_id that produced it")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["media", "-id"]
        constraints = [models.UniqueConstraint(fields=["media", "model_sha256", "asked_language"],
                                               name="uniq_chat_transcript")]
        indexes = [models.Index(fields=["media", "status"], name="chat_transcript_status")]

    def __str__(self):
        return f"Transcript of {self.media_id} ({self.model_name})"


class TranscriptReview(models.Model):
    """One decision or correction on a transcript: who, when, the text and status before and after. Never edited."""

    transcript = models.ForeignKey(ChatTranscript, on_delete=models.PROTECT, related_name="reviews")
    old_status = models.CharField(max_length=10)
    status = models.CharField(max_length=10, choices=ChatTranscript.Status.choices)
    old_text = models.TextField(blank=True)
    new_text = models.TextField(blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["transcript", "id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("TranscriptReview rows are append-only; record a new decision instead")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("TranscriptReview rows are append-only; record a new decision instead")


class TranscriptJob(models.Model):
    """One run that transcribes the files of a chat that have no transcript yet, one file at a time."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Stopped"

    job_id = models.CharField(max_length=36, unique=True)
    source = models.ForeignKey("chats.ChatSource", on_delete=models.CASCADE, related_name="transcript_jobs")
    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.CASCADE, related_name="+",
                                   help_text="The case it was started in; its review policy is asked before each file")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED)
    media_ids = models.JSONField(default=list, blank=True, help_text="The files chosen; empty = every voice note")
    include_video = models.BooleanField(default=False, help_text="Also the sound of videos (only when asked)")
    again = models.BooleanField(default=False, help_text="Also files that already have a transcript by another model")
    language = models.CharField(max_length=35, blank=True, help_text="Set by the user; blank = detect")
    engine = models.CharField(max_length=40)
    model_name = models.CharField(max_length=40)
    model_sha256 = models.CharField(max_length=64)
    total = models.PositiveIntegerField(default=0, help_text="Files this run covers")
    done = models.PositiveIntegerField(default=0, help_text="Of those, how many have a transcript")
    cancel_requested = models.BooleanField(default=False)
    problems = models.JSONField(default=list, blank=True, help_text="[{media, name, reason}] files skipped, and why")
    error = models.TextField(blank=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True, help_text="When the worker last finished a file")
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
