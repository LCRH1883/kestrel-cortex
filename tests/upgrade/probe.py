"""In-container helper for the upgrade test (tests/upgrade/run.sh). Synthetic demo data only.

Run inside the app image, reading this file from stdin so nothing needs mounting:

    python - snapshot            < probe.py   JSON: schema state, row count and checksum of every table
    python - fail-upgrade        < probe.py   run `manage.py upgrade` with a migration made to fail; expect exit 2
    python - after-failure       < probe.py   the half-done table is gone and the upgrade log says 'restored'
    python - meta URL            < probe.py   GET URL (/api/meta) and check version and schema status
    python3 probe.py compare A B              on the host: exit 1 unless snapshot files A and B match

The failing migration is written to a temporary folder inside the container, as a throwaway app installed through
a throwaway settings module. It is never in the repository, so it can never ship as a real migration. It depends on
every current leaf migration, so all of this version's real migrations are applied (and committed) first; then it
creates a table outside any transaction and raises. Only these disposable settings enable automatic restore.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

BACKEND = Path("/app/apps/legal/backend")
# A failed-then-restored upgrade is recorded in the upgrade log.
IGNORED_TABLES = {"core_appupgrade"}


def _django():
    sys.path[:0] = [str(BACKEND), "/app/core", "/app/modules/legal"]
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()


def snapshot() -> dict:
    _django()
    from django.db import connection
    from psycopg import sql

    from caseorg_core.audit.actions import UPGRADE
    from caseorg_core.platform import version

    tables = {}
    with connection.cursor() as cur:
        cur.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename")
        names = [name for (name,) in cur.fetchall()]
        for name in names:
            q = sql.SQL("SELECT count(*), md5(coalesce(string_agg(t::text, E'\\n' ORDER BY t::text), '')) FROM {} t")
            q = q.format(sql.Identifier("public", name))
            if name == "audit_auditevent":
                cur.execute(q + sql.SQL(" WHERE t.action <> %s"), [UPGRADE])
            # The first release predates the audit app. Compare every sync row there.
            elif name in {"sync_identity", "sync_syncchange"} and "audit_auditevent" in names:
                # The append-only audit event also produces an identity and an outbox row.
                cur.execute(q + sql.SQL("""
                    WHERE NOT EXISTS (
                        SELECT 1 FROM public.audit_auditevent a
                        WHERE t.table_name = 'audit_auditevent' AND t.row_pk = a.id::text AND a.action = %s
                    )
                """), [UPGRADE])
            else:
                cur.execute(q)
            count, digest = cur.fetchone()
            tables[name] = {"rows": count, "md5": digest}
    state = version.schema_state()
    return {"schema": {k: state[k] for k in ("fingerprint", "status", "applied_count")}, "tables": tables}


def compare(a: dict, b: dict) -> list[str]:
    diffs = []
    if a["schema"] != b["schema"]:
        diffs.append(f"schema: {a['schema']} != {b['schema']}")
    for name in sorted(set(a["tables"]) | set(b["tables"])):
        if name in IGNORED_TABLES:
            continue
        before, after = a["tables"].get(name), b["tables"].get(name)
        if before != after:
            diffs.append(f"{name}: {before} -> {after}")
    return diffs


def _leaf_migrations() -> list[tuple[str, str]]:
    _django()
    from django.db.migrations.loader import MigrationLoader

    return sorted(MigrationLoader(None, ignore_no_migrations=True).graph.leaf_nodes())


PROBE_MIGRATION = '''\
from django.db import migrations


def fail(apps, schema_editor):
    raise RuntimeError("synthetic failure injected by tests/upgrade (not a real migration)")


class Migration(migrations.Migration):
    atomic = False  # the half-done table survives the error, as a crashed real migration might leave it
    dependencies = {deps!r}
    operations = [
        migrations.RunSQL("CREATE TABLE upgrade_probe_halfdone (id int)", migrations.RunSQL.noop),
        migrations.RunPython(fail, migrations.RunPython.noop),
    ]
'''


def fail_upgrade() -> int:
    deps = _leaf_migrations()
    tmp = Path(tempfile.mkdtemp(prefix="upgrade-probe-"))
    app = tmp / "upgrade_probe"
    (app / "migrations").mkdir(parents=True)
    (app / "__init__.py").write_text("")
    (app / "migrations" / "__init__.py").write_text("")
    (app / "migrations" / "0001_fail.py").write_text(PROBE_MIGRATION.format(deps=deps))
    (tmp / "upgrade_probe_settings.py").write_text(
        "from config.settings import *  # noqa: F401,F403\n"
        "UPGRADE_RESTORE_ON_FAILURE = True\n"
        "INSTALLED_APPS = [*INSTALLED_APPS, 'upgrade_probe']  # noqa: F405\n"
    )
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": "upgrade_probe_settings"}
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(tmp), env.get("PYTHONPATH")]))
    proc = subprocess.run(
        [sys.executable, "manage.py", "upgrade", "--json"], cwd=BACKEND, env=env, capture_output=True, text=True
    )
    sys.stderr.write(proc.stderr)
    print(proc.stdout)
    if proc.returncode != 2:
        print(f"FAIL: expected exit 2 (failed and restored), got {proc.returncode}", file=sys.stderr)
        return 1
    result = json.loads(proc.stdout)
    steps = {s["step"]: s["ok"] for s in result["steps"]}
    if result["status"] != "restored" or steps.get("migrate") is not False or steps.get("restore") is not True:
        print(f"FAIL: unexpected result {result['status']} {steps}", file=sys.stderr)
        return 1
    if "synthetic failure injected" not in next(s["detail"] for s in result["steps"] if s["step"] == "migrate"):
        print("FAIL: the migrate step did not fail on the injected migration", file=sys.stderr)
        return 1
    return 0


def after_failure_checks() -> int:
    """With normal settings: the half-done table is gone and the upgrade log has one 'restored' entry."""
    _django()
    from django.db import connection

    with connection.cursor() as cur:
        cur.execute("SELECT to_regclass('public.upgrade_probe_halfdone')")
        gone = cur.fetchone()[0] is None
        cur.execute("SELECT count(*) FROM core_appupgrade WHERE status = 'restored'")
        restored = cur.fetchone()[0]
    if not gone or restored != 1:
        print(f"FAIL: half-done table gone={gone}, 'restored' log entries={restored}", file=sys.stderr)
        return 1
    return 0


def meta(url: str) -> int:
    expected = Path("/app/apps/legal/VERSION").read_text().strip()
    with urllib.request.urlopen(url, timeout=30) as resp:
        body = json.load(resp)
    print(json.dumps(body))
    if body.get("version") != expected or body.get("schema", {}).get("status") != "up_to_date":
        print(f"FAIL: expected version {expected} and schema up_to_date", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else ""
    if cmd == "snapshot":
        print(json.dumps(snapshot(), sort_keys=True))
        return 0
    if cmd == "compare" and len(argv) == 3:
        diffs = compare(*(json.loads(Path(p).read_text()) for p in argv[1:3]))
        for d in diffs:
            print("  differs:", d, file=sys.stderr)
        return 1 if diffs else 0
    if cmd == "fail-upgrade":
        return fail_upgrade()
    if cmd == "after-failure":
        return after_failure_checks()
    if cmd == "meta" and len(argv) == 2:
        return meta(argv[1])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
