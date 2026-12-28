"""Run inside a disposable development app with the repository mounted at /app.

    python -B /app/tests/integration/offline_multi_device_sync.py

One hub and two desktops (three Django servers, three synthetic PostgreSQL databases) work offline,
make competing evidence-link decisions and reconnect repeatedly in different orders. Reuses the HTTP
pairing harness in saved_views_sync.py and the review helpers in evidence_linking_sync.py. Grants,
cursors, imported records, conflicts and review decisions use the real services. Synthetic data only.
"""

import json
import os
import shutil
import socket
import tempfile
from pathlib import Path
from uuid import uuid4

import evidence_linking_sync as links
import saved_views_sync as lab

ROOT, PROPOSALS = links.ROOT, links.PROPOSALS
CONFLICTS = "/api/settings/sync/conflicts"
DESKS = ("deska", "deskb")
TARGETS = [f"P20{n:02d}" for n in range(1, 10)]
results = []


def check(name, condition, detail=""):
    results.append((name, bool(condition)))
    print(("PASS " if condition else "FAIL ") + name + (f" — {detail}" if detail and not condition else ""), flush=True)
    return bool(condition)


def sync(clients, name):
    result = lab.sync(clients[name])
    assert result["status"] == "synced" and not result["refused"], (name, result)
    return result


def candidates(client, target):
    return client.ok("POST", ROOT + "/intelligence/find-evidence", {
        "claim_local_id": "A1709", "proposition_local_id": target,
    })["candidates"]


def state(name, target):
    """Proposals, bases and uses for one target on one copy, by sync identity."""
    out = lab.manage(name, "shell", script=f"""import json
from caseorg_core.ai.models import Proposal
from caseorg_core.sync.identity import uuid_for
from caseorg_legal.analysis.models import LinkBasis
from caseorg_legal.arguments.models import EvidenceUse
from caseorg_legal.arguments.services import scoped_uses
bases = list(LinkBasis.objects.filter(proceeding__code="C1", proposition__local_id={target!r}))
uses = list(EvidenceUse.objects.filter(proceeding__code="C1", proposition__local_id={target!r}))
active = []
if bases:
    active = [str(uuid_for(u)) for u in scoped_uses(bases[0].proceeding, proposition=bases[0].proposition)]
print("STATE", json.dumps({{
    "proposals": sorted((b.proposal.status, str(uuid_for(b.proposal)), b.proposal.created_object_id,
                         getattr(b.proposal.reviewed_by, "username", None)) for b in bases),
    "uses": sorted((str(uuid_for(u)), u.direction, u.review_status, u.author.username,
                    u.anchor.quote.count("11:32")) for u in uses),
    "active": sorted(active),
}}))
""")
    return json.loads(out.rsplit("STATE ", 1)[1])


def no_partial_links(name):
    """Every accepted link review resolves to a complete use; every use has a basis and a decided review."""
    out = lab.manage(name, "shell", script="""from caseorg_core.ai.models import Proposal
from caseorg_core.sync.identity import pk_for_uuid
from caseorg_legal.analysis.models import LinkBasis
from caseorg_legal.arguments.models import EvidenceUse
problems = []
for basis in LinkBasis.objects.select_related("proposal"):
    p = basis.proposal
    if p.status == Proposal.Status.ACCEPTED:
        pk = pk_for_uuid(EvidenceUse, p.created_object_id)
        use = EvidenceUse.objects.filter(pk=pk).first() if pk else None
        if use is None or use.acquisition_id is None or use.anchor_id is None or use.proposition_id != basis.proposition_id:
            problems.append(("accepted without use", basis.pk))
for use in EvidenceUse.objects.filter(proposition__local_id__startswith="P20"):
    if not LinkBasis.objects.filter(proposition=use.proposition, proposal__status=Proposal.Status.ACCEPTED).exists() \\
            and use.review_status != EvidenceUse.ReviewStatus.CONFLICT:
        problems.append(("use without accepted review", use.pk))
print("PROBLEMS", problems)
""")
    return out.rsplit("PROBLEMS ", 1)[1].strip()


