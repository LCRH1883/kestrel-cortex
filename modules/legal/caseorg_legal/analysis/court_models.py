"""What relief rests on, and which records a court ruling concerns: links only.

The relief itself stays in ``relief.ReliefSought`` (its calculation too) and the ruling in ``applications.OrderTerm``,
which holds the court's words with the order or reasons, the page or paragraph and the scope. A link is somebody's
reading of the case. Its review state says that somebody checked the link; it never makes anything a court finding,
and no link or review here changes a proposition, element, claim or relief item.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q

from .models import FactualProposition, InferenceStep, LegalElement, Revisioned, ReviewStatus


def _exactly_one(*names: str) -> Q:
    out = Q()
    for chosen in names:
        out |= Q(**{f"{n}__isnull": n != chosen for n in names})
    return out


class ReliefBasis(Revisioned):
    """One thing a relief item depends on: a legal element, or a factual proposition.

    The claims it rests on are ``relief.ReliefClaim``, as everywhere else in the app.
    """

    relief = models.ForeignKey("relief.ReliefSought", on_delete=models.CASCADE, related_name="bases")
    element = models.ForeignKey(
        LegalElement, null=True, blank=True, on_delete=models.CASCADE, related_name="relief_bases"
    )
    proposition = models.ForeignKey(
        FactualProposition, null=True, blank=True, on_delete=models.CASCADE, related_name="relief_bases"
    )
    note = models.TextField(blank=True, help_text="Why the relief depends on it")
    review_status = models.CharField(max_length=10, choices=ReviewStatus.choices, default=ReviewStatus.PROPOSED)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["relief", "id"]
        verbose_name = "what relief depends on"
        verbose_name_plural = "what relief depends on"
        constraints = [
            models.CheckConstraint(condition=_exactly_one("element", "proposition"), name="relief_basis_one_target"),
            models.UniqueConstraint(fields=["relief", "element"], name="uniq_relief_basis_element"),
            models.UniqueConstraint(fields=["relief", "proposition"], name="uniq_relief_basis_proposition"),
        ]

    @property
    def kind(self) -> str:
        return "legal" if self.element_id else "factual"


class RulingLink(Revisioned):
    """Says that a court ruling or finding concerns one record of the analysis."""

    TARGETS = ("claim", "element", "proposition", "inference", "relief")

    term = models.ForeignKey("applications.OrderTerm", on_delete=models.CASCADE, related_name="ruling_links")
    claim = models.ForeignKey(
        "cases.ClaimIssue", null=True, blank=True, on_delete=models.CASCADE, related_name="ruling_links"
    )
    element = models.ForeignKey(
        LegalElement, null=True, blank=True, on_delete=models.CASCADE, related_name="ruling_links"
    )
    proposition = models.ForeignKey(
        FactualProposition, null=True, blank=True, on_delete=models.CASCADE, related_name="ruling_links"
    )
    inference = models.ForeignKey(
        InferenceStep, null=True, blank=True, on_delete=models.CASCADE, related_name="ruling_links"
    )
    relief = models.ForeignKey(
        "relief.ReliefSought", null=True, blank=True, on_delete=models.CASCADE, related_name="ruling_links"
    )
    note = models.TextField(blank=True, help_text="How the ruling bears on the record")
    review_status = models.CharField(max_length=10, choices=ReviewStatus.choices, default=ReviewStatus.PROPOSED)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["term", "id"]
        verbose_name = "link from a court ruling"
        verbose_name_plural = "links from court rulings"
        constraints = [
            models.CheckConstraint(
                condition=_exactly_one("claim", "element", "proposition", "inference", "relief"),
                name="ruling_link_one_target",
            ),
            *(models.UniqueConstraint(fields=["term", t], name=f"uniq_ruling_link_{t}")
              for t in ("claim", "element", "proposition", "inference", "relief")),
        ]

    @property
    def target_kind(self) -> str:
        return next(t for t in self.TARGETS if getattr(self, f"{t}_id"))
