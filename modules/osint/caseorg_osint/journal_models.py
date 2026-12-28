"""Optional evidence links on the investigation's research journal."""

from django.db import models


class ResearchCitation(models.Model):
    entry = models.ForeignKey("osint.ResearchEntry", related_name="citations", on_delete=models.CASCADE)
    anchor = models.ForeignKey("osint.SourceAnchor", on_delete=models.PROTECT)

    class Meta:
        ordering = ("anchor_id",)
        constraints = [
            models.UniqueConstraint(fields=["entry", "anchor"], name="osint_research_citation"),
        ]