def accept(client, target, direction="context"):
    return links.accept(client, target, direction)


# --------------------------------------------------------------------------- scenarios


def independent_acceptance(c):
    """1. Both desktops find and accept the same link offline; reconnect A, B, A, B."""
    target = "P2001"
    for name in DESKS:
        assert links.find(c[name], target)["proposal_id"]
    pending = [state(name, target)["proposals"] for name in DESKS]
    check("1 offline discoveries share one proposal identity", pending[0][0][1] == pending[1][0][1], str(pending))
    accept(c["deska"], target)
    accept(c["deskb"], target)
    snapshots = []
    for name in ("deska", "deskb", "deska", "deskb"):
        sync(c, name)
        snapshots.append({copy: state(copy, target) for copy in c})
    final = snapshots[-1]
    uses = {copy: final[copy]["uses"] for copy in c}
    check("1 exactly one use per copy", all(len(u) == 1 for u in uses.values()), str(uses))
    check("1 one use identity on all three copies", len({u[0][0] for u in uses.values()}) == 1, str(uses))
    check("1 one proposal per copy, all accepted with the same result",
          all(len(final[k]["proposals"]) == 1 and final[k]["proposals"][0][0] == "accepted" for k in c)
          and len({tuple(final[k]["proposals"][0][1:3]) for k in c}) == 1, str(final))
    check("1 the hub keeps the first reconnecting desktop's reviewer",
          final["hub"]["proposals"][0][3] == "owner", str(final["hub"]))
    # Each desktop shows a pulled person as its own local account; the hub keeps the first author.
    check("1 the hub keeps the first reconnecting desktop's use author", uses["hub"][0][3] == "owner", str(uses))
    check("1 later reconnections change nothing", snapshots[1] == snapshots[2] == snapshots[3], str(snapshots))
    check("1 the hub counts one active use", len(final["hub"]["active"]) == 1, str(final["hub"]))


def opposite_decisions(c, target, first):
    """2. A accepts and B rejects the same proposal offline; reconnect in the given order."""
    for name in DESKS:
        assert links.find(c[name], target)["proposal_id"]
    accept(c["deska"], target, "supports")
    row = links.proposal(c["deskb"], target)
    c["deskb"].ok("POST", f"{PROPOSALS}/{row['id']}/reject", {})
    second = "deskb" if first == "deska" else "deska"
    outcome = []
    for name in (first, second, first, second):
        outcome.append(lab.sync(c[name]))
    tag = f"2 {target} ({first} first)"
    check(f"{tag} each reconnection completes", all(r["status"] == "synced" and not r["refused"] for r in outcome),
          str(outcome))
    pending = [x for x in c["hub"].ok("GET", CONFLICTS)["conflicts"] if x["model"] in (
        "ai.Proposal", "arguments.EvidenceUse")]
    check(f"{tag} the competing decision is a recorded conflict", sum(r["conflicts"] for r in outcome) >= 1
          and pending, str((outcome, pending)))
    hub_state = state("hub", target)
    kept = "accepted" if first == "deska" else "rejected"
    check(f"{tag} the hub keeps the first decision", hub_state["proposals"][0][0] == kept, str(hub_state))
    if kept == "accepted":
        check(f"{tag} the accepted review was not overwritten", len(hub_state["active"]) == 1, str(hub_state))
    else:
        check(f"{tag} no active use while rejected", hub_state["active"] == [], str(hub_state))
    views = {k: state(k, target) for k in c}
    check(f"{tag} every copy shows the hub's decision until resolved",
          all(v["proposals"][0][0] == kept for v in views.values())
          and all(len(v["active"]) == len(hub_state["active"]) for v in views.values()), str(views))
    for k in c:
        check(f"{tag} no partial link on {k}", no_partial_links(k) == "[]")
    return pending


