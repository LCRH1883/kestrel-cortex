from django.apps import AppConfig


class CorrespondenceConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "caseorg_core.correspondence"
    label = "correspondence"

    def ready(self):
        from caseorg_core.documents import numbering
        from caseorg_core.search import providers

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
