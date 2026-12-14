from django.apps import AppConfig


class TasksConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "caseorg_core.tasks"
    label = "tasks"

    def ready(self) -> None:
        try:
            from caseorg_core.search import providers
        except ImportError:
            return
        from .services import search_provider

        try:
            providers.register("task", search_provider)
        except AttributeError:
            return

