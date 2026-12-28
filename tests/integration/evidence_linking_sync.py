"""Run inside a disposable development app with the repository mounted at /app.

    python -B /app/tests/integration/evidence_linking_sync.py

Reuse the saved views HTTP pairing harness. Emulate an older client's
capabilities and a lost push acknowledgement. Grants, requests, cursors,
imported records and review decisions use the real services.
"""

import os
import shutil
import socket
import tempfile
from pathlib import Path
from uuid import uuid4

import saved_views_sync as lab

ROOT = "/api/proceedings/C1"
PROPOSALS = ROOT + "/ai/proposals"


def synchronize(desk):
    result = lab.sync(desk)
    assert result["status"] == "synced" and not result["conflicts"] and not result["refused"], result
    return result


def find(client, proposition_local_id):
    result = client.ok("POST", ROOT + "/intelligence/find-evidence", {
        "claim_local_id": "A1709", "proposition_local_id": proposition_local_id,
    })
    candidate, = result["candidates"]
    assert "11:32" in candidate["quote"]
    return candidate


def proposal(client, proposition_local_id):
    rows = client.ok("GET", PROPOSALS)["proposals"]
    matching = [row for row in rows if row["payload"].get("proposition_local_id") == proposition_local_id]
    assert len(matching) == 1, matching
    return matching[0]


def accept(client, proposition_local_id, direction):
    row = proposal(client, proposition_local_id)
    assert row["status"] == "pending", row
    url = f"{PROPOSALS}/{row['id']}/accept"
    client.ok("POST", url, {"payload": {"role": direction}})
    assert client.call("POST", url, {})[0] == 409
    accepted = proposal(client, proposition_local_id)
    assert accepted["status"] == "accepted" and accepted["created_object_id"], accepted
    return accepted["created_object_id"]


def verify_results(hub, desk, proposition_local_id, direction, *, legacy=False, historical=False):
    results = []
    for name, client in (("hub", hub), ("desk", desk)):
        row = proposal(client, proposition_local_id)
        assert row["status"] == "accepted", row
        assert row["created_object_type"] == "arguments.EvidenceUse", row
        assert row["payload"]["role"] == row["created_summary"]["direction"] == direction, row
        result_id = int(row["created_object_id"])
        result = lab.manage(name, "shell", script=f"""from caseorg_core.sync.identity import pk_for_uuid
from caseorg_legal.analysis.models import LinkBasis
from caseorg_legal.arguments.models import EvidenceUse
basis = LinkBasis.objects.get(proceeding__code="C1", proposition__local_id={proposition_local_id!r})
use = EvidenceUse.objects.get(proposition=basis.proposition)
assert basis.proposal_id == {int(row["id"])}
assert use.pk == {result_id} == pk_for_uuid(EvidenceUse, basis.proposal.created_object_id)
assert use.acquisition == basis.acquisition
if {historical!r}:
    from caseorg_legal.analysis.services.link_reconciliation import same_passage
    from caseorg_core.sync.identity import uuid_for
    assert uuid_for(use).version == 7 and same_passage(use.anchor_id, basis.anchor_id)
else:
    assert use.anchor == basis.anchor
assert use.direction == {direction!r}
assert "11:32" in use.anchor.quote
print(basis.proposal.created_object_id)
""")
        results.append((result_id, result.strip().splitlines()[-1]))
    (hub_id, hub_uuid), (desk_id, desk_uuid) = results
    assert hub_id != desk_id and (hub_uuid != desk_uuid) == legacy, results
    return results


