"""Run both upgrade directions against an extracted Mac release and the checkout.

    "/path/Cortex Case.app/Contents/Resources/python/bin/python3" -B \
        tests/integration/mixed_version_sync.py "/path/Cortex Case.app" \
        --fixture-pythonpath /path/to/dev/site-packages

Uses the bundle's Python and PostgreSQL, loopback HTTP, and a fresh temporary
database cluster and pair of data directories per direction. On a failed
scenario the final server log lines are printed before cleanup.
"""

import argparse
import ast
import os
import secrets
import shlex
import socket
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

import evidence_linking_sync as links

lab = links.lab
REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "tests/acceptance/seed-evidence-linking.py"


def ports():
    with socket.socket() as postgres, socket.socket() as hub, socket.socket() as desk:
        sockets = (postgres, hub, desk)
        for listener in sockets:
            listener.bind(("127.0.0.1", 0))
        return tuple(listener.getsockname()[1] for listener in sockets)


class Pair:
    def __init__(self, app, release, root, newer_side, comparison, fixture_deps):
        self.resources = app / "Contents/Resources"
        self.pg = self.resources / "postgres/bin"
        self.release = release
        self.root = root
        self.checkout = {newer_side} if comparison is None else set()
        self.comparison = comparison
        self.newer_side = newer_side
        self.fixture_deps = fixture_deps
        self.pg_port, hub_port, desk_port = ports()
        self.http = {"hub": hub_port, "desk": desk_port}
        self.env = {
            "HOME": str(root),
            "PATH": os.pathsep.join((str(self.pg), "/usr/bin", "/bin")),
            "LC_ALL": "en_US.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PGPASSWORD": secrets.token_hex(24),
        }
        self.servers = {}

    def pg_run(self, *args):
        return subprocess.run(
            [self.pg / args[0], *args[1:]], env=self.env, check=True, capture_output=True, text=True,
            timeout=60,
        )

    def init(self):
        password = self.root / "pg-password"
        password.write_text(self.env["PGPASSWORD"])
        share, = (self.pg.parent / "share").glob("*/postgres.bki")
        try:
            self.pg_run("initdb", "-D", self.root / "pg", "-L", share.parent, "-U", "caseorg",
                        "--auth=scram-sha-256", "--encoding=UTF8", f"--pwfile={password}")
        finally:
            password.unlink()
        options = shlex.join(("-h", "127.0.0.1", "-p", str(self.pg_port), "-k", str(self.root)))
        self.pg_run("pg_ctl", "-D", self.root / "pg", "-l", self.root / "postgres.log",
                    "-o", options, "-w", "start")
        for side in self.http:
            self.pg_run("createdb", "-h", "127.0.0.1", "-p", str(self.pg_port), "-U", "caseorg",
                        f"test_mixed_{side}")
            self.manage(side, "migrate", "--noinput")
        self.manage("hub", "seed_demo", "--no-files")
        self.manage("desk", "shell", script=(
            "from django.contrib.auth import get_user_model as U;"
            f"U().objects.create_superuser('desk-admin', password={lab.PASSWORD!r})"
        ))
        for side in self.http:
            self.start(side)

    def command(self, side, args):
        source = side in self.checkout
        resources = self.comparison if self.comparison and side == self.newer_side else self.resources
        backend = REPO / "apps/legal/backend" if source else resources / "backend"
        packages = REPO if source else backend
        pythonpath = [str(packages / p) for p in ("core", "modules/legal")]
        if source and self.fixture_deps:
            pythonpath.append(str(self.fixture_deps))
        env = {
            **self.env,
            "CASEORG_MODE": "desktop" if side == "desk" else "server",
            "CASEORG_VERSION": self.release,
            "PYTHONPATH": os.pathsep.join(pythonpath),
            "DATA_DIR": str(self.root / side),
            "CASEORG_TOOLS_DIR": str(self.resources / "tools"),
            "DJANGO_SECRET_KEY": f"synthetic-mixed-version-{side}",
            "POSTGRES_HOST": "127.0.0.1",
            "POSTGRES_PORT": str(self.pg_port),
            "POSTGRES_DB": f"test_mixed_{side}",
            "POSTGRES_USER": "caseorg",
            "POSTGRES_PASSWORD": self.env["PGPASSWORD"],
            "DEMO_USERNAME": "owner" if side == "hub" else "desk-admin",
            "DEMO_PASSWORD": lab.PASSWORD,
        }
        return [resources / "python/bin/python3", backend / "manage.py", *args], env, backend

    def manage(self, side, *args, script=None):
        if script is not None:
            args = (*args, "-c", script)
        command, env, cwd = self.command(side, args)
        result = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, timeout=300)
        assert result.returncode == 0, f"{side} {args[0]}: {result.stdout[-1800:]}\n{result.stderr[-3000:]}"
        return result.stdout

    def url(self, side):
        return f"http://127.0.0.1:{self.http[side]}"

    def start(self, side):
        command, env, cwd = self.command(side, ("runserver", f"127.0.0.1:{self.http[side]}", "--noreload"))
        with (self.root / f"{side}.log").open("a") as log:
            proc = self.servers[side] = subprocess.Popen(command, cwd=cwd, env=env, stdout=log, stderr=log)
        for _ in range(120):
            assert proc.poll() is None, f"{side} exited during startup"
            try:
                with urllib.request.urlopen(self.url(side) + "/api/health/ready", timeout=2):
                    return
            except OSError:
                time.sleep(0.5)
        raise AssertionError(f"{side} failed to become ready")

    def stop(self, side):
        proc = self.servers.pop(side, None)
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    def upgrade(self, side):
        self.stop(side)
        self.checkout.add(side)
        self.manage(side, "migrate", "--noinput")
        self.start(side)

    def cursors(self):
        output = self.manage("desk", "shell", script=(
            "from caseorg_core.sync.models import SyncPeer;"
            "print(SyncPeer.objects.values_list('last_cursor', 'last_pushed_cursor').get())"
        ))
        return ast.literal_eval(output.strip().splitlines()[-1])

    def close(self):
        for side in list(self.servers):
            self.stop(side)
        if (self.root / "pg/postmaster.pid").exists():
            self.pg_run("pg_ctl", "-D", self.root / "pg", "-m", "fast", "-w", "stop")


