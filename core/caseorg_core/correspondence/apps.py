from django.apps import AppConfig


class CorrespondenceConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "caseorg_core.correspondence"
    label = "correspondence"

    def ready(self):
        from caseorg_core.search import providers

        from .services.search import search_provider

        providers.register("correspondence", search_provider)
