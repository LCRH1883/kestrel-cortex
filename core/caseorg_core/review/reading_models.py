"""A person's own reading of a document version: which pages they have seen, and their bookmarks.

Both are personal (``sync/registry.py`` ``PERSONAL_FIELDS``): only the owner's devices receive them, and a desktop's
push always belongs to its paired user. They never change the stored file or anything another person sees.

- ``PageView``: one row per person and version. ``pages`` is the sorted list of page numbers shown on screen for
  about a second; ``last_page`` is where to resume. Progress is worked out from it (``reading.progress``): 100% only
  when every page was seen. The person and version are its natural key, so the same reading on two copies is one row.
- ``ReaderBookmark``: a named page in a version, nested up to three levels under ``parent``. Deleting sets
  ``deleted_at`` (``TOMBSTONE_FIELDS``) so a deleted bookmark stays deleted on every copy.
"""

from django.conf import settings
from django.db import models

from caseorg_core.documents.models import DocumentVersion


class PageView(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="page_views")
    version = models.ForeignKey(DocumentVersion, on_delete=models.CASCADE, related_name="page_views")
    pages = models.JSONField(default=list, help_text="Sorted page numbers seen on screen (1-based)")
    last_page = models.PositiveIntegerField(default=1, help_text="Where to resume reading")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "version"], name="review_pageview_user_version")]
        indexes = [models.Index(fields=["user", "-updated_at"], name="review_pageview_recent_idx")]

    def __str__(self) -> str:
        return f"{self.user_id} read {len(self.pages)} pages of version {self.version_id}"


class ReaderBookmark(models.Model):
    MAX_DEPTH = 3

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reader_bookmarks")
    version = models.ForeignKey(DocumentVersion, on_delete=models.CASCADE, related_name="reader_bookmarks")
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="children")
    title = models.CharField(max_length=200)
    page = models.PositiveIntegerField()
    position = models.PositiveIntegerField(default=0, help_text="Order among its siblings")
    deleted_at = models.DateTimeField(null=True, blank=True, help_text="Deleted bookmarks stay deleted in sync")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["position", "page", "id"]
        indexes = [models.Index(fields=["user", "version"], name="review_bookmark_owner_idx")]

    def __str__(self) -> str:
        return self.title

    def depth(self) -> int:
        """1 for a top-level bookmark."""
        depth, node = 1, self
        while node.parent_id is not None:
            node = node.parent
            depth += 1
        return depth
