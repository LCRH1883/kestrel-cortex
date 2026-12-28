"""Named comparisons of statements, and a person's answers on whether two agree."""

import uuid

from django.conf import settings
from django.db import models

from caseorg_core.cases.models import Proceeding


class StatementComparison(models.Model):
    """A named comparison of original passages cited by chronology accounts."""

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT)
    title = models.CharField(max_length=200)
    explanation = models.TextField(blank=True)
    accounts = models.ManyToManyField("chronology.EventAccount")
    account_count = models.PositiveSmallIntegerField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    class Meta:
        ordering = ["-id"]


class StatementPairAnswer(models.Model):
    """A person's answer to "Do these two agree?" for two statements of a comparison. Only ever added: the newest one
    for a pair counts. It is that person's view, never a finding, and nothing the app works out sets it."""

    class Answer(models.TextChoices):
        AGREES = "agrees", "They agree"
        CONFLICTS = "conflicts", "They conflict"
        NOT_SETTLED = "not_settled", "Does not settle it"

    comparison = models.ForeignKey(StatementComparison, on_delete=models.CASCADE, related_name="answers")
    first = models.ForeignKey("chronology.EventAccount", on_delete=models.CASCADE, related_name="+")
    second = models.ForeignKey("chronology.EventAccount", on_delete=models.CASCADE, related_name="+")
    answer = models.CharField(max_length=12, choices=Answer.choices)
    reason = models.CharField(max_length=500, blank=True)
    first_quote = models.CharField(max_length=64, help_text="Fingerprint of the first quote as it read then")
    second_quote = models.CharField(max_length=64, help_text="Fingerprint of the second quote as it read then")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    key = models.UUIDField(default=uuid.uuid4, editable=False,
                           help_text="The same on every copy, unlike the id: decides between two answers of one time")

    class Meta:
        ordering = ["-created_at", "-key"]
