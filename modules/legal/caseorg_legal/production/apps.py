from django.apps import AppConfig


class ProductionConfig(AppConfig):
    name = "caseorg_legal.production"
    label = "production"

    def ready(self) -> None:
        from caseorg_core.audit import actions
        from caseorg_core.correspondence.services.search_scopes import register_version_selector
        from caseorg_core.documents import item_uses, numbering
        from caseorg_core.sync import export_scope, hooks

        from . import admissibility, export, redaction, schedule, schedule_export, schedule_sync, services, sync, uses
        from . import file_places as production_places
        from .models import PrivilegeSchedule, ProductionEdition
        from .search_provider import versions_for_production, versions_for_bates

        hooks.require_capability_for_models("admissibility-records-v1", {"production.AdmissibilityRecord"})
        export_scope.register_model_scope("production.AdmissibilityRecord", ("proceeding",),
                                          ("item", "source__evidence_item"), admissibility.sync_visible)
        # Production numbers: each case's own run, prefix set in Settings → Numbering.
        numbering.register_series(services.NUMBER_SERIES, "Production numbers", services.DEFAULT_PREFIX)
        # A frozen edition travels whole, with its entries, or not at all.
        register_version_selector("production", versions_for_production)
        register_version_selector("bates", versions_for_bates)

        hooks.register_snapshot(ProductionEdition, sync, members=sync.MEMBERS.values())
        hooks.register_capability(sync.BATES_CAPABILITY, required_for=sync.requires_bates_capability)
        # An approved privilege list travels whole, with its rows, or not at all.
        hooks.register_snapshot(PrivilegeSchedule, schedule_sync, members=schedule_sync.MEMBERS.values())
        # Where a file is used. ``kept``: frozen editions and approved lists keep their items when use here is
        # withdrawn. ``places``: the line in Diagnostics.
        item_uses.register("production", uses.productions, order=75, kept=services.kept_uses,
                           places=production_places.places)
        item_uses.register("privilege_list", uses.privilege_lists, order=76, kept=schedule.kept_uses)
        actions.register(services.AUDIT_EDITION_FROZEN, "Froze a production edition",
                         area="production", area_words="Productions")
        actions.register(redaction.AUDIT_REDACTED_COPY, "Created a redacted PDF copy")
        actions.register(redaction.AUDIT_REDACTION_SHARING, "Authorized a checked redacted copy for sharing")
        actions.register(services.AUDIT_REDACTION_CONFIRMED, "Confirmed a redacted version")
        actions.register(services.AUDIT_EDITION_SENT, "Recorded that a production edition was sent")
        actions.register(export.AUDIT_FOLDER_EXPORTED, "Exported a production folder")
        actions.register(export.AUDIT_PRIVATE_LOG_EXPORTED, "Exported a private production log")
        actions.register(schedule.AUDIT_SCHEDULE_APPROVED, "Approved a draft privilege list")
        actions.register(schedule_export.AUDIT_SCHEDULE_EXPORTED, "Exported a draft privilege list")
