"""Local work queue and table previews. Only explicit review decisions are case records."""

import uuid

from django.conf import settings
from django.db import models


class DocumentJob(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.CASCADE)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    request_id = models.UUIDField()
    fingerprint = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["proceeding", "actor", "request_id"], name="di_job_request")]


class DocumentJobItem(models.Model):
    job = models.ForeignKey(DocumentJob, related_name="items", on_delete=models.CASCADE)
    version = models.ForeignKey("documents.DocumentVersion", on_delete=models.CASCADE)
    run = models.ForeignKey("extraction.ExtractionRun", on_delete=models.CASCADE, null=True)
    state = models.CharField(max_length=16, default="queued", db_index=True)
    cursor = models.PositiveIntegerField(default=0)
    attempts = models.PositiveIntegerField(default=0)
    lease = models.UUIDField(null=True)
    updated_at = models.DateTimeField(auto_now=True)
    reason = models.CharField(max_length=64, blank=True)
    mapping = models.JSONField(default=dict)
    options = models.JSONField(default=dict)
    source_hash = models.CharField(max_length=64, blank=True)
    rule = models.CharField(max_length=40, blank=True)
    preview = models.JSONField(default=list)
    # Every item of one job runs the same operation (start() enforces it); the default keeps earlier items as they were.
    # The database default lets code from before the column existed still create statement items during an upgrade.
    operation = models.CharField(max_length=16, default="statements", db_default="statements", db_index=True,
                                 choices=[("statements", "Statement rows"), ("mentions", "Names and dates")])

    class Meta:
        constraints = [models.UniqueConstraint(fields=["job", "version"], name="di_job_version")]


class DocumentRow(models.Model):
    item = models.ForeignKey(DocumentJobItem, related_name="rows", on_delete=models.CASCADE)
    block = models.ForeignKey("extraction.SourceBlock", on_delete=models.CASCADE)
    locator = models.CharField(max_length=100)
    cells = models.JSONField()
    headers = models.JSONField()
    source_key = models.CharField(max_length=64, blank=True)
    needs_sources = models.BooleanField(default=False)
    fingerprint = models.CharField(max_length=64)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["item", "fingerprint"], name="di_unique_row")]


class TransactionDecision(models.Model):
    """One terminal decision per proceeding and versioned source row, independent of job retries."""

    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.CASCADE)
    anchor = models.ForeignKey("citations.Anchor", on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    fingerprint = models.CharField(max_length=64)
    locator = models.CharField(max_length=100)
    accepted = models.BooleanField()
    date = models.DateField(null=True)
    amount = models.DecimalField(max_digits=20, decimal_places=4, null=True)
    currency = models.CharField(max_length=3, blank=True)
    direction = models.CharField(max_length=6, blank=True)
    description = models.CharField(max_length=500, blank=True)
    provenance = models.JSONField(default=dict)

    class Meta:
        indexes = [models.Index(fields=["proceeding", "locator"], name="di_previous_location")]
        constraints = [models.UniqueConstraint(fields=["proceeding", "fingerprint"], name="di_row_decision")]
