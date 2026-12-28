"""An amended pleading compared on two real copies that then sync over HTTP. Synthetic data only.

    docker compose -f apps/legal/server/compose.yaml run --rm -T -w /app -v "$PWD/tests:/app/tests:ro" app \
        python -B /app/tests/integration/amendment_sync.py

Reuses the pairing harness of saved_views_sync.py with its own throwaway databases and folders.
"""

import sys
from pathlib import Path

import saved_views_sync as lab

lab.WORK = Path("/tmp/amsync")
lab.COPIES = {"hub": ("amsync_hub", lab.HUB_PORT), "desk": ("amsync_desk", lab.DESK_PORT)}
ROOT = "/api/proceedings/C1"

SEED = """
from django.contrib.auth import get_user_model
from caseorg_core.cases.models import *
from caseorg_legal.analysis.models import FactualProposition
from caseorg_legal.register.models import *
user = get_user_model().objects.get(username="owner")
case = Proceeding.objects.get(code="C1")
party = ProceedingParty.objects.filter(proceeding=case).first()
kind, _ = DocumentType.objects.get_or_create(code="nocc", defaults={
    "name": "Notice of Civil Claim", "home_class": DocumentClass.PLEADINGS, "is_pleading": True})
for name in ("Undo", "Offline", "Opened", "Differs"):
    old = PleadingVersion.objects.create(proceeding=case, author=party, title=name, status="filed",
                                         doc_type=PleadingVersion.DocType.NOTICE_OF_CIVIL_CLAIM)
    family = DocumentFamily.objects.create(proceeding=case, doc_type=kind, home_class=kind.home_class,
                                           display_label=name, created_by=user, pleading_version=old)
    v1 = DocumentFamilyVersion.objects.create(family=family, version_number=1, status="active", is_current=True,
                                              pleading_version=old, created_by=user)
    v2 = DocumentFamilyVersion.objects.create(family=family, version_number=2, status="proposed", is_current=False,
                                              role="amended", predecessor=v1, created_by=user)
    texts = ["The defendant ordered 400 pallets of slate tiles.", "The defendant agreed to a deposit of 12500 dollars.",
             "The plaintiff seeks damages for trespass to its yard."]
    for n, text in enumerate(texts, 1):
        pp = PleadingParagraph.objects.create(version=old, label=str(n), text=text, order=n)
        p = ParagraphAnchor.objects.create(family_version=v1, label=str(n), text=text, order=n, pleading_paragraph=pp,
                                           created_by=user)
        claim = ClaimIssue.objects.create(proceeding=case, local_id=f"{name}{n}", title=f"{name} {n}")
        ParagraphClaimLink.objects.create(paragraph=p, claim=claim, created_by=user)
        FactualProposition.objects.create(proceeding=case, local_id=f"F{name}{n}", text=text, paragraph=pp, created_by=user)
        ResponseMatch.objects.create(source_paragraph=p, responding_party=party, stance="denies", reviewed_by=user)
    ParagraphAnchor.objects.create(family_version=v2, label="1", order=1, created_by=user, text=
        "The defendant ordered 400 pallets of slate tiles and agreed to a deposit of 12500 dollars.")
"""

STATE = """
import json
from caseorg_core.cases.models import ClaimIssue
from caseorg_legal.register.models import *
f = DocumentFamily.objects.get(display_label=%r, proceeding__code="C1")
new = dict(paragraph__family_version__family=f, paragraph__family_version__version_number=2)
print("STATE" + json.dumps({
  "claims": sorted(ParagraphClaimLink.objects.filter(**new).values_list("claim__local_id", flat=True)),
  "facts": sorted(ParagraphFactLink.objects.filter(**new).values_list("proposition__local_id", flat=True)),
  "answers": ResponseMatch.objects.filter(source_paragraph__family_version__family=f,
                                          source_paragraph__family_version__version_number=2).count(),
  "mappings": sorted(ParagraphMapping.objects.filter(family=f).values_list("old_paragraph__label", "kind", "status")),
  "checks": ReviewQueueItem.objects.filter(family=f).count(),
  "withdrawn": sorted(ClaimIssue.objects.filter(status="withdrawn", local_id__startswith=f.display_label)
                      .values_list("local_id", flat=True)),
}))
"""


def state(copy, name):
    import json

    out = lab.manage(copy, "shell", script=STATE % name)
    return json.loads(next(line for line in out.splitlines() if line.startswith("STATE"))[5:])


def versions(client, name):
    row = next(d for d in client.ok("GET", f"{ROOT}/documents")["items"] if d["display_label"] == name)
    detail = client.ok("GET", f"{ROOT}/documents/{row['id']}")
    return row["id"], {v["version_number"]: v["id"] for v in detail["versions"]}


