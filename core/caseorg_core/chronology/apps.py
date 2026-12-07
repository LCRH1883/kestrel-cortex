from django.apps import AppConfig


class ChronologyConfig(AppConfig):
    name = "caseorg_core.chronology"
    label = "chronology"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        try:
            from caseorg_core.search import providers
        except ImportError:  # search app not present
            return
        from .services import search_provider

        try:
            providers.register("event", search_provider)
        except AttributeError:
            return
