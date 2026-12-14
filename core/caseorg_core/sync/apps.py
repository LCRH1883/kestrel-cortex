from django.apps import AppConfig
from django.db.models.signals import post_migrate


class SyncConfig(AppConfig):
    name = "caseorg_core.sync"
    label = "sync"
    verbose_name = "Sync identities and label blocks"

    def ready(self):
        post_migrate.connect(_install_after_migrate, sender=self)


def _install_after_migrate(sender, using="default", **kwargs):
    # Runs after every `migrate` (and flush): installs identity triggers on tables created since
    # the last run and backfills their rows. Idempotent and cheap when nothing is new.
    from .identity import install_identity

    install_identity(using=using)