def review_pair(hub, desk):
    proposition_id = "P1709"
    original = find(hub, proposition_id)
    assert original["proposal_id"]
    print("first sync", synchronize(desk), flush=True)
    source, remote = proposal(hub, proposition_id), proposal(desk, proposition_id)
    for field in ("acquisition_id", "proposition_id", "anchor_id"):
        assert source["payload"][field] != remote["payload"][field], field
    assert source["citations"][0]["quote"] == remote["citations"][0]["quote"]
    print("PASS pending review resolves with different local IDs", flush=True)

    hub_use_id = accept(hub, proposition_id, "context")
    desk_use_id = accept(desk, proposition_id, "context")
    assert hub_use_id != desk_use_id, (hub_use_id, desk_use_id)
    print("PASS both copies accepted independently with different local use IDs", flush=True)

    print("concurrent acceptance sync", synchronize(desk), flush=True)
    synchronized_results = verify_results(hub, desk, proposition_id, "context")
    assert find(hub, proposition_id)["proposal_id"] == original["proposal_id"]
    print("subsequent sync", synchronize(desk), flush=True)
    assert verify_results(hub, desk, proposition_id, "context") == synchronized_results
    print("PASS one accepted use resolves on each copy after repeated sync", flush=True)


def check_one_sided_acceptance(hub, desk):
    proposition_id = "P1711"
    assert find(hub, proposition_id)["proposal_id"]
    synchronize(desk)
    accept(desk, proposition_id, "context")
    assert proposal(hub, proposition_id)["status"] == "pending"
    synchronize(desk)
    verify_results(hub, desk, proposition_id, "context")
    print("PASS desktop-only acceptance resolves on both copies", flush=True)


def replay_unacknowledged_push():
    lab.manage("desk", "shell", script="""from caseorg_core.sync.client import push_once
from caseorg_core.sync.models import SyncPeer
from caseorg_core.sync.transport import HttpTransport, Offline
from django.contrib.auth import get_user_model


class LostAcknowledgement(HttpTransport):
    sent = None
    replayed = False

    def request_json(self, method, url, **kwargs):
        status, body = super().request_json(method, url, **kwargs)
        if method == "POST" and url.endswith("/push"):
            assert status == 200 and not any(body.get(key) for key in (
                "conflicts", "errors", "integrity_alarms",
            )), (status, body)
            if self.sent is None:
                self.sent = kwargs["body"]
                assert any(change["model"] == "ai.Proposal" for change in self.sent["changes"])
                raise Offline("Synthetic loss of the successful push response")
            if not self.replayed:
                assert kwargs["body"] == self.sent
                self.replayed = True
        return status, body


actor = get_user_model().objects.get(username="desk-admin")
transport = LostAcknowledgement()
before = SyncPeer.objects.get(pk=1).last_pushed_cursor
result = push_once(user=actor, transport=transport)
assert result["status"] == "offline" and transport.sent, result
assert SyncPeer.objects.get(pk=1).last_pushed_cursor == before
result = push_once(user=actor, transport=transport)
assert result["status"] == "synced" and transport.replayed and not result["conflicts"], result
assert SyncPeer.objects.get(pk=1).last_pushed_cursor > before
""")


def check_independent_proposals(hub, desk):
    copies = (("hub", hub), ("desk", desk))
    synchronize(desk)
    for target in ("P1714", "P1715", "P1716"):
        local_ids = []
        for _, client in copies:
            candidate = find(client, target)
            row = proposal(client, target)
            assert row["status"] == "pending" and candidate["proposal_id"] == row["id"], (candidate, row)
            local_ids.append(row["id"])
        assert local_ids[0] != local_ids[1], local_ids
        if target == "P1714":
            hub_identity, desk_identity = [pending_identity(name, client, target) for name, client in copies]
            assert hub_identity[2] != desk_identity[2], (hub_identity, desk_identity)

        if target == "P1715":
            accept(desk, target, "context")
            assert proposal(hub, target)["status"] == "pending"
        if target == "P1716":
            accept(hub, target, "context")
            accept(desk, target, "context")

        if target == "P1714":
            replay_unacknowledged_push()
        results = []
        for _ in range(2):
            synchronize(desk)
            if target == "P1714":
                results.append([pending_identity(name, client, target)[:2] for name, client in copies])
                assert results[-1][0] == results[-1][1], results
            else:
                results.append(verify_results(hub, desk, target, "context"))
        assert results[0] == results[1], results
    print("PASS independently generated proposals converge through replay and independent review", flush=True)


