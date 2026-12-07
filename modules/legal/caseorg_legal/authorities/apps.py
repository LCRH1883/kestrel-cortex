from django.apps import AppConfig


class AuthoritiesConfig(AppConfig):
    name = "caseorg_legal.authorities"
    label = "authorities"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        try:
            from caseorg_core.search import providers
        except ImportError:  # search app not present
            return
        from .services import search_provider

        try:
            providers.register("authority", search_provider)
        except AttributeError:
            return
