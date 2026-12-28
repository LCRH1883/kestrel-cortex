from django.apps import AppConfig
from django.conf import settings


class DocumentsConfig(AppConfig):
    name = "caseorg_core.documents"
    label = "documents"

    def ready(self):
        from caseorg_core.sync import hooks

        from . import view_order
        from .models import EvidenceLink, EvidenceRelationship
        from .sync_capability import requires_derived_access_capability

        # Older receivers drop the type but acknowledge the change. Keep simple
        # links and deletions compatible without losing a directional relationship.
        hooks.register_capability(
            "evidence-relationships-v1",
            required_for=lambda change: change["model"] == EvidenceLink._meta.label
            and change.get("fields", {}).get("relationship", EvidenceRelationship.RELATED)
            != EvidenceRelationship.RELATED,
        )

        # A receiver without the saved views table would drop them and still move its cursor past them.
        hooks.register_capability(
            "evidence-views-v1", required_for=lambda change: change["model"] == "documents.SavedEvidenceView",
        )
        hooks.register_capability(view_order.CAPABILITY, required_for=view_order.has_order)
        hooks.register_capability(
            "evidence-flags-v1", required_for=lambda change: change["model"] == "documents.EvidenceFlag",
        )

        hooks.register_capability(
            "evidence-derived-access-v1",
            required_for=requires_derived_access_capability,
        )

        hooks.register_merge_parts(self.get_model("EvidenceDetails"), (("Item", ("evidence_item",)),))

        # Django spools large uploads here; it must exist before the first request.
        try:
            (settings.VAULT_DIR / "tmp").mkdir(parents=True, exist_ok=True)
        except OSError:
            pass  # reported by the health screen
