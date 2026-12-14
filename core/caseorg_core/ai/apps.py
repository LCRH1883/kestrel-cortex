from django.apps import AppConfig


class AiConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "caseorg_core.ai"
    label = "ai"

    def ready(self) -> None:
        try:
            from caseorg_core.search import providers
        except ImportError:
            return
        from .services.snippets import search_provider

        try:
            providers.register("approved_snippet", search_provider)
        except AttributeError:
            return