def pending_identity(name, client, target):
    row = proposal(client, target)
    assert row["status"] == "pending" and not row["created_object_id"], row
    return lab.manage(name, "shell", script=f"""from caseorg_core.sync.identity import uuid_for
from caseorg_legal.analysis.models import LinkBasis
from caseorg_legal.arguments.models import EvidenceUse
basis = LinkBasis.objects.get(proceeding__code="C1", proposition__local_id={target!r})
assert basis.proposal_id == {int(row["id"])}
assert basis.proposal.status == "pending"
assert not EvidenceUse.objects.filter(proposition=basis.proposition).exists()
print(uuid_for(basis.proposal), uuid_for(basis), uuid_for(basis.anchor))
""").strip().splitlines()[-1].split()


def check_legacy(hub, desk, target="P1717", *, historical=False):
    # Exercise the pre-deterministic insert path without editing identities or stored events.
    lab.manage("desk", "shell", script=f"""from unittest.mock import patch
from django.db import connection
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from caseorg_legal.arguments import evidence_link_proposals as reviews

client = APIClient(HTTP_HOST="127.0.0.1")
client.force_authenticate(get_user_model().objects.get(username="desk-admin"))
with connection.cursor() as cur:
    cur.execute("SELECT caseorg_uuid_v7(), caseorg_uuid_v7()")
    old_ids = cur.fetchone()
with patch.object(reviews, "evidence_link_uuids", return_value=old_ids):
    result = client.post("/api/proceedings/C1/intelligence/find-evidence",
        {{"claim_local_id":"A1709", "proposition_local_id":{target!r}}}, format="json")
    assert result.status_code == 200, result.content
    assert result.json()["candidates"][0]["proposal_id"]
""")
    assert find(hub, target)["proposal_id"]
    copies = (("hub", hub), ("desk", desk))
    before = [pending_identity(name, client, target) for name, client in copies]
    assert before[0][0] != before[1][0] and before[0][1] != before[1][1]
    synchronize(desk)
    assert before == [pending_identity(name, client, target) for name, client in copies]
    if historical:
        # Simulate the pre-deterministic acceptance path. Keep the resulting random
        # identity even though the independently selected proposals have different IDs.
        lab.manage("desk", "shell", script=f"""from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.db import connection
from caseorg_core.ai.services.proposals import accept_proposal
from caseorg_legal.analysis.models import LinkBasis
from caseorg_legal.arguments import evidence_link_proposals as reviews

proposal = LinkBasis.objects.get(proceeding__code="C1", proposition__local_id={target!r}).proposal
with connection.cursor() as cur:
    cur.execute("SELECT caseorg_uuid_v7()")
    historical_uid = cur.fetchone()[0]
with patch.object(reviews, "review_use_uuid", return_value=historical_uid):
    reviewed, _ = accept_proposal(proposal, get_user_model().objects.get(username="desk-admin"),
                                  edited_payload={{"role": "context"}})
assert reviewed.created_object_id == str(historical_uid)
""")
    else:
        accept(desk, target, "context")
    synchronize(desk)
    first = verify_results(hub, desk, target, "context", legacy=not historical, historical=historical)
    synchronize(desk)
    assert verify_results(hub, desk, target, "context", legacy=not historical, historical=historical) == first
    print("PASS", target, "legacy selection keeps both historical identities and resolves the result", flush=True)


