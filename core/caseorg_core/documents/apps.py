from django.apps import AppConfig
from django.conf import settings


class DocumentsConfig(AppConfig):
    name = "caseorg_core.documents"
    label = "documents"

    def ready(self):
        # Django spools large uploads here; it must exist before the first request.
        try:
            (settings.VAULT_DIR / "tmp").mkdir(parents=True, exist_ok=True)
        except OSError:
            pass  # reported by the health screen
