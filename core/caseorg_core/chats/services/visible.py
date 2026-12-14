"""Which chats a proceeding can see. Every answer comes from documents.scope, so a chat that is not visible in
the proceeding is never listed, counted or named by anything built on this module."""

from __future__ import annotations

from django.db.models import CharField, Exists, OuterRef, Q, QuerySet, Value
from django.db.models.functions import Concat

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.models import Acquisition, DocumentVersion, FamilyLink
from caseorg_core.review import policy

from ..models import ChatMediaFile, ChatSource, ChatTranslation, TranslationLayer
from .translations import IMPORT_PREFIX


def chat_versions(proceeding: Proceeding) -> QuerySet[DocumentVersion]:
    return scope.all_visible_versions(proceeding).filter(kind=DocumentVersion.Kind.CHAT)


def media(proceeding: Proceeding) -> QuerySet[ChatMediaFile]:
    """Folder companions require the exact visible item and bytes. A ZIP also owns its embedded
    bytes when its separate copy has no grant here. A seal or trash still hides that file.
    """
    copies = scope.visible_acquisitions(proceeding).filter(
        evidence_item_id=OuterRef("added_item_id"), blob__sha256=OuterRef("sha256"))
    ungranted = (Acquisition.objects.filter(policy.not_sealed_acquisitions(proceeding),
                                            evidence_item__trashed_at__isnull=True)
                 .exclude(pk__in=scope.approved_grants(proceeding).values("acquisition_id")))
    embedded = FamilyLink.objects.filter(
        role=FamilyLink.Role.ARCHIVE_MEMBER, parent_version_id=OuterRef("source__version_id"),
        child_item_id=OuterRef("added_item_id"), child_acquisition__in=ungranted,
        child_acquisition__blob__sha256=OuterRef("sha256"))
    return (ChatMediaFile.objects.filter(source__version__in=chat_versions(proceeding))
            .filter(Q(added_item__isnull=True) | Exists(copies) | Exists(embedded)))


def translation_file(proceeding, reference, sha256):
    """Resolve an older import by its recorded label, version number and digest, including a relabelled item."""
    def ref(path):
        return Concat(path, Value(" v"), "number", output_field=CharField())

    return (scope.all_visible_versions(proceeding).filter(blob__sha256=sha256)
            .alias(current=ref("evidence_item__label"), previous=ref("evidence_item__label_aliases__label"))
            .filter(Q(current=reference) | Q(previous=reference)))


def layers(proceeding: Proceeding) -> QuerySet[TranslationLayer]:
    """Only layers whose chat and imported translation file are both still visible.

    Before chats 0013, only the imported rows linked back to the file. A missing or unverifiable
    reference on any of those rows must not turn the layer into an ordinary typed translation.
    """
    inputs = ChatTranslation.objects.filter(layer_id=OuterRef("pk"), provider__startswith=IMPORT_PREFIX)
    matched = translation_file(proceeding, OuterRef("model_id"), OuterRef("input_sha256"))
    legacy_or_typed = Q(imported_version__isnull=True, origin={}) & ~Exists(inputs.filter(~Exists(matched)))
    return (TranslationLayer.objects.filter(proceeding=proceeding, source__version__in=chat_versions(proceeding))
            .filter(Q(imported_version__in=scope.all_visible_versions(proceeding)) | legacy_or_typed))


def sources(proceeding: Proceeding) -> list[ChatSource]:
    """One chat per visible evidence item: its newest visible chat version (what its label opens)."""
    out: dict[int, ChatSource] = {}
    rows = (ChatSource.objects.filter(version__in=chat_versions(proceeding))
            .select_related("version__evidence_item", "current_run").order_by("version__evidence_item_id", "-version__number"))
    for s in rows:
        out.setdefault(s.version.evidence_item_id, s)
    return list(out.values())


def source_ids(proceeding: Proceeding) -> set[int]:
    return {s.id for s in sources(proceeding)}
