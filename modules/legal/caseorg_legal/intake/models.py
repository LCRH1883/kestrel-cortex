"""Our own pleading drafts: a register entry (status Draft) and the Word working document that guides it."""

from django.conf import settings
from django.db import models

from caseorg_core.cases.models import Proceeding, ProceedingParty
from caseorg_core.drafts.models import WorkingDocument
from caseorg_legal.register.models import DocumentFamily, DocumentFamilyVersion


class PleadingDraft(models.Model):
    class Form(models.TextChoices):
        NOTICE_OF_CIVIL_CLAIM = "nocc", "Notice of Civil Claim (Form 1)"
        RESPONSE = "response", "Response (Form 2 / Form 4)"
        COUNTERCLAIM = "counterclaim", "Counterclaim (Form 3)"
        THIRD_PARTY = "third_party", "Third Party Notice (Form 5)"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="pleading_drafts")
    form = models.CharField(max_length=12, choices=Form.choices, default=Form.NOTICE_OF_CIVIL_CLAIM)
    family = models.OneToOneField(DocumentFamily, on_delete=models.PROTECT, related_name="pleading_draft")
    document = models.ForeignKey(WorkingDocument, on_delete=models.PROTECT, related_name="pleading_drafts")
    # For a response: the pleading served on us that it answers.
    answers = models.ForeignKey(
        DocumentFamily, null=True, blank=True, on_delete=models.PROTECT, related_name="response_drafts"
    )
    # Set when the registry-stamped copy is recorded; the draft is then superseded.
    filed_version = models.ForeignKey(
        DocumentFamilyVersion, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "pleading draft"
        ordering = ["proceeding", "-created_at", "-id"]

    def __str__(self) -> str:
        return f"{self.proceeding.code} · {self.get_form_display()}"


class PleadingDraftParty(models.Model):
    """A party filing a pleading draft or a recipient of an additional claim in the action."""

    draft = models.ForeignKey(PleadingDraft, on_delete=models.CASCADE, related_name="party_links")
    party = models.ForeignKey(ProceedingParty, on_delete=models.PROTECT, related_name="pleading_drafts")
    recipient = models.BooleanField(default=False, db_default=False)

    class Meta:
        verbose_name = "pleading draft party"
        ordering = ["draft", "id"]
        constraints = [models.UniqueConstraint(fields=["draft", "party"], name="uniq_pleading_draft_party")]
