from django.apps import AppConfig


class RegisterConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "caseorg_legal.register"
    label = "register"
    verbose_name = "Case document register"

    def ready(self) -> None:
        from caseorg_core.audit import actions
        from caseorg_core.documents import kept_uses, numbering

        # Court documents have their own numbers (CD-0001); they are not evidence.
        numbering.register_area("court_documents", "Court documents", "CD-")
        from django.db.models.signals import post_migrate

        post_migrate.connect(_separate_court_files, sender=self)

        actions.register(
            "register.paragraphs_renumbered", "Renumbered pleading paragraphs",
            area="register", area_words="Case documents",
        )

        from . import kept_uses as register_kept_uses

        # Filed court documents that keep an item when its use in the case is withdrawn.
        kept_uses.register("register", register_kept_uses.kept_uses)
        try:
            from caseorg_core.search import providers
        except ImportError:
            return
        from .search_provider import search_case_documents

        try:
            providers.register("case_document", search_case_documents)
        except AttributeError:
            return


def _separate_court_files(sender, using="default", **kwargs) -> None:
    """After every migrate: court document files saved as evidence before 0.9.5 get their own CD numbers."""
    from django.db import connections

    if not connections[using].vendor == "postgresql":
        return
    from .separate import separate_court_files

    for line in separate_court_files():
        print(f"  court documents: {line}")
