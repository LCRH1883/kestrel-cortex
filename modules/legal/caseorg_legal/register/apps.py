from django.apps import AppConfig


class RegisterConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "caseorg_legal.register"
    label = "register"
    verbose_name = "Case document register"

    def ready(self) -> None:
        from caseorg_core.audit import actions
        from caseorg_core.cases import extensions
        from caseorg_core.documents import item_uses, numbering

        from .claim_paragraphs import claim_register_paragraphs, claim_source_ids

        extensions.claim_source_ids.register(claim_source_ids)
        extensions.claim_register_paragraphs.register(claim_register_paragraphs)

        # Court documents have their own numbers (CD-0001); they are not evidence.
        numbering.register_area("court_documents", "Court documents", "CD-")
        from django.db.models.signals import post_migrate

        post_migrate.connect(_separate_court_files, sender=self)

        actions.register(
            "register.paragraphs_renumbered", "Renumbered pleading paragraphs",
            area="register", area_words="Case documents",
        )

        actions.register(
            "register.paragraph_left_out", "Left a pleading paragraph out, or put it back",
            area="register", area_words="Case documents",
        )
        actions.register(
            "register.paragraph_struck", "Struck out pleading text by hand, or took a strike-out off",
            area="register", area_words="Case documents",
        )

        actions.register(
            "register.comparison_undone", "Undid a version comparison",
            area="register", area_words="Case documents",
        )

        from caseorg_core.sync import hooks as sync_hooks

        # An older copy has no table for these rows, so they wait until it is updated.
        sync_hooks.require_capability_for_models("paragraph-fact-links-v1", frozenset({"register.ParagraphFactLink"}))
        from . import sync_merge

        sync_merge.register()

        from . import kept_uses as register_kept_uses
        from . import uses
        from . import request_access

        request_access.register_sync_scopes()
        sync_hooks.register_capability(request_access.CAPABILITY, required_for=request_access.needs_capability)
        sync_hooks.require_capability_for_models(request_access.HINTS_CAPABILITY, frozenset({"register.NotARequest"}))

        # Where a file is used. ``kept``: filed court documents that keep it when its use in the case is withdrawn.
        item_uses.register("register", uses.court_documents, order=60, kept=register_kept_uses.kept_uses)
        item_uses.register("register_email", uses.delivering_emails, order=45)
        item_uses.register("letters", uses.letters, order=50)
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
