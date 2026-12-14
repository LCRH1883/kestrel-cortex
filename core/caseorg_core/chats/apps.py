from django.apps import AppConfig


class ChatsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "caseorg_core.chats"
    label = "chats"

    def ready(self) -> None:
        try:
            from caseorg_core.search import providers
        except ImportError:
            return
        from .services.transcripts import search_provider

        providers.register("chat_transcript", search_provider)