def check_conflicting_directions(hub, desk):
    proposition_id = "P1712"
    assert find(hub, proposition_id)["proposal_id"]
    synchronize(desk)
    hub_use_id = accept(hub, proposition_id, "supports")
    desk_use_id = accept(desk, proposition_id, "contradicts")
    assert hub_use_id != desk_use_id, (hub_use_id, desk_use_id)
    result = lab.sync(desk)
    assert result["status"] == "synced" and result["conflicts"] and not result["refused"], result
    conflicts_url = "/api/settings/sync/conflicts"
    conflicts = hub.ok("GET", conflicts_url)["conflicts"]
    pair = {}
    for model in ("arguments.EvidenceUse", "ai.Proposal"):
        conflict = next(c for c in conflicts if c["model"] == model)
        assert conflict["protected_review"] and not conflict["withheld"], conflict
        pair[conflict["id"]] = conflict
        url = f"{conflicts_url}/{conflict['id']}/resolve"
        assert hub.call("POST", url, {"choice": "apply_desktop"})[0] == 400
        assert hub.call("POST", url, {"choice": "keep_server"})[0] == 400
    verify_results(hub, desk, proposition_id, "supports")

    for conflict in pair.values():
        review = conflict["linked_review"]
        assert set(review["ids"]) == pair.keys() and review["token"], review
        assert review["server"] and review["desktop"] and review["server"] != review["desktop"], review
    primary = pair[review["ids"][0]]
    token = primary["linked_review"]["token"]
    resolved = hub.ok("POST", f"{conflicts_url}/{primary['id']}/resolve", {
        "choice": "apply_desktop",
        "review_token": token,
    })
    assert resolved["status"] == "apply_desktop", resolved
    pending = hub.ok("GET", conflicts_url)["conflicts"]
    assert pair.keys().isdisjoint(c["id"] for c in pending), pending
    for _ in range(2):
        synchronize(desk)
        verify_results(hub, desk, proposition_id, "contradicts")
    print("PASS conflicting directions resolve the linked pair and converge after sync", flush=True)


def check_opposite_decisions(hub, desk):
    target = "P1713"
    assert find(hub, target)["proposal_id"]
    synchronize(desk)
    pending = proposal(hub, target)
    hub.ok("POST", f"{PROPOSALS}/{pending['id']}/reject", {})
    accept(desk, target, "supports")
    result = lab.sync(desk)
    assert result["status"] == "synced" and result["conflicts"] == 1 and not result["refused"], result
    synchronize(desk)
    for name, client in (("hub", hub), ("desk", desk)):
        assert proposal(client, target)["status"] == "rejected"
        lab.manage(name, "shell", script=f"""from caseorg_legal.arguments.services import scoped_uses
from caseorg_legal.arguments.models import EvidenceUse
from caseorg_legal.analysis.models import LinkBasis
basis = LinkBasis.objects.get(proposition__local_id="P1713")
assert not scoped_uses(basis.proceeding, proposition=basis.proposition).exists()
uses = EvidenceUse.objects.filter(proposition=basis.proposition)
assert list(uses.values_list("review_status", flat=True)) == {["conflict"] if name == "desk" else []}
""")
    print("PASS hub rejection keeps the desktop acceptance out of active evidence", flush=True)


