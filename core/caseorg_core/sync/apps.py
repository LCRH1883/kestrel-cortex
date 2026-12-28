from django.apps import AppConfig
from django.db.models.signals import post_migrate


class SyncConfig(AppConfig):
    name = "caseorg_core.sync"
    label = "sync"
    verbose_name = "Sync identities and label blocks"

    def ready(self):
        post_migrate.connect(_install_after_migrate, sender=self)
        from caseorg_core.review import upload_backfill
        from caseorg_core.review.models import ImportBatch

        from . import hooks

        # Older files grouped by import date on two copies are the same upload, not competing edits.
        hooks.register_reconciler(ImportBatch, upload_backfill.reconcile)


def _install_after_migrate(sender, using="default", **kwargs):
    # Runs after every `migrate` (and flush): installs identity triggers on tables created since
    # the last run and backfills their rows. Idempotent and cheap when nothing is new.
    from .identity import install_identity

    install_identity(using=using)
