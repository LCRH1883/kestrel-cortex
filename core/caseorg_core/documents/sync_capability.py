"""Keep source-bound versions and their file hashes from peers that drop the access field."""

from caseorg_core.documents.models import Blob, DocumentVersion
from caseorg_core.extraction.models import Rendition


def requires_derived_access_capability(change):
    fields = change.get("fields") or {}
    if change["model"] == DocumentVersion._meta.label:
        return bool(fields.get("requires_parent_access"))
    if change["model"] == Blob._meta.label and (sha256 := fields.get("sha256")):
        return (
            DocumentVersion.objects.filter(blob__sha256=sha256, requires_parent_access=True).exists()
            or Rendition.objects.filter(blob__sha256=sha256, source_version__requires_parent_access=True).exists()
        )
    return False
