"""A person's recorded name that must never be matched to them in one case (document intelligence M3).

A reviewer decides that a name such as "Kim" found in a document is not this person, and the name stays out of
that person's candidates in every later scan of the case. Rows are never edited: allowing the name again adds a
``NameRejectionWithdrawal``, and rejecting again adds another rejection. A pair is rejected while any of its
rejections has no withdrawal, so a rejection made on one copy is never undone by sync from another.

``term`` is the name as the scan matched it (``cases.name_forms.folded``), which is the key the dictionary offered.
It is used as stored and never compared again, and it is never written to the activity log. ``__str__`` gives
ids only, because the activity log can name a target by its string.

Imported by ``cases.models``.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q


class NameRejection(models.Model):
    class Origin(models.TextChoices):
        DOCUMENT = "document", "Document review"
        CHAT = "chat", "Chat review"
        MANUAL = "manual", "Entered by hand"

    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.CASCADE, related_name="name_rejections")
    party = models.ForeignKey("cases.Party", on_delete=models.PROTECT, related_name="+")
    term = models.CharField(max_length=300, help_text="The name as matched (cases.name_forms.folded), a dictionary key")
    origin = models.CharField(max_length=10, choices=Origin.choices, default=Origin.DOCUMENT)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    reviewer = models.CharField(max_length=150, blank=True, help_text="Username when decided, kept if the user goes")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [models.Index(fields=["proceeding", "party", "term"], name="cases_name_rejection_pair")]
        constraints = [models.CheckConstraint(condition=~Q(term=""), name="cases_name_rejection_term")]

    def __str__(self):
        return f"Name rejection {self.pk} (person {self.party_id})"


class NameRejectionWithdrawal(models.Model):
    """Allows a rejected name to match the person again. One rejection may be withdrawn on several copies."""

    rejection = models.ForeignKey(NameRejection, on_delete=models.CASCADE, related_name="withdrawals")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    reviewer = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"Withdrawal {self.pk} of name rejection {self.rejection_id}"
