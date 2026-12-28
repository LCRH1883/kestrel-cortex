from django.apps import AppConfig

ATTACHMENT_RECEIPT_CORRECTIONS_CAPABILITY = "attachment-receipt-corrections-v1"


class CorrespondenceConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "caseorg_core.correspondence"
    label = "correspondence"

    def ready(self):
        from caseorg_core.documents import item_uses, numbering
        from caseorg_core.search import providers
        from caseorg_core.sync import hooks

        from . import uses
        from .models import AttachmentLetterChoice, AttachmentReceiptCorrection

        hooks.register_capability(
            "attachment-letter-choices-v1",
            required_for=lambda change: change["model"] == AttachmentLetterChoice._meta.label,
        )
        hooks.register_capability(
            ATTACHMENT_RECEIPT_CORRECTIONS_CAPABILITY,
            required_for=lambda change: change["model"] == AttachmentReceiptCorrection._meta.label,
        )

        item_uses.register("email", uses.shown, order=40)
        numbering.register_area("correspondence", "Correspondence", "COR-")
        from django.db.models.signals import post_migrate

        post_migrate.connect(_separate_correspondence, sender=self)

        from .services.search import search_provider

        providers.register("correspondence", search_provider)


def _separate_correspondence(sender, using="default", **kwargs) -> None:
    """Number legacy files that were explicitly filed under Correspondence."""
    from django.db import connections

    if not connections[using].vendor == "postgresql":
        return
    from .separate import separate_correspondence

    for line in separate_correspondence():
        print(f"  correspondence: {line}")
