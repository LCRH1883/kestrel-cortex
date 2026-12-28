"""Transcripts of oral testimony: an evidence file read as pages of numbered lines.

A Transcript names the version and the text generation (``run``) its lines were read from; each TranscriptLine
keeps its page:line, its speaker marker and its start/end offsets in that run's page text, so any range of lines
is an ordinary text anchor on the original version (``services.range_anchor``). The original file is never
changed. Reading the same version again makes a new Transcript, never edits lines in place.
"""

from django.conf import settings
from django.db import models

from caseorg_core.documents.models import DocumentVersion, EvidenceItem
from caseorg_core.extraction.models import ExtractionRun, SourceBlock


class Transcript(models.Model):
    label = models.CharField(max_length=30, unique=True, help_text="Working label, e.g. TR-0003")
    evidence_item = models.ForeignKey(EvidenceItem, on_delete=models.PROTECT, related_name="transcripts")
    version = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT, related_name="transcripts")
    run = models.ForeignKey(ExtractionRun, on_delete=models.PROTECT, related_name="transcripts",
                            help_text="Text generation the line offsets refer to")
    title = models.CharField(max_length=300, blank=True)
    witness = models.ForeignKey("cases.Party", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="transcripts")
    taken_on = models.DateField(null=True, blank=True)
    layout_version = models.PositiveSmallIntegerField(default=1, help_text="Parser layout rules used")
    layout = models.JSONField(default=dict, blank=True,
                              help_text="What the layout check found: pages, lines a page, wrapped, unexplained")
    page_count = models.PositiveIntegerField(default=0)
    line_count = models.PositiveIntegerField(default=0)
    first_page = models.PositiveIntegerField(default=1)
    last_page = models.PositiveIntegerField(default=1)
    unexplained = models.JSONField(default=list, blank=True,
                                   help_text="[{page_index, source_line, text}] lines that were not testimony")
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["label"]

    def __str__(self) -> str:
        return f"{self.label} {self.title}"


class TranscriptLine(models.Model):
    """One printed line. ``start``/``end`` are offsets into ``block.text`` (half-open, code points)."""

    transcript = models.ForeignKey(Transcript, on_delete=models.CASCADE, related_name="lines")
    seq = models.PositiveIntegerField(help_text="Reading order, from 1")
    page = models.PositiveIntegerField()
    line = models.PositiveSmallIntegerField()
    speaker = models.CharField(max_length=60, blank=True, help_text="Q, A, a name, or blank")
    text = models.TextField()
    block = models.ForeignKey(SourceBlock, on_delete=models.PROTECT, related_name="+")
    start = models.PositiveIntegerField()
    end = models.PositiveIntegerField()

    class Meta:
        ordering = ["transcript", "seq"]
        constraints = [
            models.UniqueConstraint(fields=["transcript", "page", "line"], name="uniq_transcript_page_line"),
            models.UniqueConstraint(fields=["transcript", "seq"], name="uniq_transcript_seq"),
        ]

    def __str__(self) -> str:
        return f"{self.transcript_id} {self.page}:{self.line}"