def check_revocation(hub, desk):
    def visible(client):
        return [row for row in client.ok("GET", PROPOSALS)["proposals"]
                if row["payload"].get("proposition_local_id") in ("P1708", "P1709")]

    assert len(visible(desk)) == 1
    hub.ok("POST", ROOT + "/intelligence/find-evidence", {
        "claim_local_id": "A1709", "proposition_local_id": "P1708",
    })
    print(lab.manage("desk", "shell", script="""from unittest.mock import patch
from caseorg_core.sync import hooks, client
from django.contrib.auth import get_user_model
older = [key for key in hooks.capabilities() if key != "evidence-link-basis-v1"]
with patch.object(hooks, "capabilities", return_value=older):
    result = client.pull_once(user=get_user_model().objects.get(username="desk-admin"))
    print(result)
    assert result["status"] == "paused_update_desktop"
"""), flush=True)
    assert len(visible(desk)) == 1
    print("PASS incompatible capabilities pause dependent changes", flush=True)
    print("resume", synchronize(desk), flush=True)
    assert len(visible(desk)) == 2
    stale = next(p for p in visible(desk) if p["status"] == "pending")
    lab.manage("hub", "shell", script="""from caseorg_core.review.grants import revoke
from caseorg_core.documents.models import UseGrant
from caseorg_legal.analysis.models import LinkBasis
from django.contrib.auth import get_user_model
basis = LinkBasis.objects.get(proposition__local_id="P1709")
grant = UseGrant.objects.get(acquisition=basis.acquisition, proceeding=basis.proceeding, purpose="litigation")
revoke(grant, reason="Synthetic revocation", user=get_user_model().objects.get(username="owner"))
""")
    assert not visible(hub)
    conflicts = hub.ok("GET", "/api/settings/sync/conflicts")["conflicts"]
    assert conflicts and all(c["withheld"] and not c["server_fields"] and not c["desktop_fields"]
                             for c in conflicts if c["model"] in ("ai.Proposal", "arguments.EvidenceUse"))
    print("revoke", synchronize(desk), flush=True)
    assert not visible(desk)
    assert desk.call("POST", f"{PROPOSALS}/{stale['id']}/accept", {})[0] in (403, 404, 409)
    print("PASS withdrawn grant hides accepted and pending review and blocks stale acceptance", flush=True)


def duplicate_setup(*local_ids):
    """Two separately made links at one passage for each new proposition (as two copies made them)."""
    return f"""from caseorg_core.citations.models import Anchor
from caseorg_legal.analysis.models import ElementProposition, FactualProposition
from caseorg_legal.arguments.models import EvidenceUse

template = EvidenceUse.objects.filter(proceeding__code="C1").exclude(review_status="conflict").earliest("pk")
original = FactualProposition.objects.get(proceeding__code="C1", local_id="P1709")
link = ElementProposition.objects.get(proposition=original, claim__local_id="A1709")
skip = {{"id", "created_at"}}
copy = {{f.attname: getattr(template.anchor, f.attname) for f in Anchor._meta.concrete_fields if f.attname not in skip}}
for local_id in {list(local_ids)!r}:
    proposition = FactualProposition.objects.create(
        proceeding=original.proceeding, local_id=local_id, text=original.text,
        original_text=original.original_text, paragraph=original.paragraph, created_by=original.created_by,
    )
    ElementProposition.objects.create(claim=link.claim, proposition=proposition, created_by=original.created_by)
    for _ in range(2):
        EvidenceUse.objects.create(
            proceeding=template.proceeding, proposition=proposition, evidence_item=template.evidence_item,
            acquisition=template.acquisition, anchor=Anchor.objects.create(**copy), direction="supports",
            author=template.author, review_status="reviewed",
        )
"""


def duplicate_rows(client):
    rows = client.ok("GET", "/api/settings/sync/conflicts")["conflicts"]
    return {c["linked_review"]["target"]: c for c in rows
            if c["kind"] in ("duplicate_link", "waiting_link") and c["linked_review"]}


def link_state(name, *local_ids):
    """Per proposition: its uses' statuses (sorted) and how many local records still wait for a decision."""
    return lab.manage(name, "shell", script=f"""from caseorg_core.sync.models import SyncConflict
from caseorg_legal.arguments.models import EvidenceUse
for local_id in {list(local_ids)!r}:
    print(local_id, ",".join(sorted(EvidenceUse.objects.filter(proposition__local_id=local_id)
                                    .values_list("review_status", flat=True))))
print("pending", SyncConflict.objects.filter(device=None, status="pending").count())
""").strip().splitlines()[-len(local_ids) - 1:]


