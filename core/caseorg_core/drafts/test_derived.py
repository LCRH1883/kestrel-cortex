"""Derived restrictions for notes and drafts: scope travels with derived data. Synthetic data only."""

import uuid

import pytest
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import FamilyLink, UseGrant
from caseorg_core.drafts import policy, services
from caseorg_core.drafts.models import DerivedUseApproval, WorkingDocument
from caseorg_core.drafts.testing import block, client_for, make_text_source, revoke, seed_evidence, setup_proceedings
from caseorg_core.review import policy as review_policy
from caseorg_core.review.models import PrivilegeAssessment, Restriction

SENTENCE = "The approval request is still pending."
OTHER = "Zephyr balustrade tolerance memo, reference 7731."


@pytest.fixture
def user(db, monkeypatch, isolated_vault):
    u = setup_proceedings(monkeypatch)
    seed_evidence(u)
    return u


@pytest.fixture
def client(user):
    return client_for(user)


def c(code):
    return Proceeding.objects.get(code=code)


def note_from(client, code, *sources, fmt="markdown", title=None):
    anchors, specs = [], []
    for s in sources:
        (anchors if isinstance(s, int) else specs).append(s)
    body = {"anchor_ids": anchors, "sources": specs, "format": fmt}
    if title:
        body["title"] = title
    resp = client.post(f"/api/proceedings/{code}/drafts/from-source", body, format="json")
    assert resp.status_code == 201, resp.content
    return resp.json()


def draft_hits(client, code, q):
    body = client.get(f"/api/proceedings/{code}/search", {"q": q}).json()
    return [r for r in body["results"] if r["kind"] == "draft"], body


@pytest.fixture
def two_source_note(client, user):
    """A C2 note quoting EV-0042 (C2's own copy) and a second C2-only source."""
    other = make_text_source(user, c("C2"), "EV-0777", [OTHER])
    anchor = services.ensure_block_anchor(block=block("EV-0042", 5, proceeding="C2"), quote=SENTENCE, user=user)
    doc = note_from(client, "C2", anchor.id, {"label": "EV-0777", "version": 1, "pages": [1]},
                    title="Two-source note on the pending request")
    return doc, other


def test_revoking_one_of_two_sources_hides_the_note_until_an_approval(client, user, two_source_note):
    doc, other = two_source_note
    hits, _ = draft_hits(client, "C2", "zephyr balustrade")
    assert [h["id"] for h in hits] == [doc["id"]]
    assert hits[0]["source_state"] == "source-linked" and hits[0]["link_count"] == 2

    revoke("EV-0777", "C2")
    for q in ("zephyr balustrade", "still pending", "two-source note", '"pending request"'):
        hits, body = draft_hits(client, "C2", q)
        assert hits == [], q
        assert body["counts"].get("draft", 0) == 0
        assert "Two-source" not in str(body) and "7731" not in str(body)

    # Listed with a banner; the restricted quote is masked; the hidden label never appears.
    listed = next(d for d in client.get("/api/proceedings/C2/drafts").json() if d["id"] == doc["id"])
    assert listed["restricted"] is True
    detail = client.get(f"/api/proceedings/C2/drafts/{doc['id']}").json()
    assert detail["read_only"] is True and detail["masked"] is True
    assert OTHER not in detail["content"] and "EV-0777" not in str(detail)
    assert SENTENCE in detail["content"], "the still-permitted source stays readable"
    assert detail["restriction"]["blocked_sources"] == [{"label": None, "display": "a source no longer permitted"}]
    assert detail["restriction"]["can_approve"] is True
    # Bytes, copies and saves are refused while blocked.
    n = detail["revision"]["number"]
    base = f"/api/proceedings/C2/drafts/{doc['id']}"
    assert client.get(f"{base}/revisions/{n}/download").status_code == 403
    assert client.get(f"{base}/revisions/{n}/file").status_code == 403
    assert client.post(f"{base}/revisions/{n}/copy", {}, format="json").status_code == 403
    put = client.put(f"{base}/content", {"content": "x", "parent_revision": n, "idempotency_key": "blocked-0001"},
                     format="json")
    assert put.status_code == 403 and "EV-0777" not in put.content.decode()

    # A recorded, reviewed decision expressly permits this derivative in C2's UI.
    resp = client.post(f"{base}/approvals", {"destination": "ui", "reason": "My own analysis; reviewed."},
                       format="json")
    assert resp.status_code == 201, resp.content
    assert resp.json()["allowed"] is True and resp.json()["approval"]["reason"] == "My own analysis; reviewed."
    hits, _ = draft_hits(client, "C2", "zephyr balustrade")
    assert [h["id"] for h in hits] == [doc["id"]]
    detail = client.get(f"{base}").json()
    assert detail["read_only"] is False and OTHER in detail["content"]
    # The UI approval does not leak into other destinations.
    assert client.get(f"{base}/revisions/{n}/download?destination=export_shared").status_code == 403
    # Append-only; a withdrawal hides it again.
    with pytest.raises(ValueError):
        DerivedUseApproval.objects.get(document_id=doc["id"]).delete()
    client.post(f"{base}/approvals", {"destination": "ui", "reason": "Withdrawn", "action": "withdraw"},
                format="json")
    assert draft_hits(client, "C2", "zephyr balustrade")[0] == []
    assert DerivedUseApproval.objects.filter(document_id=doc["id"]).count() == 2


