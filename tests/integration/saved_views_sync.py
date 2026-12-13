"""Two real copies sync saved evidence views over HTTP: a server (hub) and a desktop (spoke). Synthetic data only.

Runs inside the development app container (``saved-views-sync.sh``). It creates two throwaway databases and
vaults, starts each copy's own Django server on a loopback port, pairs the desktop with the server through the
real pairing screen endpoints, and drives both through their public APIs. Sync runs with the real client, push,
export and applier code (Settings → Sync → Sync now). Everything is removed at the end; the dev data is never used.

This proves the sync protocol between two independent copies. It is not a test of a real NAS and Mac pairing.
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import psycopg

BACKEND = Path("/app/apps/legal/backend")
WORK = Path("/tmp/svsync")
PASSWORD = "synthetic-sync-pass-2026"
HUB_PORT, DESK_PORT = 8611, 8612
HUB, DESK = f"http://127.0.0.1:{HUB_PORT}", f"http://127.0.0.1:{DESK_PORT}"
COPIES = {"hub": ("svsync_hub", HUB_PORT), "desk": ("svsync_desk", DESK_PORT)}
VIEWS = "/api/proceedings/C1/evidence-views"
CODING = "/api/proceedings/C1/evidence-coding"
results: list[tuple[str, bool, str]] = []


# --------------------------------------------------------------------------- the two copies


def env_for(name: str) -> dict:
    db, _ = COPIES[name]
    root = WORK / name
    return {**os.environ, "POSTGRES_DB": db, "DATA_DIR": str(root), "VAULT_DIR": str(root / "vault"),
            "BACKUP_DIR": str(root / "backups"), "AGENT_DATA_DIR": str(root / "agent"),
            "DEMO_USERNAME": "owner", "DEMO_PASSWORD": PASSWORD}


def admin_db():
    return psycopg.connect(host=os.environ["POSTGRES_HOST"], user=os.environ["POSTGRES_USER"],
                           password=os.environ.get("POSTGRES_PASSWORD", ""), dbname="postgres", autocommit=True)


def reset_databases(create: bool) -> None:
    with admin_db() as conn:
        for db, _ in COPIES.values():
            conn.execute(f'DROP DATABASE IF EXISTS "{db}" WITH (FORCE)')
            if create:
                conn.execute(f'CREATE DATABASE "{db}"')


def manage(name: str, *args: str, script: str | None = None) -> str:
    cmd = [sys.executable, "manage.py", *args]
    if script is not None:
        cmd += ["-c", script]
    done = subprocess.run(cmd, cwd=BACKEND, env=env_for(name), capture_output=True, text=True, timeout=900)
    if done.returncode:
        raise SystemExit(f"{name}: manage.py {' '.join(args)} failed\n{done.stdout[-2000:]}\n{done.stderr[-2000:]}")
    return done.stdout


servers: dict[str, subprocess.Popen] = {}


def start(name: str) -> None:
    _, port = COPIES[name]
    log = open(WORK / f"{name}.log", "a")  # noqa: SIM115 - closed with the process
    servers[name] = subprocess.Popen(
        [sys.executable, "manage.py", "runserver", f"127.0.0.1:{port}", "--noreload", "--nothreading"],
        cwd=BACKEND, env=env_for(name), stdout=log, stderr=log)
    for _ in range(120):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health/live", timeout=2)
            return
        except OSError:
            time.sleep(0.5)
    raise SystemExit(f"{name} did not start; see {WORK / (name + '.log')}")


def stop(name: str) -> None:
    proc = servers.pop(name, None)
    if proc is not None:
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=30)


# --------------------------------------------------------------------------- HTTP


class Client:
    def __init__(self, base: str):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def _csrf(self) -> str:
        return next((c.value for c in self.jar if c.name == "csrftoken"), "")

    def call(self, method: str, path: str, body=None) -> tuple[int, object]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method, headers={
            "Content-Type": "application/json", "Accept": "application/json", "X-CSRFToken": self._csrf(),
            "Referer": self.base + "/"})
        try:
            with self.opener.open(req, timeout=600) as res:
                raw = res.read()
                return res.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as err:
            raw = err.read()
            try:
                return err.code, json.loads(raw)
            except ValueError:
                return err.code, raw[:300]

    def ok(self, method: str, path: str, body=None, expect=(200, 201, 204)):
        status, out = self.call(method, path, body)
        if status not in expect:
            raise AssertionError(f"{method} {self.base}{path} -> {status}: {out}")
        return out

    def login(self, username: str) -> Client:
        self.call("GET", "/api/auth/session")
        self.ok("POST", "/api/auth/login", {"username": username, "password": PASSWORD})
        self.call("GET", "/api/auth/session")
        return self

    def views(self) -> dict[str, dict]:
        return {v["name"]: v for v in self.ok("GET", VIEWS)}

    def names(self) -> list[str]:
        """Every live view's name, duplicates included (``views`` keeps one per name)."""
        return [v["name"] for v in self.ok("GET", VIEWS)]

    def save(self, name: str, **definition) -> dict:
        return self.ok("POST", VIEWS, {"name": name, "definition": {"side": "all", **definition}})

    def rename(self, name: str, new: str) -> dict:
        v = self.views()[name]
        return self.ok("PATCH", f"{VIEWS}/{v['id']}", {"name": new, "revision": v["revision"]})

    def delete(self, name: str) -> None:
        self.ok("DELETE", f"{VIEWS}/{self.views()[name]['id']}")


