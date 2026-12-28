"""Links that follow a pleading paragraph into its amended version."""

from django.conf import settings
from django.db import models


class ParagraphFactLink(models.Model):
    """A fact that is also pleaded at a paragraph of a later version.

    ``FactualProposition.paragraph`` keeps the paragraph the fact was first taken from, so earlier dates still read
    as they did. Each amended paragraph the user says states the same fact gets a row here.
    """

    paragraph = models.ForeignKey("register.ParagraphAnchor", on_delete=models.CASCADE, related_name="fact_links")
    proposition = models.ForeignKey(
        "analysis.FactualProposition", on_delete=models.CASCADE, related_name="register_paragraph_links"
    )
    carried_by = models.ForeignKey(
        "register.ParagraphMapping", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        help_text="The confirmed comparison that added this row; it is removed when that comparison is undone",
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["paragraph", "id"]
        constraints = [
            models.UniqueConstraint(fields=["paragraph", "proposition"], name="uniq_register_para_fact")
        ]
