"""Move AI agent data out of the vault (``VAULT_DIR/_agents``) into ``AGENT_DATA_DIR``. Never overwrites."""

from django.core.management.base import BaseCommand, CommandError

from caseorg_core.ai.services.agent_data_dir import configured_agent_dir, data_dir_problem, move_legacy_agent_data


class Command(BaseCommand):
    help = "Move AI agent homes, sign-ins and scratch from VAULT_DIR/_agents to AGENT_DATA_DIR (once, no overwrite)."

    def handle(self, *args, **options):
        problem = data_dir_problem()
        if problem:
            raise CommandError(problem)
        report = move_legacy_agent_data(configured_agent_dir())
        if report["skipped_reason"]:
            self.stdout.write(f"Nothing moved: {report['skipped_reason']}.")
            return
        self.stdout.write(f"Moved {len(report['moved'])} item(s) from {report['from']} to {report['to']}.")
        for rel in report["moved"]:
            self.stdout.write(f"  moved {rel}")
        for rel in report["kept"]:
            self.stdout.write(f"  kept in place (already at destination, not overwritten): {rel}")
