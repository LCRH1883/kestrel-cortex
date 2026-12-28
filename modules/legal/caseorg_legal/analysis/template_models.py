"""Claim templates: element checklists a person can add to a case as a new claim.

Built-in templates are checklists to review, not legal advice. Each carries a source note and the date it was
last reviewed. Applying a template adds a claim whose elements arrive marked "proposed" (to review), with
``LegalElement.template_source`` naming the template. Any claim can be saved as a template of one's own.
"""

from django.db import models


class ClaimTemplate(models.Model):
    name = models.CharField(max_length=200, unique=True)
    jurisdiction = models.CharField(max_length=60, blank=True, default="")
    source_note = models.TextField(blank=True, default="", help_text="Where the checklist comes from")
    reviewed_on = models.DateField(null=True, blank=True)
    built_in = models.BooleanField(default=False)
    add_to_new_cases = models.BooleanField(default=False, help_text="Applied when a case is started")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-built_in", "name", "id"]

    def __str__(self) -> str:
        return self.name


class ClaimTemplateElement(models.Model):
    """One element of a template. ``order`` is the element's place in the whole tree, read top to bottom."""

    template = models.ForeignKey(ClaimTemplate, on_delete=models.CASCADE, related_name="elements")
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="children")
    order = models.PositiveIntegerField(default=0)
    text = models.CharField(max_length=300)

    class Meta:
        ordering = ["template", "order", "id"]
        constraints = [models.UniqueConstraint(fields=["template", "order"], name="uniq_template_element_order")]

    def __str__(self) -> str:
        return self.text
