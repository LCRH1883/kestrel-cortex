"""Scope case mail and its attachment metadata to the exact versions being displayed."""

from django.db.models import Count, Exists, F, OuterRef, Q

from caseorg_core.documents import scope
from caseorg_core.documents.models import FamilyLink

from ..models import Correspondence, MimePart
from .ingest import AREA


def mailbox(proceeding):
    """Letters use item visibility. Parsed messages require the version that supplied the headers."""
    return Correspondence.objects.filter(evidence_item__area=AREA).filter(
        Q(email__isnull=True, evidence_item__in=scope.visible_items(proceeding))
        | Q(email__native_version__in=scope.all_visible_versions(proceeding),
            email__native_version__evidence_item_id=F("evidence_item_id"))
    )


def child_links(proceeding):
    """The caller scopes the parent. A different version of the child grants no access here."""
    return FamilyLink.objects.filter(
        child_version__evidence_item_id=F("child_item_id"),
        child_version__in=scope.all_visible_versions(proceeding),
    )


def linked_parts(proceeding):
    links = child_links(proceeding).filter(
        parent_version_id=OuterRef("message__native_version_id"),
        locator=OuterRef("path"),
        child_item_id=OuterRef("child_item_id"),
    )
    return MimePart.objects.filter(Exists(links), child_item__isnull=False)


def attachment_counts(proceeding, message_ids):
    attachments = linked_parts(proceeding).filter(
        message_id__in=message_ids, role__in=[MimePart.Role.ATTACHMENT, MimePart.Role.EMBEDDED_MESSAGE],
    )
    return dict(attachments.order_by().values_list("message_id").annotate(total=Count("pk")))


def parts(proceeding, msg):
    """Omit descendants of a hidden MIME container even if they have no file of their own."""
    parts = list(msg.parts.select_related("child_item", "parent").order_by("order"))
    visible = set(linked_parts(proceeding).filter(message=msg).values_list("pk", flat=True))
    hidden = {p.path for p in parts if p.child_item_id and p.pk not in visible}
    return [p for p in parts if not any(p.path == path or p.path.startswith(path + ".") for path in hidden)]
