from django.apps import AppConfig


class ArgumentsConfig(AppConfig):
    name = "caseorg_legal.arguments"
    label = "arguments"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from .services import argument_search_provider, claim_uses_for_page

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