def resolve_opposite(c, target, pending, choice):
    """2b. Explicit resolution on the hub, then both desktops reconnect.

    A completed review is never replaced one record at a time: ``apply_desktop`` must be refused for a
    protected review, and the hub's explicit decision is then ``keep_server``.
    """
    tag = f"2 {target} resolve {choice}"
    if choice == "apply_desktop":
        refused = [c["hub"].call("POST", f"{CONFLICTS}/{x['id']}/resolve", {"choice": choice}) for x in pending
                   if x["protected_review"] and not x.get("linked_review")]
        check(f"{tag} a single-record override of a completed review is refused",
              refused and all(status == 400 for status, _ in refused), str(refused))
        choice, tag = "keep_server", f"2 {target} resolve keep_server after refusal"
    responses = []
    for conflict in pending:
        body = {"choice": choice}
        if conflict.get("linked_review"):
            body["review_token"] = conflict["linked_review"]["token"]
        status, out = c["hub"].call("POST", f"{CONFLICTS}/{conflict['id']}/resolve", body)
        responses.append((conflict["model"], conflict["protected_review"], conflict["withheld"], status, out))
        if status == 200:
            break
    print(tag, "responses", responses, flush=True)
    resolved = any(r[3] == 200 for r in responses)
    if not check(f"{tag} the hub accepts an explicit decision", resolved, str(responses)):
        return responses
    left = [x for x in c["hub"].ok("GET", CONFLICTS)["conflicts"] if x["id"] in {y["id"] for y in pending}]
    check(f"{tag} no conflict for this review is left pending", not left, str(left))
    for name in (*DESKS, *DESKS):
        sync(c, name)
    views = {k: state(k, target) for k in c}
    check(f"{tag} all copies converge", len({json.dumps(v["proposals"][0][:3]) for v in views.values()}) == 1
          and len({len(v["active"]) for v in views.values()}) == 1, str(views))
    for k in c:
        check(f"{tag} no partial link on {k}", no_partial_links(k) == "[]")
    return responses


INTERRUPTED = r"""
from unittest.mock import patch
from caseorg_core.sync import applier, client
from caseorg_core.sync.models import SyncPeer
from caseorg_core.sync.transport import HttpTransport, Offline
from django.contrib.auth import get_user_model

class Flaky(HttpTransport):
    pushes = pulls = 0
    def request_json(self, method, url, **kwargs):
        if method == "POST" and url.endswith("/push"):
            Flaky.pushes += 1
            answer = super().request_json(method, url, **kwargs)
            if Flaky.pushes == LOSE_PUSH:
                raise Offline("Synthetic loss of a committed push reply")
            return answer
        if method == "GET" and "/changes" in url:
            Flaky.pulls += 1
            answer = super().request_json(method, url, **kwargs)
            if Flaky.pulls == LOSE_PULL:
                raise Offline("Synthetic loss of a pull reply")
            return answer
        return super().request_json(method, url, **kwargs)

real = applier.apply_batch
calls = []
def half_then_crash(changes, **kwargs):
    calls.append(len(changes))
    if len(calls) == CRASH_PAGE and len(changes) > 1:
        real(changes[: len(changes) // 2], **kwargs)
        raise RuntimeError("Synthetic crash in the middle of a page")
    return real(changes, **kwargs)

actor = get_user_model().objects.get(username=ACTOR)
peer = SyncPeer.objects.get(pk=1)
before = (peer.last_pushed_cursor, peer.last_cursor)
outcomes = []
with patch.object(applier, "apply_batch", half_then_crash):
    for _ in range(6):
        result = client.sync_once(user=actor, transport=Flaky(), max_batches=2)
        outcomes.append((result["status"], result.get("pushed"), result.get("applied"), len(result.get("errors") or []),
                         len(result.get("push_errors") or []), result.get("has_more")))
        if result["status"] == "synced" and not result.get("has_more"):
            break
peer.refresh_from_db()
print("OUTCOMES", outcomes, before, (peer.last_pushed_cursor, peer.last_cursor))
"""

MAKE_TASKS = """from django.contrib.auth import get_user_model
from caseorg_core.cases.models import Proceeding
from caseorg_core.tasks.models import Task
user = get_user_model().objects.get(username=ACTOR)
case = Proceeding.objects.get(code="C1")
Task.objects.bulk_create([Task(proceeding=case, title=f"{PREFIX} offline {n:04d}", created_by=user) for n in range(COUNT)])
"""