def link_uuids(name, local_id):
    return lab.manage(name, "shell", script=f"""from caseorg_core.sync.identity import uuid_for
from caseorg_legal.arguments.models import EvidenceUse
print(sorted(str(uuid_for(u)) for u in EvidenceUse.objects.filter(proposition__local_id={local_id!r})))
""").strip().splitlines()[-1]


def pull(desk):
    result = desk.ok("POST", "/api/settings/sync/pull", {})["result"]
    alarms = (result.get("integrity_alarms") or []) + (result.get("push_integrity_alarms") or [])
    return result["status"], sorted(alarm["model"] for alarm in alarms)


def decide(client, row, choice):
    done = client.ok("POST", f"/api/settings/sync/conflicts/{row['id']}/resolve", {
        "choice": choice, "review_token": row["linked_review"]["token"]})
    assert done["status"] == choice, done


def check_duplicate_link_decisions(hub, desk):
    """Separately made links at one passage converge on both copies once a person decides, wherever they decide.

    A desktop that already has one link keeps the server's other link aside (no alarm, the cursor moves on) until
    the decision arrives. A server refuses a pushed second link, and the desktop retries it after its decision.
    """
    lab.manage("hub", "shell", script=duplicate_setup("P1719", "P1720"))
    lab.manage("hub", "shell", script="""from caseorg_legal.analysis.models import FactualProposition
original = FactualProposition.objects.get(proceeding__code="C1", local_id="P1709")
FactualProposition.objects.create(proceeding=original.proceeding, local_id="P1730", text="Unrelated later change",
                                  paragraph=original.paragraph, created_by=original.created_by)
""")
    for _ in range(2):
        assert pull(desk) == ("synced", []), "a same-passage pair must not block the desktop's cursor"
    assert link_state("desk", "P1719", "P1720", "P1730") == [
        "P1719 conflict,reviewed", "P1720 conflict,reviewed", "P1730 ", "pending 2"], link_state("desk", "P1719")
    assert lab.manage("desk", "shell", script="""from caseorg_legal.analysis.models import FactualProposition
print(FactualProposition.objects.filter(local_id="P1730").count())""").strip().splitlines()[-1] == "1"
    waiting = duplicate_rows(desk)
    assert {row["kind"] for row in waiting.values()} == {"waiting_link"}, waiting
    rows = duplicate_rows(hub)
    decide(hub, rows["proposition P1719"], "apply_desktop")  # the same link: merge on the hub
    decide(hub, rows["proposition P1720"], "keep_server")  # keep both on the hub
    for _ in range(2):
        synchronize(desk)
    for name in ("hub", "desk"):
        assert link_state(name, "P1719", "P1720") == ["P1719 reviewed", "P1720 reviewed,reviewed", "pending 0"], (
            name, link_state(name, "P1719", "P1720"))
    for local_id in ("P1719", "P1720"):
        assert link_uuids("hub", local_id) == link_uuids("desk", local_id)
    assert duplicate_rows(hub) == {} and duplicate_rows(desk) == {}

    # Keep both decided on the desktop, for a pair made there.
    lab.manage("desk", "shell", script=duplicate_setup("P1721"))
    status, alarms = pull(desk)
    assert status == "error" and alarms == ["arguments.EvidenceUse"], (status, alarms)  # the server refuses one
    row = duplicate_rows(desk)["proposition P1721"]
    assert row["kind"] == "duplicate_link", row
    decide(desk, row, "keep_server")
    for _ in range(2):
        synchronize(desk)
    for name in ("hub", "desk"):
        assert link_state(name, "P1721") == ["P1721 reviewed,reviewed", "pending 0"], (name, link_state(name, "P1721"))
    assert link_uuids("hub", "P1721") == link_uuids("desk", "P1721")
    assert duplicate_rows(hub) == {} and duplicate_rows(desk) == {}
    print("PASS separate links at one passage converge after a merge or keep both on either copy", flush=True)

