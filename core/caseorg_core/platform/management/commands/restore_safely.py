"""Try the safe restore (``platform.restore_plan``) on made-up data. Not for real data yet: it has no window and does not
stop the app. Use ``restore`` as before for a real backup.

    python manage.py restore_safely compare BACKUP.tar.gz --user OWNER --made-up-target DATABASE
    python manage.py restore_safely run PLAN --confirm RESTORE --user OWNER --made-up-target DATABASE
    python manage.py restore_safely recover --made-up-target DATABASE
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.platform import restore_plan, upgrade
from caseorg_core.platform.backups import BackupError


class NothingRunning:
    """The command is alone with a made-up database: there is nothing to stop or start."""

    def stop(self) -> None:
        pass

    def start(self) -> None:
        pass


def refuse_real_data(target: str) -> None:
    """Only a test database, or one named on purpose that holds nothing but made-up cases and evidence."""
    name = upgrade.db_params()["dbname"]
    if os.environ.get("PYTEST_CURRENT_TEST") and name.startswith("test_"):
        return
    if target != name:
        raise CommandError("This command is for made-up data only. Name the database with --made-up-target.")
    for model, manager in ((Proceeding, Proceeding.all_objects), (EvidenceItem, EvidenceItem._base_manager)):
        if manager.filter(is_synthetic=False).exists():
            raise CommandError(f"This database holds {model._meta.verbose_name_plural} that are not made up. Nothing was changed.")


class Command(BaseCommand):
    help = "Try the safe restore on made-up data (refuses any other database)."

    def add_arguments(self, parser):
        parser.add_argument("step", choices=["compare", "run", "recover"])
        parser.add_argument("what", nargs="?", default="", help="compare: the backup file; run: the plan's id.")
        parser.add_argument("--user", default="", help="The owner's sign-in name.")
        parser.add_argument("--confirm", default="", help=f"run: the word {restore_plan.WORD}.")
        parser.add_argument("--made-up-target", default="", help="The name of the made-up database.")

    def handle(self, *args, **options):
        step = options["step"]
        refuse_real_data(options["made_up_target"])
        user = get_user_model().objects.filter(username=options["user"]).first() if step != "recover" else None
        try:
            if step == "compare":
                result = asdict(restore_plan.prepare(Path(options["what"]), user=user))
            elif step == "run":
                result = restore_plan.run(options["what"], options["confirm"], user=user, services=NothingRunning())
            else:
                result = {"recovered": restore_plan.recover()}
        except BackupError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(result, indent=2))