COUNT_TASKS = """from caseorg_core.tasks.models import Task
from django.db.models import Count
dupes = Task.objects.filter(title__contains=" offline ").values("title").annotate(n=Count("id")).filter(n__gt=1).count()
print("TASKS", Task.objects.filter(title__contains=" offline ").count(), dupes)
"""


def bulk_offline(c, actors):
    """3. 600+ offline rows per desktop, with an evidence link among them, over interrupted reconnections."""
    for name, (actor, prefix, target) in actors.items():
        lab.manage(name, "shell", script=f"ACTOR, PREFIX, COUNT = {actor!r}, {prefix!r}, 330\n" + MAKE_TASKS)
        assert links.find(c[name], target)["proposal_id"]
        accept(c[name], target)
        lab.manage(name, "shell", script=f"ACTOR, PREFIX, COUNT = {actor!r}, '{prefix}-late', 310\n" + MAKE_TASKS)
    plan = [("deska", 2, 0, 2), ("deskb", 3, 2, 1), ("deska", 0, 3, 2), ("deskb", 1, 0, 3), ("deska", 0, 0, 0),
            ("deskb", 0, 0, 0)]
    for name, lose_push, lose_pull, crash_page in plan:
        actor = actors[name][0]
        out = lab.manage(name, "shell", script=f"ACTOR, LOSE_PUSH, LOSE_PULL, CRASH_PAGE = {actor!r}, {lose_push}, "
                         f"{lose_pull}, {crash_page}\n" + INTERRUPTED)
        print(name, out.rsplit("OUTCOMES ", 1)[1].strip(), flush=True)
        for k in c:
            problems = no_partial_links(k)
            if problems != "[]":
                check(f"3 no partial link on {k} after interrupted {name} sync", False, problems)
    for name in (*DESKS, *DESKS):
        sync(c, name)
    counts = {k: lab.manage(k, "shell", script=COUNT_TASKS).rsplit("TASKS ", 1)[1].split() for k in c}
    check("3 every offline row reaches every copy exactly once", all(v == ["1280", "0"] for v in counts.values()),
          str(counts))
    for k in c:
        check(f"3 no partial link on {k}", no_partial_links(k) == "[]")
    for _, _, target in actors.values():
        views = {k: state(k, target) for k in c}
        check(f"3 {target} converges to one accepted use",
              all(len(v["uses"]) == 1 and len(v["active"]) == 1 for v in views.values())
              and len({v["uses"][0][0] for v in views.values()}) == 1, str(views))