def main():
    if not __debug__:
        raise RuntimeError("Enable assertions for this integration test.")
    with socket.socket() as hub_port, socket.socket() as desk_port:
        for name, probe in (("hub", hub_port), ("desk", desk_port)):
            probe.bind(("127.0.0.1", 0))
            lab.COPIES[name] = lab.COPIES[name][0], probe.getsockname()[1]
        lab.HUB = f"http://127.0.0.1:{hub_port.getsockname()[1]}"
        lab.DESK = f"http://127.0.0.1:{desk_port.getsockname()[1]}"

    # Unique scratch names. Never reset a pre-existing database or vault.
    suffix = uuid4().hex
    lab.WORK = Path(tempfile.mkdtemp(prefix="test_links_"))
    created = []
    try:
        with lab.admin_db() as conn:
            for name, (_, port) in list(lab.COPIES.items()):
                db = f"test_links_{name}_{suffix}"
                conn.execute(f'CREATE DATABASE "{db}"')
                created.append(db)
                lab.COPIES[name] = db, port
        for name in lab.COPIES:
            lab.manage(name, "migrate", "--noinput")
        lab.manage("hub", "seed_demo", "--no-files")
        lab.manage("desk", "shell", script=f'''
from django.contrib.auth import get_user_model
from django.db import connection
get_user_model().objects.create_superuser("desk-admin", password="{lab.PASSWORD}")
with connection.cursor() as cursor:
    for table in ("documents_acquisition", "citations_anchor", "arguments_evidenceuse",
                  "analysis_factualproposition", "ai_proposal", "documents_documentversion"):
        cursor.execute("SELECT setval(pg_get_serial_sequence(%s, 'id'), 9000)", [table])
''')
        fixture = Path("/app/tests/acceptance/seed-evidence-linking.py")
        lab.manage("hub", "shell", script=fixture.read_text())
        lab.manage("hub", "shell", script="""from caseorg_legal.analysis.models import ElementProposition, FactualProposition

original = FactualProposition.objects.get(proceeding__code="C1", local_id="P1709")
link = ElementProposition.objects.get(proposition=original, claim__local_id="A1709")
for local_id in ("P1711", "P1712", "P1713", "P1714", "P1715", "P1716", "P1717", "P1718"):
    proposition = FactualProposition.objects.create(
        proceeding=original.proceeding, local_id=local_id, text=original.text,
        original_text=original.original_text, paragraph=original.paragraph, created_by=original.created_by,
    )
    ElementProposition.objects.create(claim=link.claim, proposition=proposition, created_by=original.created_by)
""")
        for name in lab.COPIES:
            lab.start(name)
        hub = lab.Client(lab.HUB).login("owner")
        desk = lab.Client(lab.DESK).login("desk-admin")
        code = hub.ok("POST", "/api/settings/sync/pairing-codes", {
            "device_name": "Synthetic Mac", "trust_site": True,
        })["code"]
        desk.ok("POST", "/api/settings/sync/pair", {
            "server_url": lab.HUB, "pairing_code": code, "device_name": "Synthetic Mac",
        })
        check_independent_proposals(hub, desk)
        if os.environ.get("LINKS_ONLY_DUPLICATES"):  # quick rerun of the duplicate-link check alone
            check_duplicate_link_decisions(hub, desk)
            return
        check_legacy(hub, desk)
        check_legacy(hub, desk, "P1718", historical=True)
        review_pair(hub, desk)
        check_one_sided_acceptance(hub, desk)
        check_conflicting_directions(hub, desk)
        check_opposite_decisions(hub, desk)
        check_duplicate_link_decisions(hub, desk)
        check_revocation(hub, desk)
    finally:
        for name in list(lab.servers):
            lab.stop(name)
        with lab.admin_db() as conn:
            for db in created:
                conn.execute(f'DROP DATABASE "{db}" WITH (FORCE)')
        shutil.rmtree(lab.WORK)


if __name__ == "__main__":
    main()
