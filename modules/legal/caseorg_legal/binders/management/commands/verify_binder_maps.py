"""Check older copies for incomplete frozen editions without changing any records."""
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count

from ...models import BinderEdition
from ...services import manifest_sha256


class Command(BaseCommand):
    help = "Check each frozen manifest hash and its leaf and placement counts."

    def handle(self, *args, **options):
        editions = BinderEdition.objects.filter(status=BinderEdition.Status.FROZEN).annotate(
            leaf_count=Count("leaves", distinct=True), placement_count=Count("placements", distinct=True),
        )
        checked = failures = 0
        for edition in editions.iterator():
            checked += 1
            manifest = edition.manifest
            if (not isinstance(manifest, dict) or manifest_sha256(manifest) != edition.manifest_sha256
                    or not isinstance(manifest.get("leaves"), list)
                    or not isinstance(manifest.get("placements"), list)
                    or edition.leaf_count != len(manifest["leaves"])
                    or edition.placement_count != len(manifest["placements"])):
                failures += 1
        if failures:
            raise CommandError(f"{failures} of {checked} frozen editions failed verification. "
                               "Keep this copy intact and compare with the originating copy before use.")
        self.stdout.write(f"Verified manifest hashes and page counts for {checked} frozen editions.")