def offline_across_target_change(c):
    """4. Desktop A is offline while the hub edits one target and deletes another."""
    edited, deleted = "P2006", "P2007"
    for target in (edited, deleted):
        assert links.find(c["deska"], target)["proposal_id"]
    accept(c["deska"], edited)
    accept(c["deska"], deleted)
    out = lab.manage("hub", "shell", script=f"""from caseorg_legal.analysis.models import FactualProposition
p = FactualProposition.objects.get(proceeding__code="C1", local_id={edited!r})
p.text = p.text + " (amended on the server)"
p.save()
gone = FactualProposition.objects.get(proceeding__code="C1", local_id={deleted!r})
gone.delete()
print("HUB", FactualProposition.objects.filter(local_id={deleted!r}).exists())
""")
    assert out.strip().endswith("HUB False"), out
    outcome = []
    for _ in range(3):  # A reconnects repeatedly
        body = c["deska"].ok("POST", "/api/settings/sync/pull", {})["result"]
        outcome.append({k: body.get(k) for k in (
            "status", "pushed", "applied", "conflicts", "errors", "push_errors", "integrity_alarms",
            "push_integrity_alarms")})
    print("4 reconnections", outcome, flush=True)
    check("4 every reconnection completes without errors", all(
        r["status"] == "synced" and not any(r[k] for k in ("errors", "push_errors", "integrity_alarms",
                                                             "push_integrity_alarms")) for r in outcome),
          str(outcome))
    sync(c, "deskb")
    out = lab.manage("hub", "shell", script="""from caseorg_core.ai.models import Proposal
from caseorg_core.sync.models import SyncConflict
from caseorg_legal.analysis.models import LinkBasis
orphans = Proposal.objects.filter(kind=Proposal.Kind.EVIDENCE_USE, payload__link_basis=1).exclude(
    pk__in=LinkBasis.objects.values("proposal_id"))
pending = SyncConflict.objects.filter(status="pending", model_label__in=(
    "ai.Proposal", "analysis.LinkBasis", "arguments.EvidenceUse"))
print("HUBSTATE", list(orphans.values_list("status", flat=True)), pending.count(),
      pending.values("row_uuid").distinct().count())
""").rsplit("HUBSTATE ", 1)[1]
    print("4 hub", out, flush=True)
    orphans, pending, distinct = out.rsplit("] ", 1)[0] + "]", *out.rsplit("] ", 1)[1].split()
    check("4 the hub holds no link review without its basis", orphans == "[]", out)
    check("4 each refused review row is one pending conflict on the hub (3 rows x 2 targets)",
          pending == distinct == "6", out)
    for name in ("hub", "deskb"):
        views = {target: state(name, target) for target in (edited, deleted)}
        check(f"4 {name} holds no review of the changed or deleted target",
              all(not v["proposals"] and not v["uses"] for v in views.values()), str(views))
    deferred = lab.manage("deska", "shell", script=f"""from caseorg_core.sync.models import SyncConflict
from caseorg_legal.analysis.models import FactualProposition
c = SyncConflict.objects.filter(device=None, op="D", status="pending")
print("DEFERRED", c.count(), sorted(c.first().changed_fields) if c.exists() else None,
      FactualProposition.objects.filter(proceeding__code="C1", local_id={deleted!r}).exists())
""").rsplit("DEFERRED ", 1)[1].strip()
    check("4 desktop A keeps its offline review and records the server delete as a local conflict",
          deferred.startswith("1 ") and deferred.endswith("True") and "arguments.EvidenceUse" in deferred, deferred)
    for k in c:
        check(f"4 no partial link on {k}", no_partial_links(k) == "[]")

    # The user of desktop A removes the offline review of the deleted target; the next pull applies the delete.
    lab.manage("deska", "shell", script=f"""from caseorg_core.ai.models import Proposal
from caseorg_legal.analysis.models import LinkBasis
from caseorg_legal.arguments.models import EvidenceUse
EvidenceUse.objects.filter(proposition__local_id={deleted!r}).delete()
basis = LinkBasis.objects.get(proposition__local_id={deleted!r})
proposal = basis.proposal
basis.delete()
proposal.delete()
""")
    after = [lab.sync(c["deska"]) for _ in range(2)]
    gone = lab.manage("deska", "shell", script=f"""from caseorg_core.sync.models import SyncConflict
from caseorg_legal.analysis.models import FactualProposition
print("AFTER", FactualProposition.objects.filter(proceeding__code="C1", local_id={deleted!r}).exists(),
      SyncConflict.objects.filter(device=None, op="D", status="pending").count())
""").rsplit("AFTER ", 1)[1].split()
    check("4 the deferred delete applies on a later pull", gone == ["False", "0"]
          and all(r["status"] == "synced" for r in after), str((gone, after)))
    check("4 desktop A keeps its edited-target review only locally, held in the hub conflicts",
          len(state("deska", edited)["uses"]) == 1 and not state("hub", edited)["uses"])