def test_approval_does_not_cover_a_source_denied_later(client, user, two_source_note):
    doc, other = two_source_note
    revoke("EV-0777", "C2")
    client.post(f"/api/proceedings/C2/drafts/{doc['id']}/approvals",
                {"destination": "ui", "reason": "Reviewed"}, format="json")
    assert draft_hits(client, "C2", "zephyr")[0]
    revoke("EV-0042", "C2")
    assert draft_hits(client, "C2", "zephyr")[0] == []


def test_sealed_source_cannot_be_waived(client, user, two_source_note):
    doc, other = two_source_note
    Restriction.objects.create(item=other.evidence_item, category=Restriction.Category.SEALED, created_by=user)
    assert draft_hits(client, "C2", "still pending")[0] == []
    resp = client.post(f"/api/proceedings/C2/drafts/{doc['id']}/approvals",
                       {"destination": "ui", "reason": "Try"}, format="json")
    assert resp.status_code == 409
    assert draft_hits(client, "C2", "still pending")[0] == []


def test_indirect_link_copy_and_word_conversion_inherit_restrictions(client, user, two_source_note):
    doc, other = two_source_note
    base = f"/api/proceedings/C2/drafts/{doc['id']}"
    copy = client.post(f"{base}/revisions/1/copy", {"title": "Copy for hearing"}, format="json").json()
    word = client.post(f"{base}/revisions/1/convert", {"title": "Word version"}, format="json")
    assert word.status_code == 201, word.content
    word = word.json()
    assert word["format"] == "docx" and word["derived_from"]["document"] == doc["id"]
    ids = {h["id"] for h in draft_hits(client, "C2", "zephyr balustrade")[0]}
    assert {doc["id"], copy["id"], word["id"]} <= ids

    revoke("EV-0777", "C2")
    assert draft_hits(client, "C2", "zephyr balustrade")[0] == []
    # Even when the copy's own links were removed, its derivation still carries the restriction.
    rev = WorkingDocument.objects.get(pk=copy["id"]).head
    rev.links.all().delete()
    ev = policy.Evaluator(user, c("C2"))
    assert not ev.permitted(rev, policy.UI)
    # An approval on the original does not cover its copies: each derivative is decided on its own.
    client.post(f"{base}/approvals", {"destination": "ui", "reason": "Reviewed"}, format="json")
    ids = {h["id"] for h in draft_hits(client, "C2", "zephyr balustrade")[0]}
    assert ids == {doc["id"]}


def test_identical_bytes_acquired_for_another_proceeding_keep_that_note_usable(client, user):
    a1 = services.ensure_block_anchor(block=block("EV-0042", 5, proceeding="C1"), quote=SENTENCE, user=user)
    a3 = services.ensure_block_anchor(block=block("EV-0042", 5, proceeding="C3"), quote=SENTENCE, user=user)
    n1 = note_from(client, "C1", a1.id, title="C1 pending note")
    n3 = note_from(client, "C3", a3.id, title="C3 pending note")
    revoke("EV-0042", "C1")  # C1's acquisition only; C3 has its own acquisition of the same bytes
    assert draft_hits(client, "C1", "still pending")[0] == []
    assert [h["id"] for h in draft_hits(client, "C3", "still pending")[0]] == [n3["id"]]
    d1 = client.get(f"/api/proceedings/C1/drafts/{n1['id']}").json()
    assert d1["read_only"] and SENTENCE not in d1["content"]
    assert client.get(f"/api/proceedings/C3/drafts/{n3['id']}").json()["read_only"] is False
    # The C1 note can never be opened through C3's grant.
    assert client.get(f"/api/proceedings/C3/drafts/{n1['id']}").status_code == 404