def sync(desk: Client) -> dict:
    """Settings → Sync → Sync now on the desktop, until nothing is left."""
    total = {"pushed": 0, "applied": 0, "conflicts": 0, "status": "", "refused": []}
    for _ in range(10):
        body = desk.ok("POST", "/api/settings/sync/pull", {})
        result = body["result"]
        total["pushed"] += result.get("pushed", 0)
        total["applied"] += result.get("applied", 0)
        total["conflicts"] += len(result.get("conflicts") or [])
        total["refused"] += [e.get("detail", "") for e in result.get("push_errors") or []]
        total["status"] = result.get("status", "")
        total["detail"] = body["peer"].get("status_detail", "") if body.get("peer") else ""
        if not result.get("has_more"):
            break
    return total


def check(name: str, condition: bool, detail: str = "") -> None:
    results.append((name, bool(condition), detail))
    print(("PASS " if condition else "FAIL ") + name + (f" — {detail}" if detail and not condition else ""), flush=True)


# --------------------------------------------------------------------------- scenarios


def scenarios() -> None:
    hub, desk = Client(HUB).login("owner"), Client(DESK).login("desk-admin")
    colleague = Client(HUB).login("colleague")

    code = hub.ok("POST", "/api/settings/sync/pairing-codes", {"device_name": "Synthetic Mac", "trust_site": True})["code"]
    desk.ok("POST", "/api/settings/sync/pair", {"server_url": HUB, "pairing_code": code, "device_name": "Synthetic Mac"})
    first = sync(desk)
    check("pair and first sync", first["status"] == "synced", str(first))

    # Creating on either copy reaches the other; a desktop view becomes the paired server user's.
    hub.save("Hub letters", q="letter")
    desk.save("Mac photos", kind="image")
    sync(desk)
    check("server view reaches the desktop", "Hub letters" in desk.views())
    check("desktop view reaches the server as the paired user's", "Mac photos" in hub.views())
    check("another server user's view never reaches the desktop",
          colleague.save("Colleague only", q="private") and "Colleague only" not in (sync(desk), desk.views())[1])

    # Renaming and changing filters on either copy.
    desk.rename("Hub letters", "Letters (renamed on Mac)")
    hub.ok("PATCH", f"{VIEWS}/{hub.views()['Mac photos']['id']}",
           {"definition": {"side": "court", "kind": "image"}, "revision": hub.views()["Mac photos"]["revision"]})
    sync(desk)
    check("desktop rename reaches the server", "Letters (renamed on Mac)" in hub.views())
    check("server filter change reaches the desktop", desk.views()["Mac photos"]["definition"] == {"side": "court", "kind": "image"})

    # Deleting on either copy.
    hub.save("Delete on server", q="a")
    desk.save("Delete on Mac", q="b")
    sync(desk)
    hub.delete("Delete on server")
    desk.delete("Delete on Mac")
    sync(desk)
    check("server delete reaches the desktop", "Delete on server" not in desk.views())
    check("desktop delete reaches the server", "Delete on Mac" not in hub.views())

    # Offline: the server is away; the desktop keeps working and catches up when it returns.
    stop("hub")
    desk.save("Made offline", q="offline")
    desk.rename("Mac photos", "Photos (offline rename)")
    away = sync(desk)
    check("sync while the server is away says offline", away["status"] == "offline", str(away))
    start("hub")
    hub = Client(HUB).login("owner")
    back = sync(desk)
    names = hub.views()
    check("offline changes arrive when the server returns",
          back["status"] == "synced" and "Made offline" in names and "Photos (offline rename)" in names, str(back))

    # Two edits of one view: the server keeps its version and records a conflict to resolve.
    hub.rename("Made offline", "Server name")
    desk.rename("Made offline", "Mac name")
    clash = sync(desk)
    conflicts = hub.ok("GET", "/api/settings/sync/conflicts")["conflicts"]
    mine = [c for c in conflicts if c["model"] == "documents.SavedEvidenceView"]
    check("two edits become one conflict", clash["conflicts"] == 1 and len(mine) == 1, str(clash))
    check("the desktop shows the server's version until resolved", "Server name" in desk.views())
    hub.ok("POST", f"/api/settings/sync/conflicts/{mine[0]['id']}/resolve", {"choice": "apply_desktop"})
    sync(desk)
    check("choosing the desktop version reaches both", "Mac name" in hub.views() and "Mac name" in desk.views())

    # A deletion wins over a concurrent edit, in both directions, without a conflict.
    hub.save("Edit vs delete", q="e1")
    hub.save("Delete vs edit", q="e2")
    sync(desk)
    hub.rename("Edit vs delete", "Edited on server")
    desk.delete("Edit vs delete")
    desk.rename("Delete vs edit", "Edited on Mac")
    hub.delete("Delete vs edit")
    race = sync(desk)
    gone = [n for n in ("Edit vs delete", "Edited on server", "Delete vs edit", "Edited on Mac")
            if n in hub.views() or n in desk.views()]
    check("deleted views never come back after concurrent edits", race["conflicts"] == 0 and not gone, f"{race} {gone}")

    # The same view saved on both copies before syncing becomes one view in one sync. The server keeps its own id
    # (other desktops may hold it); the desktop takes the server's row when it pulls.
    hub.save("Same view", q="same")
    desk.save("Same view", q="same")
    once = sync(desk)
    same = {who: [n for n in c.names() if n.startswith("Same view")] for who, c in (("hub", hub), ("desk", desk))}
    again = sync(desk)
    same_after = {who: [n for n in c.names() if n.startswith("Same view")] for who, c in (("hub", hub), ("desk", desk))}
    check("the same view saved on both copies is one view after one sync",
          once["status"] == "synced" and not once["refused"] and once["conflicts"] == 0 and not again["refused"]
          and again["conflicts"] == 0
          and same == same_after == {"hub": ["Same view"], "desk": ["Same view"]}, f"{once} {again} {same} {same_after}")

    # Deleted on the Mac before its first sync: the server's copy of the same view is deleted too.
    hub.save("Twin deleted on Mac", q="twin")
    desk.save("Twin deleted on Mac", q="twin")
    desk.delete("Twin deleted on Mac")
    gone = sync(desk)
    sync(desk)
    check("the same view deleted on the Mac before syncing is deleted on both",
          gone["status"] == "synced" and gone["conflicts"] == 0
          and "Twin deleted on Mac" not in hub.names() + desk.names(), str(gone))

    # A browser's old views imported on both copies: once each, and the same view merges.
    browser = [{"name": "Imported emails", "filters": "view=all&kind=email"}]
    hub.ok("POST", f"{VIEWS}/import", {"views": browser})
    desk.ok("POST", f"{VIEWS}/import", {"views": browser})
    desk.ok("POST", f"{VIEWS}/import", {"views": browser})
    moved = sync(desk)
    sync(desk)
    check("imports from both copies give one view",
          moved["status"] == "synced" and not moved["refused"]
          and hub.names().count("Imported emails") == 1 and desk.names().count("Imported emails") == 1, str(moved))
    hub.delete("Imported emails")
    sync(desk)
    desk.ok("POST", f"{VIEWS}/import", {"views": browser})
    sync(desk)
    check("a deleted import is never imported again", "Imported emails" not in hub.views() | desk.views())

    # No loops: nothing moves when nothing changed.
    quiet = [sync(desk) for _ in range(3)][-1]
    check("a sync with no changes moves nothing", quiet["pushed"] == 0 and quiet["applied"] == 0, str(quiet))
    if os.environ.get("SVSYNC_DEBUG"):
        print(manage("desk", "shell", script=(
            "from caseorg_core.sync.models import SyncChange as C, SyncPeer as P;"
            "p=P.objects.get(); print('cursors', p.last_cursor, p.last_pushed_cursor);"
            "print([(c.seq, c.table_name, c.op) for c in C.objects.order_by('-seq')[:6]])")))
        print(manage("hub", "shell", script=(
            "from caseorg_core.sync.models import SyncChange as C;"
            "print([(c.seq, c.table_name, c.op, str(c.origin_replica)[-6:]) for c in C.objects.order_by('-seq')[:8]])")))

    # Bulk tags and relevance: the same tag typed on both copies while apart becomes one tag, one per item.
    # The server keeps its own tag (other desktops may hold its id): the first sync refuses the desktop's twin
    # and switches the desktop to the server's tag; the next sync finishes.
    on_desk = {r["label"] for r in desk.ok("GET", "/api/proceedings/C1/evidence")}
    shared = sorted(r["label"] for r in hub.ok("GET", "/api/proceedings/C1/evidence") if r["label"] in on_desk)[:2]
    hub.ok("POST", CODING, {"labels": shared, "add_tag": "Bulk sample"})
    desk.ok("POST", CODING, {"labels": shared[:1], "add_tag": "Bulk sample"})
    desk.ok("POST", CODING, {"labels": shared[:1], "relevance": "relevant"})
    first = sync(desk)
    merged = sync(desk)
    tags = {who: [t["name"] for t in c.ok("GET", "/api/tags")].count("Bulk sample") for who, c in (("hub", hub), ("desk", desk))}
    items = {who: c.ok("GET", CODING)["items"] for who, c in (("hub", hub), ("desk", desk))}
    check("the same bulk tag made on both copies is one tag on each",
          any("already has a tag with this name" in d for d in first["refused"])
          and merged["status"] == "synced" and tags == {"hub": 1, "desk": 1}, f"{first} {merged} {tags}")
    check("bulk tags and relevance reach both copies",
          all(items[w][label]["tags"].count("Bulk sample") == 1 for w in items for label in shared)
          and items["hub"][shared[0]]["relevance"] == "relevant", str({w: {l: items[w][l] for l in shared} for w in items}))
    desk.ok("POST", CODING, {"labels": shared, "remove_tag": "Bulk sample"})
    sync(desk)
    check("removing a tag on the desktop reaches the server",
          all("Bulk sample" not in hub.ok("GET", CODING)["items"][label]["tags"] for label in shared))

    # A group item sealed on the server is never named in the view on either copy.
    label = next(r["label"] for r in hub.ok("GET", "/api/proceedings/C1/evidence")
                 if r.get("version") and r["label"] in on_desk)
    hub.save("Group view", related=label)
    sync(desk)
    check("a group view syncs", desk.views()["Group view"]["definition"].get("related") == label)
    hub.ok("POST", "/api/restrictions", {"label": label, "category": "sealed"})
    sync(desk)
    for who, client in (("server", hub), ("desktop", desk)):
        group = client.views()["Group view"]
        check(f"a sealed group item is not named on the {who}",
              "related" not in group["definition"] and group["unavailable"] == ["related"], str(group))


def main() -> int:
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    reset_databases(create=True)
    try:
        for name in COPIES:
            manage(name, "migrate", "--noinput")
        manage("hub", "seed_demo")
        manage("hub", "shell", script=(
            "from django.contrib.auth import get_user_model as U;"
            f"U().objects.create_user('colleague', password='{PASSWORD}')"))
        manage("desk", "shell", script=(
            "from django.contrib.auth import get_user_model as U;"
            f"U().objects.create_superuser('desk-admin', password='{PASSWORD}')"))
        for name in COPIES:
            start(name)
        scenarios()
    finally:
        for name in list(servers):
            stop(name)
        if not os.environ.get("SVSYNC_KEEP"):
            reset_databases(create=False)
            shutil.rmtree(WORK, ignore_errors=True)
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)} of {len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
