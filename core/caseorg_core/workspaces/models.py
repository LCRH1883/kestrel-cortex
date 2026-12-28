import uuid

from django.db import models


class Matter(models.Model):
    """Stable identity in this installation. The product owns its workspace details."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