def test_family_held_source_follows_the_canonical_policy(client, user):
    c1 = c("C1")
    email = make_text_source(user, c1, "EV-0811", ["Synthetic covering email to counsel"])
    attachment = make_text_source(user, c1, "EV-0812", ["Synthetic invoice 4410 for membrane works"])
    FamilyLink.objects.create(
        parent_version=email, child_item=attachment.evidence_item, child_version=attachment,
        child_acquisition=attachment.evidence_item.acquisitions.get(), role=FamilyLink.Role.ATTACHMENT,
        locator="1.2", filename="invoice.pdf",
    )
    PrivilegeAssessment.objects.create(item=email.evidence_item, state="asserted", reviewer=user,
                                       reviewed_at=timezone.now())
    on_attachment = note_from(client, "C1", {"label": "EV-0812", "version": 1, "pages": [1]}, title="Invoice note")
    on_email = note_from(client, "C1", {"label": "EV-0811", "version": 1, "pages": [1]}, title="Email note")
    ev = policy.Evaluator(user, c1)
    for dest in policy.DESTINATIONS:
        for version, note in ((attachment, on_attachment), (email, on_email)):
            expected = review_policy.decide(user, c1, version=version, destination=dest)
            got = ev.evaluate(WorkingDocument.objects.get(pk=note["id"]).head, dest)
            assert got.allowed == expected.allowed, (dest, version.evidence_item.label)
            assert set(expected.flags) <= set(got.flags)
    # The privileged email: own work in the UI, never shared or sent to hosted AI.
    assert draft_hits(client, "C1", "covering email")[0]
    detail = client.get(f"/api/proceedings/C1/drafts/{on_email['id']}").json()
    assert detail["uses"]["export_shared"]["allowed"] is False
    assert detail["uses"]["hosted_ai"]["allowed"] is False
    assert detail["uses"]["export_shared"]["blocked_sources"][0]["label"] == "EV-0811", "label still visible here"
    dl = client.get(f"/api/proceedings/C1/drafts/{on_email['id']}/revisions/1/download?destination=export_shared")
    assert dl.status_code == 403


def test_shared_export_needs_shareable_grants(client, user):
    anchor = services.ensure_block_anchor(block=block("EV-0042", 5), quote=SENTENCE, user=user)
    note = note_from(client, "C1", anchor.id)
    url = f"/api/proceedings/C1/drafts/{note['id']}/revisions/1/download"
    assert client.get(url).status_code == 200  # private copy
    shared = review_policy.decide(user, c("C1"), version=anchor.version, destination="export_shared")
    assert (client.get(url + "?destination=export_shared").status_code == 200) == shared.allowed
    UseGrant.objects.filter(acquisition__evidence_item__label="EV-0042", proceeding__code="C1").update(
        audience=UseGrant.Audience.SHAREABLE)
    if review_policy.decide(user, c("C1"), version=anchor.version, destination="export_shared").allowed:
        assert client.get(url + "?destination=export_shared").status_code == 200
    assert client.get(url + "?destination=bogus").status_code == 400


def test_unauthenticated_or_wrong_proceeding_is_never_permitted(user, two_source_note):
    doc, _ = two_source_note
    rev = WorkingDocument.objects.get(pk=doc["id"]).head
    assert not policy.Evaluator(None, c("C2")).permitted(rev)
    assert not policy.Evaluator(user, c("C1")).permitted(rev)
    assert policy.Evaluator(user, c("C2")).permitted(rev)


def test_search_hit_reports_edited_state(client, user):
    anchor = services.ensure_block_anchor(block=block("EV-0042", 5), quote=SENTENCE, user=user)
    note = note_from(client, "C1", anchor.id, title="Edited pending note " + uuid.uuid4().hex[:6])
    edited = note["content"].replace("still pending", "pending (my words)")
    client.put(f"/api/proceedings/C1/drafts/{note['id']}/content",
               {"content": edited, "parent_revision": 1, "idempotency_key": "edit-key-0001"}, format="json")
    [hit] = [h for h in draft_hits(client, "C1", "my words")[0] if h["id"] == note["id"]]
    assert hit["source_state"] == "source-linked, edited" and hit["edited_count"] == 1


def test_privileged_source_never_masks_the_note_but_blocks_shared_export(client, user):
    """Owner decision 2026-12-06: privilege is the user's own "not for court" tag."""
    c1 = c("C1")
    tagged = make_text_source(user, c1, "EV-0820", ["Synthetic advice memo about the membrane claim"])
    PrivilegeAssessment.objects.create(item=tagged.evidence_item, state="asserted", reviewer=user,
                                       reviewed_at=timezone.now())
    note = note_from(client, "C1", {"label": "EV-0820", "version": 1, "pages": [1]}, title="Advice note")
    base = f"/api/proceedings/C1/drafts/{note['id']}"
    detail = client.get(base).json()
    assert detail["read_only"] is False and detail["masked"] is False
    assert "Synthetic advice memo" in detail["content"]
    assert [h["id"] for h in draft_hits(client, "C1", "advice memo")[0]] == [note["id"]]
    assert detail["uses"]["export_private"]["allowed"] is True
    assert detail["uses"]["local_ai"]["allowed"] is True
    assert detail["uses"]["hosted_ai"]["allowed"] is False
    assert client.get(f"{base}/revisions/1/download").status_code == 200
    shared = client.get(f"{base}/revisions/1/download?destination=export_shared")
    assert shared.status_code == 403
    assert "EV-0820" in shared.json()["detail"], "the refusal names the label"
    assert shared.json()["restriction"]["blocked_sources"][0]["reason"] == "privilege_asserted"
    # Saving and copying keep working.
    put = client.put(f"{base}/content", {"content": detail["content"] + "\nmore", "parent_revision": 1,
                                         "idempotency_key": "priv-save-0001"}, format="json")
    assert put.status_code == 200
