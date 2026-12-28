"""Case stages: the lanes of the All cases board. The owner may rename, reorder, add and hide them."""

from django.db import models


class CaseStage(models.Model):
    name = models.CharField(max_length=60, unique=True)
    position = models.PositiveIntegerField(default=0)
    hidden = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self) -> str:
        return self.name
