"""Who may work on a case: a placeholder for the day there are several users.

Nothing creates these rows yet and ``platform/access.can`` does not read them: today every signed-in user may open
every case. The table exists so that adding people later needs no change to existing records.
"""

from django.conf import settings
from django.db import models


class Membership(models.Model):
    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        EDITOR = "editor", "Editor"
        REVIEWER = "reviewer", "Reviewer"
        GUEST = "guest", "Guest"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="case_memberships")
    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=12, choices=Role.choices)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "proceeding"], name="uniq_membership_per_case")]