def scenario(pair, source):
    hub = lab.Client(pair.url("hub")).login("owner")
    desk = lab.Client(pair.url("desk")).login("desk-admin")
    peers = {"hub": hub, "desk": desk}
    old = "desk" if source == "hub" else "hub"

    def identity(client):
        meta = client.ok("GET", "/api/meta")
        schema = meta["schema"]
        assert schema["status"] == "up_to_date", schema
        return meta["version"], schema["fingerprint"], meta["sync_protocol"]

    release_meta, newer_meta = identity(peers[old]), identity(peers[source])
    assert release_meta[0] == pair.release
    assert release_meta[2] == newer_meta[2]
    if pair.comparison:
        assert release_meta[0] != newer_meta[0]
    else:
        assert release_meta[1] != newer_meta[1]
    print(f"{source}={newer_meta}, {old}={release_meta} (version, schema, protocol)", flush=True)

    code = hub.ok("POST", "/api/settings/sync/pairing-codes", {
        "device_name": "Synthetic Mac", "trust_site": True,
    })["code"]
    desk.ok("POST", "/api/settings/sync/pair", {
        "server_url": pair.url("hub"), "pairing_code": code, "device_name": "Synthetic Mac",
    })
    links.synchronize(desk)
    hub.save("From synthetic hub", q="hub")
    desk.save("From synthetic desktop", q="desktop")
    links.synchronize(desk)
    assert desk.views()["From synthetic hub"]["definition"]["q"] == "hub"
    assert hub.views()["From synthetic desktop"]["definition"]["q"] == "desktop"
    print("PASS saved views push and pull across backends", flush=True)

    if pair.comparison:
        return

    pair.manage(source, "shell", script=FIXTURE.read_text())
    links.synchronize(desk)
    candidate = links.find(peers[source], "P1709")
    assert candidate["proposal_id"] and candidate["locator"]["block_key"] == "s1:r2", candidate
    links.accept(peers[source], "P1709", "context")
    before = pair.cursors()
    index = 0 if old == "desk" else 1
    expected = f"paused_update_{'desktop' if old == 'desk' else 'server'}"
    for _ in range(2):
        result = lab.sync(desk)
        assert result["status"] == expected, result
        assert pair.cursors()[index] == before[index], result
    pair.manage(old, "shell", script=(
        "from caseorg_legal.arguments.models import EvidenceUse;"
        "assert not EvidenceUse.objects.filter(proposition__local_id='P1709').exists()"
    ))
    print(f"PASS {expected} leaves the blocked cursor unchanged on retry", flush=True)

    pair.upgrade(old)
    assert identity(peers[old]) == newer_meta
    links.synchronize(desk)

    def linked_use(side):
        row = links.proposal(peers[side], "P1709")
        assert row["status"] == "accepted", row
        assert row["created_object_type"] == "arguments.EvidenceUse", row
        output = pair.manage(side, "shell", script=f"""
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.sync.identity import uuid_for
from caseorg_legal.analysis.models import LinkBasis
from caseorg_legal.arguments.models import EvidenceUse

basis = LinkBasis.objects.get(proceeding__code="C1", proposition__local_id="P1709")
use = EvidenceUse.objects.get(proposition=basis.proposition)
assert basis.proposal_id == {int(row["id"])}
assert use.pk == {int(row["created_object_id"])}
assert str(uuid_for(use)) == basis.proposal.created_object_id
assert use.acquisition_id == basis.acquisition_id and use.anchor_id == basis.anchor_id
assert use.direction == "context" and "11:32" in use.anchor.quote
segment, = use.anchor.segments
block = SourceBlock.objects.get(pk=segment["block_id"], run=use.anchor.run)
assert block.block_key == "s1:r2"
assert block.text[segment["start"]:segment["end"]] == use.anchor.quote
print(uuid_for(use), uuid_for(use.acquisition), uuid_for(use.anchor))
""")
        return output.strip().splitlines()[-1]

    applied = {side: linked_use(side) for side in peers}
    assert applied["hub"] == applied["desk"], applied
    assert pair.cursors()[index] > before[index]
    links.synchronize(desk)
    assert {side: linked_use(side) for side in peers} == applied
    print("PASS upgrading the same profile resumes sync and preserves the accepted link", flush=True)


