from django.apps import AppConfig


class LawciteConfig(AppConfig):
    name = "caseorg_legal.lawcite"
    label = "lawcite"
    verbose_name = "Citations in drafts"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from .sync_links import register

        register()  # citation links in drafts carry ids that sync rewrites (caseorg_core.sync.hooks)
