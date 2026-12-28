"""Transcripts of audio and video evidence (plan CF8), made by the speech model on this machine.

A ``MediaTranscript`` is what the local speech-to-text engine (``chats.services.speech_engine``, the same one used
for chat voice notes) heard in one ``DocumentVersion`` of kind audio or video: the text, timed segments with timed
words where the engine gave them, the language, and exactly what made it (engine, model name and sha256, the sha256 of
the sound it read). Like a chat transcript it is a proposal: ``candidate`` until a person checks or rejects it.
``machine_text`` and ``segments`` never change; the recording stays the evidence. A person can mark the transcript
checked (``checked_by``/``checked_at``) or correct a word: corrections are an overlay (``word_edits``) and ``text``
is the transcript with them applied, so the words the model heard stay stored as they were.

``MediaTranscriptJob`` is the log of one run on this machine, and holds what a long run has heard so far.

Imported by ``documents.models``.
"""

from django.conf import settings
from django.db import models


class MediaTranscript(models.Model):
    class Status(models.TextChoices):
        CANDIDATE = "candidate", "Not checked"
        CHECKED = "checked", "Checked"
        REJECTED = "rejected", "Rejected"

    version = models.ForeignKey("documents.DocumentVersion", on_delete=models.PROTECT, related_name="media_transcripts")
    audio_sha256 = models.CharField(max_length=64, help_text="sha256 of the recording's bytes as they were read")
    asked_language = models.CharField(max_length=35, blank=True, help_text="Set by the user; blank = detected")
    language = models.CharField(max_length=35, blank=True)
    language_probability = models.FloatField(null=True, blank=True)
    text = models.TextField(blank=True, help_text="The transcript shown")
    machine_text = models.TextField(blank=True, help_text="What the model wrote; never changed")
    segments = models.JSONField(
        default=list, blank=True,
        help_text="[[start s, end s, text, [[start s, end s, word], ...]]]; the word list may be empty",
    )
    duration_s = models.FloatField(null=True, blank=True)
    engine = models.CharField(max_length=40)
    model_name = models.CharField(max_length=40)
    model_sha256 = models.CharField(max_length=64)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.CANDIDATE)
    word_edits = models.JSONField(default=dict, blank=True,
                                  help_text='{"<segment>:<word>": "corrected text"}; what was heard stays in segments')
    checked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    checked_at = models.DateTimeField(null=True, blank=True)
    job_id = models.CharField(max_length=36, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["version", "-id"]
        constraints = [models.UniqueConstraint(fields=["version", "model_sha256", "asked_language"],
                                               name="uniq_media_transcript")]

    def __str__(self):
        return f"Transcript of version {self.version_id} ({self.model_name})"


class MediaTranscriptJob(models.Model):
    """One run that transcribes one audio or video version."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    job_id = models.CharField(max_length=36, unique=True)
    version = models.ForeignKey("documents.DocumentVersion", on_delete=models.CASCADE, related_name="+")
    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.CASCADE, related_name="+",
                                   help_text="The case it was started in; its review policy is asked again")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED)
    language = models.CharField(max_length=35, blank=True)
    engine = models.CharField(max_length=40)
    model_name = models.CharField(max_length=40)
    model_sha256 = models.CharField(max_length=64)
    error = models.TextField(blank=True)
    done_s = models.FloatField(default=0, db_default=0, help_text="How far the recording has been heard; a long one takes several tasks")
    total_s = models.FloatField(null=True, blank=True)
    partial = models.JSONField(
        null=True, blank=True, help_text="{language, probability, segments} heard so far; cleared when the transcript is saved")
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
