from django.db import models


class ChunkEmbedding(models.Model):
    """Disposable local index; never a source of evidence text or permission."""

    block = models.ForeignKey("extraction.SourceBlock", on_delete=models.CASCADE)
    index_revision = models.CharField(max_length=120)
    source_hash = models.CharField(max_length=64)
    start = models.PositiveIntegerField()
    end = models.PositiveIntegerField()
    vector = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["block", "index_revision", "start"], name="search_chunk_unique"),
            models.CheckConstraint(condition=models.Q(end__gt=models.F("start")), name="search_chunk_nonempty"),
        ]
