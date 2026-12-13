from django.apps import AppConfig


class ArgumentsConfig(AppConfig):
    name = "caseorg_legal.arguments"
    label = "arguments"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from caseorg_core.citations import carry as passage_carry

        from . import carry
        from .services import argument_search_provider, claim_uses_for_page

        # Evidence links and reasoning sources follow a passage onto a replaced file's new version.
        passage_carry.register("evidence_uses", in_use=carry.uses_in_use, move=carry.move_uses)
        passage_carry.register("reasoning_sources", in_use=carry.reasoning_in_use, move=carry.move_reasoning)

        # Paper lookup shows which claims cite a binder page. Optional dependency.
        try:
            from caseorg_legal.binders.services import register_claim_use_provider
        except ImportError:
            pass
        else:
            register_claim_use_provider(claim_uses_for_page)

        # Search finds this proceeding's arguments. Optional dependency.
        try:
            from caseorg_core.search import providers

            providers.register("argument", argument_search_provider)
        except (ImportError, AttributeError):
            pass

        # Register legal proposal handlers (argument, evidence_use) into core's AI proposals framework.
        try:
            from .proposal_handlers import register_legal_proposal_handlers

            register_legal_proposal_handlers()
        except ImportError:
            pass
