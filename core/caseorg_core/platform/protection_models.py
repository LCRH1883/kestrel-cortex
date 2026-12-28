"""Account protection: the authenticator app, its recovery codes, and how long a sign-in lasts.

All of it belongs to this installation: never synced (``sync/registry.py``: local) and never sent by any API.
"""

import uuid

from django.conf import settings
from django.db import models


class TwoStepSignIn(models.Model):
    """One account's authenticator app. Without ``enabled_at`` it is only being set up and changes nothing."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    secret = models.TextField(help_text="Encrypted (platform/two_step.py); never logged or returned")
    enrolment = models.UUIDField(default=uuid.uuid4, help_text="New for every setup")
    started_at = models.DateTimeField()
    enabled_at = models.DateTimeField(null=True, blank=True)
    last_step = models.BigIntegerField(default=0, help_text="Time step of the last accepted code: none is used twice")

    def __str__(self) -> str:
        return f"Two-step sign-in {'on' if self.enabled_at else 'being set up'}"


class TwoStepRecoveryCode(models.Model):
    """One single-use recovery code, kept only as a hash."""

    two_step = models.ForeignKey(TwoStepSignIn, on_delete=models.CASCADE, related_name="recovery_codes")
    digest = models.CharField(max_length=64)
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["two_step", "digest"], name="unique_two_step_recovery_code")]


class SignInTimes(models.Model):
    """How long one account stays signed in. No row: the defaults, which are how it worked before."""

    IDLE_CHOICES = (0, 15, 30, 60, 120, 240, 480)  # minutes; 0 = never
    LENGTH_CHOICES = (12, 24, 72, 168, 336)  # hours; 336 (two weeks) is Django's own cookie age

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    idle_minutes = models.PositiveSmallIntegerField(default=0)
    session_hours = models.PositiveSmallIntegerField(default=336)
    changed_at = models.DateTimeField()
