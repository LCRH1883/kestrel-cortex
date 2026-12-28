"""Frozen exports of an analysis view and their rendered files."""

from django.conf import settings
from django.db import models

from caseorg_core.cases.models import Proceeding


class GraphSnapshot(models.Model):
    """A frozen, audience-cleared export of one analysis view.

    ``data`` is the permitted projection as it stood when frozen (rows, nodes, edges, source register with
    paper locations in the chosen binder edition, input revisions); the files rendered from it are stored in
    ``GraphSnapshotFile`` with their hashes. Once ready, nothing here changes: a later edit or reprint never
    remaps a frozen page. Shareable snapshots contain only material cleared for that audience.
    """

    class Kind(models.TextChoices):
        CHRONOLOGY = "chronology", "Chronology table"
        MATRIX = "matrix", "Claim-element matrix"
        RELATIONSHIP = "relationship", "Incident relationship diagrams"
        PROOF = "proof", "Proof chart"
        KEY_EVENTS = "key_events", "Key-event checklist (private)"
        WORKSHEET = "worksheet", "Argument worksheet (private)"
        # Reports (Print & share → Reports): Word, Excel and PDF files of chosen chronology events.
        EVENTS_BY_ISSUE = "events_by_issue", "Events by issue"
        DETAILED_CHRONOLOGY = "detailed_chronology", "Detailed chronology"
        CHRONOLOGY_TABLE = "chronology_table", "Chronology table"
        EVENTS_SPREADSHEET = "events_spreadsheet", "Events spreadsheet"
        PEOPLE_WITH_EVENTS = "people_with_events", "People with events"
        DOCUMENT_LIST = "document_list", "Document list"
        EXHIBIT_LIST = "exhibit_list", "Exhibit list"
        PLACES_AND_THINGS = "places_and_things", "Places and things"
        TRANSCRIPT_EXCERPTS = "transcript_excerpts", "Excerpts for court"

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        BUILDING = "building", "Building"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="graph_snapshots")
    local_id = models.CharField(max_length=20, help_text="Stable ID within the proceeding, e.g. EX1")
    title = models.CharField(max_length=300)
    kind = models.CharField(max_length=24, choices=Kind.choices)
    audience = models.CharField(max_length=10, choices=[("private", "Private work product"), ("shareable", "Shareable with the court and parties")])
    request = models.JSONField(default=dict, help_text="What the user selected: scope, view, filters, date range, formats")
    binder_edition = models.ForeignKey(
        "binders.BinderEdition", null=True, blank=True, on_delete=models.PROTECT, related_name="graph_snapshots",
        help_text="Frozen edition whose paper locations the export resolves",
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED)
    error = models.TextField(blank=True)
    data = models.JSONField(null=True, blank=True, help_text="Frozen permitted projection (see the frozen-export contract)")
    data_sha256 = models.CharField(max_length=64, blank=True)
    manifest = models.JSONField(null=True, blank=True, help_text="Files with sha256 and size")
    manifest_sha256 = models.CharField(max_length=64, blank=True)
    omitted_count = models.PositiveIntegerField(
        default=0, help_text="Records left out for the audience; shown in the app only, never in the files"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    frozen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["proceeding", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "local_id"], name="uniq_graph_snapshot_local_id"),
        ]


class GraphSnapshotFile(models.Model):
    """One rendered file of a frozen snapshot (PDF, SVG, HTML, JSON or the ZIP pack). Never rewritten."""

    snapshot = models.ForeignKey(GraphSnapshot, on_delete=models.CASCADE, related_name="files")
    name = models.CharField(max_length=200, help_text="File name inside the pack, e.g. chronology.pdf")
    media_type = models.CharField(max_length=80)
    content = models.BinaryField()
    sha256 = models.CharField(max_length=64)
    size = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["snapshot", "name"]
        constraints = [models.UniqueConstraint(fields=["snapshot", "name"], name="uniq_graph_snapshot_file")]