def duplicate_evidence(c):
    """5. The same evidence file is imported on both desktops offline."""
    target = "P2008"
    before = candidates(c["hub"], "P2001")
    import_script = """import hashlib, io
from django.contrib.auth import get_user_model
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.intake import import_file
from caseorg_legal.analysis.test_evidence_matching import FIXTURES
from caseorg_core.extraction.tests import process
data = (FIXTURES / "ledger.csv").read_bytes()
result = import_file(user=get_user_model().objects.get(username=ACTOR), stream=io.BytesIO(data),
                     filename=NAME, proceeding=Proceeding.objects.get(code="C1"),
                     request_id=hashlib.sha256(NAME.encode()).hexdigest()[:40], synthetic=True)
print("IMPORTED", result.version.evidence_item.label, process(result.version).status, result.duplicate_of)
"""
    imported = {}
    for name, actor in (("deska", "deska-admin"), ("deskb", "deskb-admin")):
        out = lab.manage(name, "shell", script=f"ACTOR, NAME = {actor!r}, 'ledger-{name}.csv'\n" + import_script)
        print(name, out.strip().splitlines()[-1], flush=True)
        imported[name] = out.rsplit("IMPORTED ", 1)[1].split()[0]
    for name in (*DESKS, *DESKS):
        sync(c, name)
    after = candidates(c["hub"], "P2001")
    original = [x for x in after if x["label"] == before[0]["label"]]
    extra = sorted((x["label"], x["status"], bool(x["proposal_id"])) for x in after if x not in original)
    print("5 candidates before", [(x["label"], x["status"], x["proposal_id"]) for x in before],
          "after", [(x["label"], x["status"], x["proposal_id"]) for x in after], flush=True)
    check("5 the accepted link keeps its candidate, proposal and status",
          len(original) == 1 and original[0]["proposal_id"] == before[0]["proposal_id"]
          and original[0]["status"] == before[0]["status"], str(after))
    check("5 duplicate copies never raise a candidate's status",
          all(x["status"] in (before[0]["status"], "ambiguous") for x in after), str(after))
    # Intake keeps each import as its own evidence item with its own provenance; matching offers the shared
    # passage once and names the other items that received the same file.
    check("5 identical bytes imported on two desktops are one candidate", not extra, str(extra))
    check("5 the candidate lists the other items that received the same file",
          len(original) == 1 and set(original[0].get("also_received_as", [])) == set(imported.values()), str(after))
    for name, label in imported.items():
        detail = c["hub"].ok("GET", f"/api/proceedings/C1/evidence/{label}")
        check(f"5 {label} from {name} shows the item holding the same file", before[0]["label"] in detail[
            "duplicate_of"], str(detail.get("duplicate_of")))
    for k in c:
        check(f"5 still one use for P2001 on {k}", len(state(k, "P2001")["uses"]) == 1)
        out = lab.manage(k, "shell", script="""from caseorg_core.documents.models import Blob
from django.db.models import Count
print("BLOBS", Blob.objects.values("sha256").annotate(n=Count("id")).filter(n__gt=1).count())
""").rsplit("BLOBS ", 1)[1].strip()
        check(f"5 one stored file per content on {k}", out == "0", out)

    # Both desktops accept the same copy of the same passage for a fresh target offline.
    label = before[0]["label"]
    for name in DESKS:
        rows = candidates(c[name], target)
        check(f"5 {name} offers the same passage once for a fresh target",
              not [x for x in rows if x["label"] in imported.values()], str(rows))
        row = next(x for x in rows if x["label"] == label and x["proposal_id"])
        c[name].ok("POST", f"{PROPOSALS}/{row['proposal_id']}/accept", {"payload": {"role": "context"}})
    for name in (*DESKS, *DESKS):
        sync(c, name)
    views = {k: state(k, target) for k in c}
    accepted = {k: [p for p in v["proposals"] if p[0] == "accepted"] for k, v in views.items()}
    check("5 the same passage accepted on both desktops is one use with one identity everywhere",
          all(len(v["uses"]) == 1 and len(accepted[k]) == 1 for k, v in views.items())
          and len({v["uses"][0][0] for v in views.values()}) == 1, str(views))


# --------------------------------------------------------------------------- setup