def main():
    if not __debug__:
        raise RuntimeError("Enable assertions for this integration test.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release_app", type=Path)
    parser.add_argument("--compare-release", type=Path, help="Run ordinary sync with a second extracted release")
    parser.add_argument("--fixture-pythonpath", type=Path, help="Optional site-packages with the repo test dependencies")
    parser.add_argument("--side", choices=("hub", "desk"), help="Run only this direction")
    args = parser.parse_args()
    app = args.release_app.resolve()
    release = subprocess.check_output(
        ["/usr/bin/plutil", "-extract", "CFBundleShortVersionString", "raw", "-o", "-",
         app / "Contents/Info.plist"], text=True,
    ).strip()
    comparison = args.compare_release.resolve() / "Contents/Resources" if args.compare_release else None
    for side in (args.side,) if args.side else ("hub", "desk"):
        with tempfile.TemporaryDirectory(prefix="cortex-mixed-", dir="/tmp") as profile:
            pair = Pair(app, release, Path(profile), side, comparison, args.fixture_pythonpath)
            try:
                pair.init()
                scenario(pair, side)
            except Exception:
                for log in sorted(pair.root.glob("*.log")):
                    tail = log.read_text()[-3500:].replace(pair.env["PGPASSWORD"], "[redacted]")
                    print(f"{log.name}:\n{tail}", flush=True)
                raise
            finally:
                pair.close()


if __name__ == "__main__":
    main()
