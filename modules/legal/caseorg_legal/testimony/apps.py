from django.apps import AppConfig


class TestimonyConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "caseorg_legal.testimony"
    label = "testimony"

    def ready(self) -> None:
        from caseorg_core.documents import item_uses

        from . import uses

        item_uses.register("excerpts", uses.excerpts, order=78)