def main():
    if not __debug__:
        raise RuntimeError("Enable assertions for this integration test.")
    lab.COPIES = {"hub": ("", 0), "deska": ("", 0), "deskb": ("", 0)}
    probes = {}
    for name in lab.COPIES:
        probes[name] = socket.socket()
        probes[name].bind(("127.0.0.1", 0))
    for name, probe in probes.items():
        lab.COPIES[name] = "", probe.getsockname()[1]
        probe.close()
    lab.HUB = f"http://127.0.0.1:{lab.COPIES['hub'][1]}"
    suffix = uuid4().hex
    lab.WORK = Path(tempfile.mkdtemp(prefix="test_multi_"))
    created = []
    try:
        with lab.admin_db() as conn:
            for name, (_, port) in list(lab.COPIES.items()):
                db = f"test_multi_{name}_{suffix}"
                conn.execute(f'CREATE DATABASE "{db}"')
                created.append(db)
                lab.COPIES[name] = db, port
        for name in lab.COPIES:
            lab.manage(name, "migrate", "--noinput")
        lab.manage("hub", "seed_demo", "--no-files")
        for offset, name in ((9000, "deska"), (18000, "deskb")):
            lab.manage(name, "shell", script=f'''
from django.contrib.auth import get_user_model
from django.db import connection
get_user_model().objects.create_superuser("{name}-admin", password="{lab.PASSWORD}")
with connection.cursor() as cursor:
    for table in ("documents_acquisition", "citations_anchor", "arguments_evidenceuse", "tasks_task",
                  "analysis_factualproposition", "ai_proposal", "documents_documentversion", "analysis_linkbasis"):
        cursor.execute("SELECT setval(pg_get_serial_sequence(%s, 'id'), {offset})", [table])
''')
        lab.manage("hub", "shell", script=Path("/app/tests/acceptance/seed-evidence-linking.py").read_text())
        lab.manage("hub", "shell", script=f"""from django.contrib.auth import get_user_model
from caseorg_legal.analysis.models import ElementProposition, FactualProposition
get_user_model().objects.create_superuser("partner", password="{lab.PASSWORD}")
original = FactualProposition.objects.get(proceeding__code="C1", local_id="P1709")
link = ElementProposition.objects.get(proposition=original, claim__local_id="A1709")
for local_id in {TARGETS!r}:
    proposition = FactualProposition.objects.create(
        proceeding=original.proceeding, local_id=local_id, text=original.text,
        original_text=original.original_text, paragraph=original.paragraph, created_by=original.created_by,
    )
    ElementProposition.objects.create(claim=link.claim, proposition=proposition, created_by=original.created_by)
""")
        for name in lab.COPIES:
            lab.start(name)
        c = {"hub": lab.Client(lab.HUB).login("owner")}
        for name, pairer in (("deska", "owner"), ("deskb", "partner")):
            c[name] = lab.Client(f"http://127.0.0.1:{lab.COPIES[name][1]}").login(f"{name}-admin")
            hub_user = c["hub"] if pairer == "owner" else lab.Client(lab.HUB).login(pairer)
            code = hub_user.ok("POST", "/api/settings/sync/pairing-codes", {
                "device_name": f"Synthetic {name}", "trust_site": True})["code"]
            c[name].ok("POST", "/api/settings/sync/pair", {
                "server_url": lab.HUB, "pairing_code": code, "device_name": f"Synthetic {name}"})
            sync(c, name)

        only = set(os.environ.get("MULTI_SYNC_ONLY", "1,2,3,4,5").split(","))
        if "1" in only or "5" in only:
            independent_acceptance(c)
        if "2" in only:
            for target, first, choice in (("P2002", "deska", "keep_server"), ("P2003", "deskb", "apply_desktop")):
                pending = opposite_decisions(c, target, first)
                if pending:
                    resolve_opposite(c, target, pending, choice)
        if "3" in only:
            bulk_offline(c, {"deska": ("deska-admin", "A", "P2004"), "deskb": ("deskb-admin", "B", "P2005")})
        if "4" in only:
            offline_across_target_change(c)
        if "5" in only:
            duplicate_evidence(c)
    finally:
        for name in list(lab.servers):
            lab.stop(name)
        with lab.admin_db() as conn:
            for db in created:
                conn.execute(f'DROP DATABASE "{db}" WITH (FORCE)')
        shutil.rmtree(lab.WORK)
    failed = [name for name, ok in results if not ok]
    print(f"{len(results) - len(failed)} passed, {len(failed)} failed", flush=True)
    for name in failed:
        print("FAILED", name, flush=True)
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
