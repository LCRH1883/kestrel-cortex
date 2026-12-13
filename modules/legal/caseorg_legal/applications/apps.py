from django.apps import AppConfig


class ApplicationsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "caseorg_legal.applications"
    label = "applications"
    verbose_name = "Applications, hearings and orders"

    def ready(self) -> None:
        from . import signals  # noqa: F401  (keeps group respondents in step with membership)

        try:
            from caseorg_core.search import providers
        except ImportError:
            return
        from .search_provider import search_applications

        try:
            providers.register("application", search_applications)
        except AttributeError:
            return