def confirm(client, name, removed="withdraw_orphaned_claims"):
    fid, ids = versions(client, name)
    pair = {"from_version_id": ids[1], "to_version_id": ids[2]}
    url = f"{ROOT}/documents/{fid}/compare"
    body = client.ok("GET", f"{url}?from_version_id={ids[1]}&to_version_id={ids[2]}")
    rows = []
    for m in body["mappings"]:
        old, row = m["old_paragraph"], {k: m[k] for k in ("id", "old_paragraph_id", "new_paragraph_id", "kind")}
        if m["new_paragraph_id"]:
            row |= {"carry_claim_ids": [c["claim_id"] for c in old["claim_links"]],
                    "carry_fact_ids": [f["id"] for f in old["facts"]],
                    "carry_response_ids": [r["id"] for r in old["responses"]]}
        else:
            row["removed_disposition"] = removed
        rows.append(row)
    client.ok("POST", f"{url}/confirm", {**pair, "mappings": rows})
    return url, pair


def scenarios():
    lab.manage("hub", "shell", script=SEED)
    hub, desk = lab.Client(lab.HUB).login("owner"), lab.Client(lab.DESK).login("desk-admin")
    code = hub.ok("POST", "/api/settings/sync/pairing-codes", {"device_name": "Synthetic Mac", "trust_site": True})["code"]
    desk.ok("POST", "/api/settings/sync/pair",
            {"server_url": lab.HUB, "pairing_code": code, "device_name": "Synthetic Mac"})
    first = lab.sync(desk)
    lab.check("pair and first sync", first["status"] == "synced" and not first["refused"], str(first))

    # Confirmed on the desktop, seen on the server.
    url, pair = confirm(desk, "Undo")
    done = lab.sync(desk)
    want = {"claims": ["Undo1", "Undo2"], "facts": ["FUndo1", "FUndo2"], "answers": 1,
            "mappings": [["1", "merged", "confirmed"], ["2", "merged", "confirmed"], ["3", "removed", "confirmed"]],
            "withdrawn": ["Undo3"]}
    for copy in ("hub", "desk"):
        got = state(copy, "Undo")
        lab.check(f"a confirmed comparison is the same on the {copy}",
                  not done["refused"] and {k: got[k] for k in want} == want and got["checks"] > 0, f"{done} {got}")

    # Undone on the server, seen on the desktop.
    fid, ids = versions(hub, "Undo")
    hub.ok("POST", f"{ROOT}/documents/{fid}/compare/undo", {"from_version_id": ids[1], "to_version_id": ids[2]})
    done = lab.sync(desk)
    for copy in ("hub", "desk"):
        got = state(copy, "Undo")
        lab.check(f"an undone comparison is gone on the {copy}",
                  not (got["claims"] or got["facts"] or got["answers"] or got["checks"] or got["withdrawn"]), f"{done} {got}")

    # The same comparison confirmed on both while apart.
    confirm(hub, "Offline")
    confirm(desk, "Offline")
    runs = [lab.sync(desk) for _ in range(4)]
    got = {copy: state(copy, "Offline") for copy in ("hub", "desk")}
    print("  first two syncs refused", [len(r["refused"]) for r in runs])
    lab.check("both copies end with the same comparison", got["hub"] == got["desk"], str(got))
    lab.check("each paragraph is compared once", len(got["hub"]["mappings"]) == 3, str(got["hub"]))

    # Only opened (not confirmed) on the server, confirmed on the desktop: the decision wins on both.
    fid, ids = versions(hub, "Opened")
    hub.ok("GET", f"{ROOT}/documents/{fid}/compare?from_version_id={ids[1]}&to_version_id={ids[2]}")
    confirm(desk, "Opened")
    opened = [lab.sync(desk) for _ in range(3)]
    got = {copy: state(copy, "Opened") for copy in ("hub", "desk")}
    lab.check("confirming beats merely opening the comparison elsewhere",
              got["hub"] == got["desk"] and [m[2] for m in got["hub"]["mappings"]] == ["confirmed"] * 3
              and got["hub"]["claims"] == ["Opened1", "Opened2"] and not any(r["conflicts"] for r in opened), str((opened, got)))

    # Two people really disagree about the removed paragraph: one conflict to settle, nothing lost silently.
    confirm(hub, "Differs")
    confirm(desk, "Differs", removed="retain_historical")
    differs = [lab.sync(desk) for _ in range(3)]
    models = {c["model"] for c in hub.ok("GET", "/api/settings/sync/conflicts")["conflicts"]}
    lab.check("a different decision is a conflict to settle", "register.ParagraphMapping" in models, str((differs, models)))
    lab.check("nothing is left waiting", not runs[-1]["refused"] and runs[-1]["pushed"] == 0, str(runs[-1]))


if __name__ == "__main__":
    lab.scenarios = scenarios
    sys.exit(lab.main())
